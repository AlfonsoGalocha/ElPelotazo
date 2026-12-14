"""Batched retrospective Capital Lab evaluations, with a common period clock."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
import hashlib
from itertools import groupby
import json
import math
import statistics
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import String, cast, func, literal, text

from backend.app.db.models.bot_center import Bot, BotConfig, SupervisorReport
from backend.app.db.models.capital_lab import (
    MARKET_SCOPES, CapitalLabLedger, CapitalLabSettlement, CapitalLabTicket, CapitalMethodConfig,
)
from backend.app.services import historical_equilibrium as eq, lab_settlement
from backend.app.services import adaptive_capital as cai, capital_lab as lab, capital_math, capital_quality as quality, six_percent
from backend.app.services import strategy_shadow as shadow
from backend.app.services.capital_cache import CapitalCache
from backend.app.services.strategy_dashboard import current_streak

PATHS = 512
SEED = 2171
STRESS_LEVELS = (.75, .65, .55)
CACHE = CapitalCache(24)
PATH_CACHE = CapitalCache(1024)
MADRID = ZoneInfo("Europe/Madrid")
SETTLED = ("won", "lost")
COMBINED_MARKET_SCOPE = "combined"
# La vista "ranking" de `strategy_shadow` nombra la variante de solo-córners
# distinto a `MARKET_SCOPES` -- un único punto de traducción, nunca repetido.
_VARIANT_TO_MARKET_SCOPE = {"all": "all", "no_corners": "no_corners", "only_corners": "corners_only"}


def _stamp(value):
    return datetime.fromisoformat(value.rstrip("Z"))


def _utc_midnight(day):
    return datetime.combine(day, time.min, tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)


def weights_from_query(value):
    if value is None:
        return quality.DEFAULT_WEIGHTS
    try:
        weights = tuple(int(item) for item in value.split(","))
    except ValueError as exc:
        raise ValueError("Introduce siete pesos enteros que sumen 100.") from exc
    if len(weights) != len(quality.COMPONENTS) or min(weights) < 0 or sum(weights) != 100:
        raise ValueError("Introduce siete pesos enteros que sumen 100.")
    return weights


def _window(period, lower, upper, now):
    if period == "date":
        if not lower:
            raise ValueError("Indica la fecha.")
        upper = lower
    if period == "custom" and (not lower or not upper or lower > upper):
        raise ValueError("Indica un intervalo válido.")
    if period in ("date", "custom"):
        return _utc_midnight(lower), _utc_midnight(upper + timedelta(days=1))
    if period == "weekend":
        _, friday, end = shadow._weekend_dates(now.replace(tzinfo=timezone.utc))
        return _utc_midnight(friday), _utc_midnight(end)
    if period in ("last_7_days", "last_30_days"):
        return now - timedelta(days=7 if period == "last_7_days" else 30), now
    return None, now


def _catalog(db):
    seeds = lab.REFERENCE_METHOD_SEEDS + cai.SEEDS + cai.V2_SEEDS + six_percent.SEEDS
    configs = {seed["name"]: SimpleNamespace(**seed, id=None, created_at=None) for seed in seeds}
    for config in db.query(CapitalMethodConfig).filter(CapitalMethodConfig.retired_at.is_(None)).order_by(
        CapitalMethodConfig.version, CapitalMethodConfig.id,
    ):
        configs[config.name] = config
    return configs


def _predictive_accuracy(db, *, scope, competition, cohort, period, round_number, date_from, date_to):
    """Acierto/racha de TODAS las selecciones liquidadas de cada
    `(estrategia, banda, market_scope)`, independientemente de si algún
    método de capital las financiaría -- reutiliza tal cual la vista
    `view="ranking"` de `strategy_shadow.strategy_report` (la que ya usa hoy
    la pestaña "Mejores estrategias"), que ya cubre las 3 variantes de
    mercado en una sola llamada. Nunca se recalcula aquí ningún acierto."""
    report = shadow.strategy_report(db, scope=scope, competition=competition, cohort=cohort, period=period,
                                    round_number=round_number, date_from=date_from, date_to=date_to,
                                    dashboard={"view": "ranking", "focus": None})
    return {(row["strategy"], row["band"], _VARIANT_TO_MARKET_SCOPE[row["variant"]]): row for row in report["ranking"]}


def _frozen_universes(db, configs, scope, competition, market_scope):
    frozen = {config.id: config for config in configs.values()
              if config.id and config.method == "optimal_fraction" and config.params.get("universe")}
    compatible = defaultdict(set)
    if not frozen:
        return compatible
    ledgers = db.query(CapitalLabLedger.strategy, CapitalLabLedger.band, CapitalLabLedger.method_config_id).filter(
        CapitalLabLedger.mode == "prospective", CapitalLabLedger.market_scope == market_scope,
        CapitalLabLedger.method_config_id.in_(frozen),
    )
    for strategy, band, config_id in ledgers:
        universe = frozen[config_id].params["universe"]
        if universe.get("scope") == scope and universe.get("competition") == competition:
            compatible[strategy, band].add(config_id)
    return compatible


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _shared_inputs(inputs, *, scope, competition, period, start, end, now, round_number, accumulated=True):
    filters = dict(scope=scope, competition=competition, date_from=None, date_to=None, cohort="all", round_number=None)
    catalogue_period = period if period in ("season", "latest_round", "round") else None
    by_band = {}
    fixtures = {}
    for band in shadow.BANDS:
        if catalogue_period:
            eligible = inputs.history(band=band, period=catalogue_period, **{**filters, "round_number": round_number})
            members = {row["match_id"] for row in eligible}
            history = inputs.history(band=band, period=None, **filters) if accumulated else eligible
        else:
            history_filters = filters if accumulated else {**filters, "date_from": start, "kickoff_before": end}
            history = inputs.history(band=band, period=None, **history_filters)
            members = {row["match_id"] for row in history if (start is None or _stamp(row["kickoff"]) >= start)
                       and _stamp(row["kickoff"]) < end}
        by_band[band] = (history, members)
        fixtures.update({row["match_id"]: _stamp(row["kickoff"]) for row in history if row["match_id"] in members})
    if start is None:
        start = min(fixtures.values(), default=now)
    # end is the end of data scored, not the end of membership for a live date/interval.
    cutoff = min(end, now)
    return by_band, start, cutoff


def _scenario_inputs(inputs, by_band, start, cutoff, market_scope, accumulated):
    ids, predictions, scenarios = set(), set(), {}
    for band, (rows, members) in by_band.items():
        for strategy in shadow.WEIGHTS:
            selected = []
            for row in rows:
                d = lab._historical_pick(row, strategy, market_scope)
                capture = _stamp(row["capture"])
                if not d or capture >= cutoff or not lab._market_scope_matches(d["market"], market_scope):
                    continue
                if row["match_id"] not in members and (not accumulated or capture >= start):
                    continue
                ids.add(row["match_id"])
                if d.get("prediction_id"):
                    predictions.add(d["prediction_id"])
                selected.append((row, d))
            scenarios[strategy, band] = (selected, members)
    inputs.load_predictions(predictions)
    return scenarios, inputs.settlement_evidence(ids)


def _events(tickets, timing):
    for t in tickets:
        if t["decision"] != "selected" or not t["stake_cents"]:
            continue
        yield _stamp(t["decision_at"]), 0, t["match_id"], t
        if t["status"] in (*SETTLED, "void") and t["profit_cents"] is not None:
            yield timing[t["match_id"]], 1, t["match_id"], t


def _period_view(result, timing, members, start, cutoff, accumulated):
    cash = result.initial_capital_cents - result.protected_reserve_cents
    committed = 0
    events = sorted(_events(result.tickets, timing), key=lambda event: event[:3])
    initial = None
    curve, history, peak_open, open_at_start = [], [], 0, 0
    peak = dd_cents = dd = peak_exposure_pct = 0
    exposure_groups = defaultdict(int)
    peak_group = 0

    def initialize():
        return cash + committed + result.protected_reserve_cents

    for at, kind, _, t in events:
        if accumulated and initial is None and at >= start:
            initial = peak = initialize()
            open_at_start = peak_open = committed
            peak_exposure_pct = committed / initial if initial > 0 else 0
            peak_group = max(exposure_groups.values(), default=0)
        elif not accumulated and initial is None:
            initial = peak = result.initial_capital_cents
        if at >= cutoff:
            break
        stake = t["stake_cents"]
        group = (t["league"], _stamp(t["kickoff"]).date())
        if kind == 0:
            cash -= stake
            committed += stake
            exposure_groups[group] += stake
        else:
            cash += stake + t["profit_cents"]
            committed -= stake
            exposure_groups[group] -= stake
        if initial is None:
            continue
        equity = initialize()
        peak = max(peak, equity)
        peak_open = max(peak_open, committed)
        if equity > 0:
            peak_exposure_pct = max(peak_exposure_pct, committed / equity)
        peak_group = max(peak_group, exposure_groups[group])
        dd_cents = max(dd_cents, peak - equity)
        dd = max(dd, (peak - equity) / max(1, peak))
        curve.append({"at": at.isoformat() + "Z", "equity_cents": equity, "cash_cents": cash,
                      "committed_cents": committed, "kind": "settlement" if kind else "commit"})
        if kind and t["status"] in SETTLED:
            history.append({**t, "settled_at": at.isoformat() + "Z",
                            "inherited": accumulated and _stamp(t["decision_at"]) < start})
    if initial is None:
        initial = initialize() if accumulated else result.initial_capital_cents
        open_at_start = peak_open = committed if accumulated else 0
    opportunities = [t for t in result.tickets if t["match_id"] in members]
    inherited_pending = sum(t["decision"] == "selected" and t["status"] == "pending"
                            and t["match_id"] not in members for t in result.tickets)
    # P&L includes imported positions settled during the requested interval.
    net = initialize() - initial
    volume = sum(t["stake_cents"] for t in history)
    wins = sum(t["status"] == "won" for t in history)
    metrics = dict(initial_capital_cents=initial, final_capital_cents=initialize(), net_profit_cents=net,
                   available_cents=cash, committed_cents=committed, opening_committed_cents=open_at_start,
                   protected_reserve_cents=result.protected_reserve_cents,
                   roi=net / volume if volume else None, volume_cents=volume,
                   max_drawdown_cents=dd_cents, max_drawdown_pct=dd, peak_exposure_cents=peak_open,
                   peak_exposure_pct=peak_exposure_pct if curve else None,
                   peak_group_cents=peak_group, wins=wins, losses=len(history) - wins,
                   pending=sum(t["decision"] == "selected" and t["status"] == "pending" for t in opportunities),
                   inherited_pending=inherited_pending, inherited_settled=sum(t["inherited"] for t in history),
                   abstained=sum(t["decision"] == "abstained" for t in opportunities),
                   opportunities=len(opportunities))
    return metrics, history, opportunities, curve


@lru_cache(maxsize=16384)
def _noise(key, kind):
    digest = hashlib.blake2b(f"{SEED}:{kind}:{key}".encode(), digest_size=8).digest()
    rng = np.random.default_rng(int.from_bytes(digest, "big"))
    return rng.random(PATHS) if kind == "uniform" else rng.normal(0., 1., PATHS)


@lru_cache(maxsize=8192)
def _outcomes(match_id, day, league, probability):
    persistent = sum(weight * _noise(day - timedelta(days=j), "day") for j, weight in enumerate((.05, .035, .025)))
    sigma = math.sqrt(probability * (1 - probability) / 25)
    noise = persistent + .05 * _noise((day, league), "league") + sigma * _noise(match_id, "individual")
    uniform = _noise(match_id, "uniform")
    return np.array([uniform < np.clip(center + noise, .01, .99) for center in (probability, *(min(probability, level) for level in STRESS_LEVELS))])


def _paths(tickets, capital, reserve, floor_date, timing):
    # All combinations see the same random uniforms for the same match.
    events = []
    outcomes = []
    for i, t in enumerate(tickets):
        day = _stamp(t["kickoff"]).date()
        outcomes.append(_outcomes(t["match_id"], day, t["league"], t["probability"]))
        start = max(_stamp(t["decision_at"]), floor_date) if floor_date else _stamp(t["decision_at"])
        events.append((start, 0, t["match_id"], i))
        if t["status"] in (*SETTLED, "void"):
            events.append((timing[t["match_id"]], 1, t["match_id"], i))
    available = np.full((1 + len(STRESS_LEVELS), PATHS), max(0, capital - reserve), dtype=np.int64)
    committed = np.zeros_like(available)
    assigned = {}
    from itertools import groupby

    for (_, kind), group in groupby(sorted(events), key=lambda event: event[:2]):
        batch = [event[3] for event in group]
        if kind == 0:
            capacity = available.copy()
            equity = available + committed + reserve
            for i in batch:
                t = tickets[i]
                a = t.get("adaptive") or {}
                carried = floor_date and _stamp(t["decision_at"]) < floor_date
                if carried:
                    continue
                held = max(reserve, a.get("effective_reserve_cents", reserve))
                buffer = a.get("cash_buffer_cents", 0)
                capacity = np.minimum(capacity, np.maximum(0, available - (held - reserve) - buffer))
                if a.get("live_limit_cents") is not None:
                    limit = a["live_limit_cents"] * equity // max(1, a["equity_cents"])
                    capacity = np.minimum(capacity, np.maximum(0, limit - committed))
            requested = sum(tickets[i]["stake_cents"] for i in batch)
            budget = np.minimum(capacity, requested)
            for i in batch:
                stake = tickets[i]["stake_cents"] * budget // max(1, requested)
                assigned[i] = stake
                available -= stake
                committed += stake
        else:
            for i in batch:
                t = tickets[i]
                stake = assigned.pop(i)
                net = 0 if t["status"] == "void" else np.where(
                    outcomes[i], np.rint(stake * (t["price"] - 1)).astype(np.int64), -stake,
                )
                available += stake + net
                committed -= stake
    gains = (available + committed + reserve - capital) / max(1, capital)
    tail = max(1, int(PATHS * .05))
    metrics = [{"probability_loss": float(np.mean(path < 0)),
                "cvar_5": float(np.partition(path, tail - 1)[:tail].mean())} for path in gains]
    adverse = metrics[-1]
    return dict(paths=PATHS, seed=SEED, **metrics[0], stress_probability_loss=adverse["probability_loss"],
                stress_cvar_5=adverse["cvar_5"],
                stress={str(round(level * 100)): values for level, values in zip(STRESS_LEVELS, metrics[1:])})



def _scenario_risk(tickets, capital, reserve, floor_date, timing):
    signature = tuple((t["match_id"], t["decision_at"], timing[t["match_id"]], t["kickoff"],
                       t["league"], t["probability"], t["price"], t["stake_cents"],
                       t["status"] == "void", t["status"] == "pending",
                       (t.get("adaptive") or {}).get("effective_reserve_cents"),
                       (t.get("adaptive") or {}).get("cash_buffer_cents"),
                       (t.get("adaptive") or {}).get("live_limit_cents"),
                       (t.get("adaptive") or {}).get("equity_cents")) for t in tickets)
    key = (quality.VERSION, lab.MATH_VERSION, cai.VERSION, capital, reserve, floor_date, signature)
    return PATH_CACHE.get(key, lambda: _paths(tickets, capital, reserve, floor_date, timing))


def _control(rows, volume, peak, opening, reserve):
    """Uniform matched bets, only if notional, liquidity and peak are comparable."""
    if len(rows) < 2 or not volume or any(t["inherited"] for t in rows):
        return None
    order = sorted(rows, key=lambda t: (t["decision_at"], t["match_id"]))
    flat, remainder = divmod(volume, len(order))

    def measure(stakes):
        events = []
        for t, stake in zip(order, stakes):
            audit = t.get("adaptive") or {}
            net = lab.cai.winning_profit(stake, t["price"], audit.get("version", 1)) if t["status"] == "won" else -stake
            reserved = audit.get("effective_reserve_cents", reserve) + audit.get("cash_buffer_cents", 0)
            events.append((_stamp(t["decision_at"]), 0, t["match_id"], stake, net, reserved, audit.get("live_limit_cents")))
            events.append((_stamp(t["settled_at"]), 1, t["match_id"], stake, net, reserved, None))
        available, open, max_open, net = opening, 0, 0, 0
        for _, kind, _, stake, profit, held, cap in sorted(events):
            if kind:
                available += stake + profit
                net += profit
                open -= stake
            else:
                if available - held < stake or cap is not None and open + stake > cap:
                    return None
                open += stake
                available -= stake
                max_open = max(max_open, open)
        return (net, max_open) if max_open == peak else None

    actual = [t["stake_cents"] for t in order]
    proposals = [flat + (i < remainder) for i in range(len(order))]
    result = measure(proposals) if flat else None
    if result is None:
        # Redistributing only within identical commit/settlement windows
        # preserves the open exposure schedule by construction.
        groups = defaultdict(list)
        for i, t in enumerate(order):
            groups[t["decision_at"], t["settled_at"]].append(i)
        proposals = actual.copy()
        for indices in groups.values():
            base, extra = divmod(sum(actual[i] for i in indices), len(indices))
            for j, i in enumerate(indices):
                proposals[i] = base + (j < extra)
        result = measure(proposals) if proposals != actual else None
    if result is None:
        return None
    net, max_open = result
    return {"volume_cents": volume, "peak_exposure_cents": max_open, "selections": len(rows),
            "uniform_roi": net / volume, "delta_roi": (sum(t["profit_cents"] for t in rows) - net) / volume}


def _signals(metrics, rows, opportunities, risk, control):
    opening = metrics["initial_capital_cents"]
    roi = metrics["roi"]
    # Collapse settlement-time ordering to daily blocks for dispersion.
    days = defaultdict(int)
    for t in rows:
        day = _stamp(t["settled_at"]).replace(tzinfo=timezone.utc).astimezone(MADRID).date()
        days[day] += t["profit_cents"]
    profit = metrics["net_profit_cents"]
    growth, growth_score = quality.growth_score(opening, metrics["final_capital_cents"], days.values())
    positive = [(t, max(0., t["probability"] * t["price"] - 1)) for t in opportunities]
    edge = sum(weight for _, weight in positive)
    used = sum(weight * min(1., t["stake_cents"] / max(1, .01 * opening)) for t, weight in positive)
    # Negative pre-decision edge cannot earn opportunity points merely by consuming volume.
    undesirable = sum(t["stake_cents"] for t, weight in positive if weight <= 0)
    deployed = sum(t["stake_cents"] for t in opportunities)
    portfolio = rows or []
    violations = sum(
        t["stake_cents"] > t["capital_available_before_cents"]
        or ((t.get("adaptive") or {}).get("batch_budget_cents", t["capital_available_before_cents"]) < t["stake_cents"])
        for t in opportunities if t["stake_cents"]
    )
    # A scarcely deployed portfolio provides little evidence of protection.
    # Measure economically material volume at a fixed 1% of opening per
    # positive-edge opportunity, then shrink favorable protection to 50.
    materiality = min(1., metrics["volume_cents"] /
                      max(1, .01 * opening * sum(weight > 0 for _, weight in positive)))
    scores = {
        "growth": growth_score if rows else None,
        "efficiency": 50 + 50 * math.tanh(control["delta_roi"] / .10) if control else None,
        "protection": quality.bounded(100 - 80 * metrics["max_drawdown_pct"] / .25
                                      - 20 * metrics["peak_group_cents"] / max(1, .5 * opening)) if portfolio else None,
        "robustness": quality.bounded(100 - 50 * risk["stress_probability_loss"]
                                      - 50 * max(0., -risk["stress_cvar_5"]) / .25) if risk else None,
        "opportunities": quality.bounded(100 * used / edge * (1 - undesirable / deployed if deployed else 0))
        if edge else None,
        "consistency": 100 * sum(value > 0 for value in days.values()) / len(days) if len(days) >= 2 else None,
        "liquidity": 100 * (1 - violations / sum(t["stake_cents"] > 0 for t in opportunities)) if deployed else None,
    }
    for key in ("protection", "robustness"):
        value = scores[key]
        if value is not None and value > 50:
            scores[key] = 50 + materiality * (value - 50)
    diagnostics = dict(log_growth=growth if rows else None, settlement_days=len(days),
                       profitable_days=sum(value > 0 for value in days.values()), liquidity_breaches=violations,
                       absolute_profit=profit, roi=roi, materiality=materiality)
    return scores, diagnostics


def _prospective(db, conf, scope, competition, capital):
    result = {}
    if scope == "all" and competition is None:
        counts = db.query(CapitalLabLedger.strategy, CapitalLabLedger.band, CapitalLabLedger.method_config_id,
                          func.count(CapitalLabSettlement.ticket_id)).join(
            CapitalLabTicket, CapitalLabTicket.ledger_id == CapitalLabLedger.id,
        ).join(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id).filter(
            CapitalLabLedger.mode == "prospective", CapitalLabLedger.bankroll_mode == "cumulative",
            CapitalLabLedger.scope_key == "", CapitalLabLedger.market_scope == conf,
            CapitalLabLedger.initial_capital_cents == capital, CapitalLabSettlement.status.in_(SETTLED),
        ).group_by(CapitalLabLedger.strategy, CapitalLabLedger.band, CapitalLabLedger.method_config_id)
        for strategy, band, config_id, n in counts:
            result[strategy, band, config_id] = n
    bot_evidence = {}
    if competition is None:
        bot_scope = "main" if scope == "primary" else scope
    else:
        bot_scope = "individual"
    history = db.query(
        SupervisorReport.id, func.row_number().over(
            partition_by=SupervisorReport.scope,
            order_by=(SupervisorReport.run_at.desc(), SupervisorReport.id.desc()),
        ).label("position"),
    ).filter(SupervisorReport.report_type == "state_classification").subquery()
    eligible = db.query(BotConfig, SupervisorReport).join(Bot, Bot.current_config_id == BotConfig.id).join(
        SupervisorReport, SupervisorReport.scope == literal("bot:") + cast(Bot.id, String),
    ).join(history, history.c.id == SupervisorReport.id).filter(
        history.c.position == 1, Bot.status.in_(("active", "paused")),
        BotConfig.market_scope == conf, BotConfig.competition_scope == bot_scope,
        BotConfig.initial_capital_cents == capital, BotConfig.decision_timestamp_offset_minutes == 0,
    )
    for config, report in eligible:
        if config.allowed_markets or config.exposure_rules or (config.adaptive_policy or {}).get("temporal_protocol", "original_5h") != "original_5h":
            continue
        if competition and config.competition_codes != [competition]:
            continue
        data = report.payload
        key = (config.strategy, config.band, config.capital_method, _json(config.capital_method_params))
        # The Supervisor must have evaluated this exact current bot version.
        # Earlier versions can have changed band or stake method, so use clean bots.
        if config.version != 1 or report.run_at < config.created_at:
            continue
        previous = bot_evidence.get(key, {})
        validated = data.get("state") == "elite" and data.get("z_out_of_sample") is not None
        if validated or (not previous.get("validated") and (data.get("n") or 0) > previous.get("n", 0)):
            bot_evidence[key] = {"n": data.get("n") or 0, "validated": validated, "bot_id": config.bot_id,
                                 "state": data.get("state"), "out_of_sample_z": data.get("z_out_of_sample")}
    return result, bot_evidence


def _scenario(config, selected, members, inputs, evidence, start, cutoff, accumulated, capital, *, fitted=False, want_detail=False, compact=False, research=False):
    if fitted:
        name, family = lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME, "optimal_fraction"
        params = {}
    else:
        name, family, params = config.name, config.method, config.params
    if family == "cai":
        selected = [(r, lab._adaptive_prediction(r, d, inputs.predictions)) for r, d in selected]
    embargoed = False
    if family == "optimal_fraction" and not fitted:
        # The frozen configuration only existed from this timestamp.
        frozen = params.get("computed_at")
        not_before = _stamp(frozen) if frozen else config.created_at
        if not_before:
            selected = [(r, d) for r, d in selected if _stamp(r["capture"]) >= not_before]
            embargoed = not selected
    timing = lab._observed_history_times(inputs.db, selected, evidence=evidence)
    if fitted:
        pairs = [(d["price"], lab_settlement.economic_outcome(d)) for r, d in reversed(selected)
                 if r["match_id"] in members and timing[r["match_id"]] < cutoff and d["outcome"] in (*SETTLED, "void")]
        params = {"fraction": capital_math.optimize_fraction(pairs).fraction or 0.}
    replay = lab._replay(inputs, selected, len(members), family, params, capital, "cumulative", timing, cutoff=cutoff)
    metrics, history, opportunities, curve = _period_view(replay, timing, members, start, cutoff, accumulated)
    # Racha de las operaciones FINANCIADAS (depende del método); la racha
    # predictiva de todas las selecciones llega aparte, ver `_predictive_accuracy`.
    metrics["current_win_streak"] = current_streak(
        sorted(history, key=lambda t: (t["settled_at"], t["match_id"]), reverse=True), lambda t: t["status"],
    )
    if compact and not want_detail:
        balances = [metrics["initial_capital_cents"]] + [
            point["equity_cents"] for point in curve if point["kind"] == "settlement"
        ]
        stride = max(1, math.ceil(len(balances) / 32))
        advanced = {}
        if research:
            fixed = sum(cai.winning_profit(1000, t["price"], 1) if t["status"] == "won" else -1000
                        for t in history)
            control = _control(history, metrics["volume_cents"], metrics["peak_exposure_cents"],
                               metrics["initial_capital_cents"], replay.protected_reserve_cents)
            advanced["historical"] = eq.capital_metrics(
                history, curve, metrics, start.replace(tzinfo=timezone.utc).isoformat(),
                cutoff.replace(tzinfo=timezone.utc).isoformat(), control, fixed,
            )
        return dict(method=name, family=family, metrics=metrics, predictive=None,
                    confidence={"sample": len(history)}, sparkline=[*balances[:-1:stride], balances[-1]],
                    eligible=bool(history) and not fitted and not embargoed, **advanced), None
    timed = [t for t in replay.tickets if t["decision"] == "selected"
             and (not accumulated or t["status"] == "pending" or timing[t["match_id"]] >= start)]
    risk = _scenario_risk(timed, metrics["initial_capital_cents"], replay.protected_reserve_cents,
                          start if accumulated else None, timing) if history else None
    control = _control(history, metrics["volume_cents"], metrics["peak_exposure_cents"],
                       metrics["initial_capital_cents"], replay.protected_reserve_cents)
    scores, diagnostics = _signals(metrics, history, opportunities, risk, control)
    sports_history = [t for t in history if timing.sports_at.get(t["match_id"], _stamp(t["settled_at"])) < cutoff]
    q = quality.observation_quality([
        cai.Observation(cai.Opportunity(t["match_id"], t["league"], t["market"], _stamp(t["kickoff"]),
                                       t["probability"], t["price"]), _stamp(t["settled_at"]),
                        t.get("traditional_outcome", t["status"]) == "won", t["stake_cents"], t["profit_cents"]) for t in sports_history
    ])
    reasons = []
    if fitted:
        reasons.append("Referencia ajustada con los resultados del periodo. Excluida del Top 3.")
    elif embargoed:
        reasons.append("La configuración congelada aún no existía al decidir.")
    elif not history:
        reasons.append("Sin aciertos o fallos registrados antes del cierre.")
    if not control and history:
        reasons.append("Control emparejado no evaluable con el mismo volumen, pico y liquidez.")
    if q["isolated_dependency"]:
        reasons.append("Una liquidación explica más de la mitad del beneficio neto.")
    weaknesses = sorted((value, key) for key, value in scores.items() if value is not None)
    if weaknesses:
        reasons.extend(key for _, key in weaknesses[:2])
    # Same selections with stakes and totals in 0.1%-of-opening bins.
    # This folds cent-level variants without hiding changes in match exposure.
    quantum = max(1, metrics["initial_capital_cents"] // 1000)
    def bin_value(value):
        return (value + quantum // 2) // quantum
    fingerprint = hashlib.sha256(_json((
        metrics["initial_capital_cents"], metrics["protected_reserve_cents"],
        sorted((t["match_id"], t["market"], bin_value(t["stake_cents"]), t["status"]) for t in timed),
        bin_value(metrics["net_profit_cents"]), bin_value(metrics["peak_exposure_cents"]),
        metrics["opportunities"], metrics["abstained"],
    )).encode()).hexdigest()[:20]
    metrics = lab._present_adaptive_reserve(family, params, metrics, capital)
    row = dict(method=name, family=family, metrics=metrics, scores=scores, risk=risk, control=control, diagnostics=diagnostics,
               eligible=bool(history) and not fitted and not embargoed, retrospective_fit=fitted,
               fingerprint=fingerprint, reasons=reasons,
               confidence=dict(sample=len(history), days=diagnostics["settlement_days"],
                               hit_interval=quality.interval(sum(t.get("traditional_outcome", t["status"]) == "won"
                                                                 for t in sports_history), len(sports_history)), **q))
    if not want_detail:
        return row, None
    scoped_tickets = {t["match_id"]: t for t in (*opportunities, *timed)}
    detail = dict(
        curve=curve,
        tickets=[{**t, "status": t["status"] if t["decision"] == "selected" else "abstained",
                  "settled_at": timing[t["match_id"]].isoformat() + "Z" if t["status"] in (*SETTLED, "void")
                  and t["decision"] == "selected" else None,
                  "inherited": accumulated and _stamp(t["decision_at"]) < start}
                 for t in sorted(scoped_tickets.values(), key=lambda t: (_stamp(t["decision_at"]), t["match_id"]), reverse=True)],
    )
    return row, detail


def _build(db, *, period, lower, upper, scope, competition, market_scope, accumulated, capital, now, round_number,
           cohort="all", only=None, compact=False, requested_method=None, research=False, strict_observed=False):
    inputs = lab.HistoricalInputs(db)
    start, end = _window(period, lower, upper, now)
    data, start, cutoff = _shared_inputs(inputs, scope=scope, competition=competition, period=period,
                                         start=start, end=end, now=now, round_number=round_number, accumulated=accumulated)
    configs = _catalog(db)
    if requested_method:
        configs = {name: config for name, config in configs.items() if name == requested_method}
    # Un `detail` ya trae su propio market_scope en el id (3er segmento) --
    # no hace falta recorrer los otros dos para servir una sola combinación.
    scopes = (only[2],) if only else (MARKET_SCOPES if market_scope == COMBINED_MARKET_SCOPE else (market_scope,))
    if compact:
        predictive = {}
        pending = []
    else:
        predictive = _predictive_accuracy(db, scope=scope, competition=competition, cohort=cohort, period=period,
                                          round_number=round_number, date_from=lower, date_to=upper)
        pending = lab.pending_settlements(db, scope=scope, competition=competition, market_scope="all", cohort=cohort,
                                          period=period, round_number=round_number, date_from=lower, date_to=upper,
                                          inputs=inputs)
    first_capture = lab.first_capture_at(db)
    rows = []
    detail = None
    for scope_value in scopes:
        scenarios, evidence = _scenario_inputs(inputs, data, start, cutoff, scope_value, accumulated)
        frozen = _frozen_universes(db, configs, scope, competition, scope_value)
        ledger_counts, bots = _prospective(db, scope_value, scope, competition, capital) if not only and not strict_observed and (not compact or research) else ({}, {})
        if any(c.method == "kelly" for c in configs.values()) and (
            not only or (configs.get(only[3]) and configs[only[3]].method == "kelly")
        ):
            inputs.load_reliability([item for key, (selected, _) in scenarios.items()
                                     if not only or (*key, scope_value) == only[:3]
                                     for item in selected])
        for (strategy, band), (selected, members) in scenarios.items():
            if only and (strategy, band, scope_value) != only[:3]:
                continue
            if research and strict_observed:
                timing = lab._observed_history_times(db, selected, evidence=evidence)
                selected = [(fixture, pick if fixture["match_id"] in timing.observed else {**pick, "outcome": "pending"})
                            for fixture, pick in selected]
            if compact:
                outcomes = [lab_settlement.economic_outcome(decision) for fixture, decision in selected
                            if fixture["match_id"] in members and decision["outcome"] in SETTLED]
                if outcomes:
                    wins = outcomes.count("won")
                    predictive[strategy, band, scope_value] = dict(
                        wins=wins, losses=len(outcomes) - wins, settled=len(outcomes), accuracy=wins / len(outcomes),
                    )
            prediction_quality = None
            if research:
                timing = lab._observed_history_times(db, selected, evidence=evidence)
                prediction_quality = eq.prediction_metrics([
                    (fixture, decision) for fixture, decision in selected
                    if fixture["match_id"] in members and timing.sports_at[fixture["match_id"]] < cutoff
                ])
            methods = configs.items() if compact and not only else (*configs.items(), (lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME, None))
            for name, config in methods:
                if research and config.method == "optimal_fraction":
                    continue
                if only and name != only[3]:
                    continue
                if (config and config.method == "optimal_fraction" and config.params.get("universe")
                        and config.id not in frozen[strategy, band]):
                    continue
                row, current_detail = _scenario(config, selected, members, inputs, evidence, start, cutoff,
                                                accumulated, capital, fitted=config is None, want_detail=bool(only), compact=compact, research=research)
                row.update(id=f"{strategy}:{band}:{scope_value}:{name}", strategy=strategy, band=band,
                          market_scope=scope_value, scope=scope, predictive=predictive.get((strategy, band, scope_value)))
                if research:
                    row["prediction_quality"] = prediction_quality
                if config:
                    bot = bots.get((strategy, band, config.method, _json(config.params)))
                    n = ledger_counts.get((strategy, band, config.id), 0)
                    row["evidence"] = {
                        "status": "validated" if bot and bot["validated"] else
                                  "preliminary" if (bot and bot["n"]) or n else "retrospective",
                        "ledger_settled": n, "supervisor": bot,
                    }
                rows.append(row)
                if only:
                    detail = current_detail
    if research:
        eq.score_rows(rows)
    return dict(rows=rows, detail=detail, start=start.isoformat() + "Z", end=cutoff.isoformat() + "Z",
                mode="accumulated" if accumulated else "independent", pending_settlements=pending,
                first_capture_at=first_capture.isoformat() + "Z" if first_capture else None)


# Criterios de orden directos (seccion 7): sobre metricas ya calculadas, no
# una puntuacion nueva. "accuracy" usa el acierto PREDICTIVO de todas las
# selecciones (independiente del metodo, ver `_predictive_accuracy`), nunca
# el acierto de las solo financiadas -- esa es la distincion que pide el
# usuario. "drawdown" invierte el signo: menor caida es mejor.
_RAW_METRIC_CATEGORIES = {
    "profit": lambda row: row["metrics"]["net_profit_cents"],
    "roi": lambda row: row["metrics"]["roi"],
    "accuracy": lambda row: row["predictive"]["accuracy"] if row["predictive"] else None,
    "streak": lambda row: row["metrics"]["current_win_streak"],
    "drawdown": lambda row: -row["metrics"]["max_drawdown_pct"],
}


def _category_value(row, category):
    if category in _RAW_METRIC_CATEGORIES:
        return _RAW_METRIC_CATEGORIES[category](row)
    if category == "growth":
        return row["diagnostics"]["log_growth"]
    return None


def _sorted(rows, weights, category):
    def precedence(row):
        grade = quality.grade(row["scores"], weights)["lower"]
        secondary = (_category_value(row, category) if category in (*_RAW_METRIC_CATEGORIES, "growth") else
                     row["scores"].get(category) if category not in ("general", "pareto") else grade)
        return (not row["eligible"], secondary is None, -(secondary or 0), -grade, row["id"])
    return sorted(rows, key=precedence)


def _format(data, weights, category, family, grouped, page, size, min_settled=0, only_strategy=None, only_band=None):
    rows = [{**r, "grade": quality.grade(r["scores"], weights)} for r in data["rows"]]
    eligible = [r for r in rows if r["eligible"]]
    ordered = _sorted(rows, weights, category)
    alternatives = defaultdict(list)
    for row in _sorted(eligible, weights, "general"):
        alternatives[row["fingerprint"]].append(row["id"])
    pareto_count = 0
    points = {(r["diagnostics"]["log_growth"], r["metrics"]["max_drawdown_pct"]) for r in eligible
              if r["diagnostics"]["log_growth"] is not None}
    frontier = set()
    best_dd = float("inf")
    for growth, drawdown in sorted(points, key=lambda p: (-p[0], p[1])):
        if drawdown < best_dd:
            frontier.add((growth, drawdown))
            best_dd = drawdown
    variants = []
    for i, weight in enumerate(weights):
        if not weight:
            continue
        for factor in (.8, 1.2):
            values = [w * factor if j == i else w for j, w in enumerate(weights)]
            variants.append(tuple(100 * w / sum(values) for w in values))

    def representatives(sequence):
        seen = set()
        for row in sequence:
            if row["eligible"] and grouped and row["fingerprint"] in seen:
                continue
            if row["eligible"]:
                seen.add(row["fingerprint"])
            yield row

    positions = defaultdict(list)
    for weighting in [weights, *variants]:
        for index, row in enumerate(representatives(_sorted(eligible, weighting, "general")), 1):
            positions[row["id"]].append(index)
    for row in rows:
        key = (row["diagnostics"]["log_growth"], row["metrics"]["max_drawdown_pct"])
        row["pareto"] = row["eligible"] and key in frontier
        row["equivalent"] = len(alternatives[row["fingerprint"]]) or 1
        row["related"] = [key for key in alternatives[row["fingerprint"]] if key != row["id"]][:10]
        moves = positions.get(row["id"])
        row["sensitivity"] = [min(moves), max(moves)] if moves else None
        if row["pareto"]:
            pareto_count += 1
    top = list(representatives(_sorted(eligible, weights, "general")))[:3]
    # Filtros de estrategia/banda (seccion 6 del rediseno de "Mejores
    # estrategias"): recortan `table` sobre filas YA calculadas -- nunca
    # estrechan lo que `_build` evalua (sigue siendo el catalogo completo).
    table = [r for r in ordered if (not family or r["family"] == family)
             and (not only_strategy or r["strategy"] == only_strategy)
             and (not only_band or r["band"] == only_band)
             and (category == "general" or category == "pareto" and r["pareto"]
                  or category in _RAW_METRIC_CATEGORIES and _category_value(r, category) is not None
                  or category not in ("general", "pareto", *_RAW_METRIC_CATEGORIES)
                  and r["scores"].get(category) is not None)]
    table = list(representatives(table))
    # El minimo de liquidadas (seccion 6) solo recorta la tabla mostrada --
    # nunca se relaja solo para rellenarla; `below_min_settled` le dice al
    # frontend cuantas filas se ocultaron para que muestre el aviso.
    before_min_settled = len(table)
    if min_settled:
        table = [r for r in table if r["confidence"]["sample"] >= min_settled]
    pages = max(1, math.ceil(len(table) / size))
    page = min(page, pages)
    return dict(
        start=data["start"], end=data["end"], mode=data["mode"], method_version=quality.VERSION, engine_version=f"capital-batch-v1/replay-{lab.MATH_VERSION}",
        weights=dict(zip(quality.COMPONENTS, weights)), top=top, evaluated=len(rows), eligible=len(eligible),
        pareto_count=pareto_count, page=page, pages=pages, total=len(table), detail=data["detail"],
        rows=table[(page - 1) * size: page * size],
        min_settled=min_settled, below_min_settled=before_min_settled - len(table),
        pending_settlements=data["pending_settlements"], first_capture_at=data["first_capture_at"],
        max_profit=max(eligible, key=lambda r: r["metrics"]["net_profit_cents"], default=None),
        max_profit_reference=max((r for r in rows if r["confidence"]["sample"]),
                                 key=lambda r: r["metrics"]["net_profit_cents"], default=None),
    )


_COMPACT_COLUMN_KEYS = {
    "strategy": lambda row: row["strategy"],
    "scope": lambda row: row["scope"],
    "band": lambda row: shadow.BANDS[row["band"]],
    "market": lambda row: row["market_scope"],
    "method": lambda row: row["method"],
    "wins": lambda row: (row["predictive"] or {}).get("wins"),
    "losses": lambda row: (row["predictive"] or {}).get("losses"),
    "funded": lambda row: row["confidence"]["sample"],
    "settled": lambda row: (row["predictive"] or {}).get("settled"),
    "risk": lambda row: row["metrics"]["max_drawdown_pct"],
    "equilibrium": lambda row: (row.get("historical") or {}).get("score"),
    "recovery": lambda row: (row.get("historical") or {}).get("recovery_factor"),
    "predictive": lambda row: (row.get("prediction_quality") or {}).get("implied_brier_gain"),
    "consistency": lambda row: (row.get("historical") or {}).get("positive_weeks"),
    "exposure": lambda row: (row.get("historical") or {}).get("peak_exposure_pct"),
    "large_loss": lambda row: (row.get("historical") or {}).get("large_loss_risk"),
    "risk_growth": lambda row: (row.get("historical") or {}).get("risk_adjusted_growth"),
    "drawdown": lambda row: row["metrics"]["max_drawdown_pct"],
}


def _format_compact(data, category, page, size, minimum, strategy, band, method, market, positive, drawdown, column_sort=None, direction="desc"):
    eligible = [r for r in data["rows"] if r["eligible"]]
    metric = (_COMPACT_COLUMN_KEYS.get(column_sort or category) or _RAW_METRIC_CATEGORIES.get(column_sort or category)
              or _RAW_METRIC_CATEGORIES["profit"])
    table = [r for r in eligible if (not strategy or r["strategy"] == strategy)
             and (not band or r["band"] == band)
             and (not method or r["method"] == method)
             and (not market or r["market_scope"] == market)
             and (not positive or r["metrics"]["net_profit_cents"] > 0)
             and (drawdown is None or r["metrics"]["max_drawdown_pct"] <= drawdown)
             and metric(r) is not None]
    def sample(row):
        return row.get("classification_sample", row["confidence"]["sample"])

    shown = [r for r in table if sample(r) >= minimum]
    shown.sort(key=sample, reverse=True)
    shown.sort(key=metric, reverse=direction == "desc")
    pages = max(1, math.ceil(len(shown) / size))
    page = min(page, pages)
    return dict(**{key: value for key, value in data.items() if key != "rows"},
                top=shown[:3], rows=shown[(page - 1) * size:page * size], evaluated=len(data["rows"]),
                eligible=len(eligible), min_settled=minimum, below_min_settled=len(table) - len(shown),
                total=len(shown), pages=pages, page=page, pareto_count=0, max_profit=None)


def ranking(db, *, period="weekend", lower=None, upper=None, scope="all", competition=None,
            market_scope="all", accumulated=False, capital=30000, weights=quality.DEFAULT_WEIGHTS,
            category="general", family=None, grouped=True, page=1, size=20, detail=None, now=None,
            round_number=None, min_settled=0, only_strategy=None, only_band=None, compact=False, method=None, only_market=None,
            positive=False, drawdown=None, refresh=0, column_sort=None, direction="desc"):
    now = now or datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    _window(period, lower, upper, now)
    if period == "round" and round_number is None:
        raise ValueError("Indica un número de jornada.")
    if market_scope not in (*MARKET_SCOPES, COMBINED_MARKET_SCOPE):
        raise ValueError("Ámbito de mercado desconocido.")
    if only_strategy and only_strategy not in shadow.WEIGHTS:
        raise ValueError("Estrategia desconocida.")
    if only_band and only_band not in shadow.BANDS:
        raise ValueError("Rango de cuota desconocido.")
    # A PostgreSQL visibility snapshot covers corrections, config edits,
    # settlements and published evidence, including writes from the scheduler.
    only = None
    if detail:
        parts = detail.split(":", 3)
        if len(parts) != 4 or parts[0] not in shadow.WEIGHTS or parts[1] not in shadow.BANDS or parts[2] not in MARKET_SCOPES:
            raise ValueError("Combinación desconocida.")
        only = tuple(parts)
    args = dict(period=period, lower=lower, upper=upper, scope=scope, competition=competition,
                market_scope=market_scope, accumulated=accumulated, capital=capital, now=now, only=only, round_number=round_number, compact=compact and not detail,
                requested_method=method if compact and not detail else None)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        if compact and not detail:
            # Keep table, pagination and navigation on a stable result for
            # five minutes. The payload retains the actual scoring cutoff.
            cache_args = {**args, "now": now.replace(minute=now.minute // 5 * 5), "refresh": refresh}
            revision = None
        else:
            cache_args = args
            revision = db.execute(text("SELECT pg_current_snapshot()::text")).scalar_one()
        key = (quality.VERSION, lab.MATH_VERSION, cai.VERSION, revision, _json(cache_args))
        data = CACHE.get(key, lambda: _build(db, **args))
    else:
        data = _build(db, **args)
    if detail and not data["rows"]:
        raise ValueError("Combinación desconocida.")
    if compact and not detail:
        return _format_compact(data, category, page, size, min_settled, only_strategy, only_band,
                               method, only_market, positive, drawdown, column_sort, direction)
    return _format(data, weights, category, family, grouped, page, size, min_settled, only_strategy, only_band)
