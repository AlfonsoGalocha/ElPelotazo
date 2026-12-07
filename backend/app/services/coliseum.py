"""Settled virtual ledgers and paired resampling of observed Madrid matchdays."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import json
from zoneinfo import ZoneInfo
import base64
import zlib

import numpy as np
from sqlalchemy import func, text
from sqlalchemy.orm import load_only

from backend.app.config.settings import get_settings
from backend.app.db.models.bot_center import Bot, BotConfig, BotCenterDecision as D, BotSettlement as S, SupervisorReport
from backend.app.db.models.matches import Match
from backend.app.db.models.core import Competition
from backend.app.db.models.publication import StrategyCapture
from backend.app.services.capital_lab import _kelly_inputs
from backend.app.services.prematch import capture_choice
from backend.app.services import adaptive_capital as cai
from backend.app.services.bot_center_engine import _apply_exposure_rules
from backend.app.services.capital_allocation import Request, VERSION as ALLOCATION_VERSION, resolve_batch
from backend.app.services.capital_methods import LedgerState, METHOD_SIZERS, StakeDecision, build_stake_decision, request_stake

MADRID = ZoneInfo("Europe/Madrid")
CATEGORIES = ("legionarios", "gladiadores", "campeones", "kamikazes")
REPORT = "coliseum_v1"
NOTICE = "Muestra insuficiente"
LABEL = "Resultado esperado · estimación"


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def day(at):
    return at.replace(tzinfo=timezone.utc).astimezone(MADRID).date().isoformat()


def rules():
    settings = get_settings()
    values = {key: getattr(settings, f"coliseum_{key}") for key in
              ("paths", "seed", "risk_low", "risk_middle", "risk_high", "ruin_badge",
               "drawdown_badge", "champion_ruin", "champion_drawdown")}
    if not values["risk_low"] < values["risk_middle"] < values["risk_high"]:
        raise ValueError("Los umbrales de exposición deben ser ascendentes")
    return values


def progression(config):
    method = config.capital_method.casefold().replace("'", "").replace("’", "").replace("_", "")
    return method in {"martingala", "martingale", "fibonacci", "dalembert"} or bool(
        config.capital_method_params.get("progression_after_loss"))


def category(exposure, marked, policy):
    if marked or exposure > policy["risk_high"]:
        return CATEGORIES[3]
    if exposure >= policy["risk_middle"]:
        return CATEGORIES[2]
    return CATEGORIES[1] if exposure >= policy["risk_low"] else CATEGORIES[0]


def stake_rule(config):
    params = config.capital_method_params
    method = config.capital_method
    if method == "fixed":
        return f"{params['stake_cents'] / 100:.2f} € virtuales por selección"
    if method in ("percent", "optimal_fraction"):
        return f"{params['fraction']:.2%} del efectivo disponible"
    if method == "reserve":
        return f"{params['base_stake_cents'] / 100:.2f} € con reserva protegida del {params['reserve_fraction']:.0%}"
    if method == "reinvestment":
        return f"{params['base_stake_cents'] / 100:.2f} € de base; reinversión posterior de hasta {params['profit_fraction']:.0%}"
    if method == "kelly":
        return f"Kelly fraccionado ({params['kelly_fraction']:.0%}), ajustado por confianza y drawdown"
    if method == "cai":
        return f"CAI v{cai.engine_version(params)} · {params.get('policy', 'perfil ' + str(params.get('profile', 0)))}"
    return method


def event_stream(rows):
    for index, (decision, settlement, _) in enumerate(rows):
        yield decision.decision_at, 0, index
        yield settlement.settled_at, 1, index


def real_metrics(initial, rows):
    equity = peak = initial
    committed = exposure_peak = area = elapsed = max_dd = 0
    underwater_bets = 0
    underwater_days = set()
    bets = wins = losses = 0
    volume = 0
    last = fallen = None
    daily = {}
    evidence = set()
    fixtures = set()
    for at, kind, i in sorted(event_stream(rows)):
        if last is not None:
            seconds = (at - last).total_seconds()
            area += seconds * (committed / equity if equity > 0 else 0)
            elapsed += seconds
        last = at
        d, s, _ = rows[i]
        if kind == 0:
            committed += d.stake_cents
        else:
            committed -= d.stake_cents
            if s.status != "void":
                bets += 1
                wins += s.status == "won"
                losses += s.status == "lost"
                volume += d.stake_cents
                evidence.add((d.match_id, d.market))
                fixtures.add(d.match_id)
            stamp = day(d.kickoff_utc)
            bucket = daily.setdefault(stamp, {"net": 0, "opening": equity, "settled": 0})
            bucket["net"] += s.profit_cents
            bucket["settled"] += s.status != "void"
            equity += s.profit_cents
            peak = max(peak, equity)
            dd = (peak - equity) / max(peak, 1)
            max_dd = max(max_dd, dd)
            if dd:
                underwater_bets += 1
                underwater_days.add(stamp)
            else:
                underwater_bets = 0
                underwater_days.clear()
            if fallen is None and (equity < initial * .1 or dd > .5):
                fallen = at.isoformat() + "Z"
        if equity:
            exposure_peak = max(exposure_peak, committed / equity)
    return dict(initial=initial, equity=equity, peak=peak, net=equity-initial, roi=(equity-initial)/volume if volume else None,
                life=equity/max(peak, 1), max_dd=max_dd, drawdown=(peak-equity)/max(peak, 1),
                underwater_bets=underwater_bets, underwater_days=len(underwater_days),
                exposure_max=exposure_peak, exposure_mean=area/elapsed if elapsed else 0,
                worst_day=min((x["net"]/max(1, x["opening"]) for x in daily.values()), default=None),
                settled=bets, matches=len(fixtures), observations=len(evidence),
                days=sum(x["settled"] > 0 for x in daily.values()), wins=wins, losses=losses,
                volume=volume, daily=daily, fallen_at=fallen)


def matchdays(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[day(row[0].kickoff_utc)].append(row)
    blocks = [grouped[key] for key in sorted(grouped)]
    # An open position crossing blocks cannot be resampled independently.
    for left, right in zip(blocks, blocks[1:]):
        if max(row[1].settled_at for row in left) >= min(row[0].decision_at for row in right):
            return None
    return blocks


def inventory(rows):
    return sorted((day(d.kickoff_utc), d.match_id, d.market, s.status) for d, s, _ in rows)


def allocation_versions(rows):
    return {((getattr(decision, "capital_config_snapshot", None) or {}).get("allocation") or {})
            .get("version", "legacy") for decision, _, _ in rows}


def replay(config, blocks, indices, *, stress=None, verify=False, kelly=None):
    """Reuse the live stake functions, applying outcomes only at settlement."""
    initial = config.initial_capital_cents
    equity = available = peak = initial
    committed = profit = loss = max_dd = 0
    ruined = False
    observations = []
    at_base = datetime(2000, 1, 1)
    method, params = config.capital_method, config.capital_method_params
    versions = {version for index in indices for version in allocation_versions(blocks[index])}
    if len(versions) > 1:
        return None
    batched_allocation = versions == {ALLOCATION_VERSION}
    reserve = int(initial * params.get("reserve_fraction", 0)) if batched_allocation and method == "reserve" else 0
    available -= reserve
    settled_count = 0
    for step, index in enumerate(indices):
        rows = blocks[index]
        first = min(d.decision_at for d, _, _ in rows)
        shift = timedelta(days=(at_base.date() - first.date()).days)
        if first + shift < at_base:
            shift += timedelta(days=1)
        pending = {}
        daily_stakes = defaultdict(int)
        for (original_at, kind), group in groupby(sorted(event_stream(rows)), key=lambda event: event[:2]):
            at = original_at if verify else original_at + shift
            batch = list(group)
            if kind == 0:
                state = LedgerState(available, committed, reserve, profit, loss, peak, settled_count, initial)
                opportunities = {}
                allocations = {}
                if method == "cai":
                    for _, _, i in batch:
                        d, _, league = rows[i]
                        opportunities[i] = cai.Opportunity(d.match_id, league, d.market, at + (d.kickoff_utc-d.decision_at),
                            d.probability, d.odds_price,
                            ((d.capital_config_snapshot or {}).get("adaptive") or {}).get("uncertainty_width", .24))
                    allocations, _ = cai.allocate(params, state, list(opportunities.values()), observations,
                                                  [(opp, stake) for stake, opp in pending.values() if stake], at)
                if batched_allocation:
                    intents = []
                    for _, _, i in batch:
                        d, _, _ = rows[i]
                        if method == "cai":
                            stake = allocations[d.match_id]
                            intent = StakeDecision("selected" if stake else "abstained", stake, "cai")
                        elif method == "kelly":
                            pick, prediction, reliability = kelly[d.id]
                            intent = request_stake(method, params, state, pick, prediction=prediction,
                                                   reliability=reliability, decision_at=d.decision_at)
                        else:
                            intent = request_stake(method, params, state, {"probability": d.probability, "price": d.odds_price})
                        intents.append(Request(i, intent, max(1, params.get("min_stake_cents", 0))))
                    resolved = resolve_batch(state, intents, config.exposure_rules,
                        pending_count=sum(stake > 0 for stake, _ in pending.values()),
                        daily_stake_cents=daily_stakes[original_at.date()])
                    for _, _, i in batch:
                        stake = resolved[i][0].stake_cents
                        if verify and stake != rows[i][0].stake_cents:
                            return None
                        daily_stakes[original_at.date()] += stake
                        pending[i] = stake, opportunities.get(i)
                        available -= stake
                        committed += stake
                    continue
                for _, _, i in batch:
                    d, _, _ = rows[i]
                    if method == "cai":
                        stake = allocations[d.match_id]
                        result = StakeDecision("selected" if stake else "abstained", stake, "cai")
                    else:
                        state = LedgerState(available, committed, reserve, profit, loss, peak, settled_count, initial)
                        if method == "kelly":
                            pick, prediction, reliability = kelly[d.id]
                            result = build_stake_decision(method, params, state, pick, prediction=prediction,
                                                          reliability=reliability, decision_at=d.decision_at)
                        else:
                            result = build_stake_decision(method, params, state, {"probability": d.probability, "price": d.odds_price})
                    result = _apply_exposure_rules(result, config.exposure_rules, available_cents=available,
                        pending_count=sum(stake > 0 for stake, _ in pending.values()),
                        daily_stake_cents=daily_stakes[original_at.date()])
                    stake = result.stake_cents
                    if verify and stake != d.stake_cents:
                        return None
                    daily_stakes[original_at.date()] += stake
                    pending[i] = stake, opportunities.get(i)
                    available -= stake
                    committed += stake
            else:
                for _, _, i in batch:
                    d, settlement, _ = rows[i]
                    stake, opportunity = pending.pop(i)
                    status = settlement.status
                    if status == "won" and stress is not None and (step, d.match_id, d.market) in stress:
                        status = "lost"
                    version = cai.engine_version(params) if method == "cai" else 1
                    net = (cai.winning_profit(stake, d.odds_price, version) if status == "won" else
                           -stake if status == "lost" else 0)
                    if verify and net != settlement.profit_cents:
                        return None
                    if stake and opportunity and status != "void":
                        observations.append(cai.Observation(opportunity, at, status == "won", stake, net))
                    settled_count += bool(stake)
                    committed -= stake
                    available += stake + net
                    profit += max(net, 0)
                    loss += max(-net, 0)
                    equity += net
                    peak = max(peak, equity)
                    max_dd = max(max_dd, (peak-equity)/max(1, peak))
                    ruined |= equity < initial * .1
        at_base = max(s.settled_at for _, s, _ in rows) + shift + timedelta(seconds=1)
    return equity, max_dd, ruined


def _encode(values):
    return base64.b64encode(zlib.compress(np.asarray(values, dtype="<i8").tobytes())).decode()


@lru_cache(maxsize=256)
def _decode(value):
    return np.frombuffer(zlib.decompress(base64.b64decode(value)), dtype="<i8")


def stress_mask(blocks, indices, seed, percentage):
    random = np.random.default_rng(seed)
    wins = [(step, d.match_id, d.market) for step, index in enumerate(indices)
            for d, s, _ in sorted(blocks[index], key=lambda row: (row[0].match_id, row[0].market))
            if s.status == "won"]
    count = round(len(wins)*percentage/100)
    return {wins[index] for index in random.choice(len(wins), size=count, replace=False)}


def bootstrap(config, rows, policy, stress=0, kelly=None):
    if len(allocation_versions(rows)) > 1:
        return None, "La muestra mezcla versiones del motor de capital"
    blocks = matchdays(rows)
    if not blocks:
        return None, "Las jornadas se solapan o todavía no hay liquidaciones"
    method = config.capital_method
    if method not in {*METHOD_SIZERS, "cai"} or method == "kelly" and (not kelly or any(d.id not in kelly for d, _, _ in rows)):
        return None, "Falta evidencia congelada suficiente para reproducir el método"
    if any(d.bot_config_id != config.id for d, _, _ in rows):
        return None, "La muestra combina versiones de configuración"
    if replay(config, blocks, range(len(blocks)), verify=True, kelly=kelly) is None:
        return None, "La reproducción de los importes históricos no coincide"
    random = np.random.default_rng(policy["seed"])
    samples = random.integers(len(blocks), size=(policy["paths"], len(blocks)))
    # Repeated draws of the same block indices share an exact replay.
    cache = {}
    finals, drawdowns, ruins = [], [], []
    for path, indices in enumerate(samples):
        key = tuple(indices)
        if stress:
            result = replay(config, blocks, key, stress=stress_mask(blocks, indices, policy["seed"]+path, stress), kelly=kelly)
        else:
            if key not in cache:
                cache[key] = replay(config, blocks, key, kelly=kelly)
            result = cache[key]
        equity, drawdown, ruined = result
        finals.append(equity)
        drawdowns.append(drawdown)
        ruins.append(ruined)
    final = np.asarray(finals)
    p5, p25, median, p75, p95 = (float(x) for x in np.percentile(final, [5, 25, 50, 75, 95]))
    growth = float(np.median(np.log(np.maximum(final, 1)/config.initial_capital_cents)))
    return dict(expected=median, p5=p5, p25=p25, p75=p75, p95=p95, growth=growth,
                ratio=growth/max(.001, float(np.median(drawdowns))),
                drawdown_risk=float(np.mean(np.asarray(drawdowns) > .5)), ruin=float(np.mean(ruins)),
                sample=sum(s.status != "void" for _, s, _ in rows), days=len(blocks),
                path=_encode(final)), None


def _hash(value):
    return sha256(json.dumps(value, default=str, sort_keys=True).encode()).hexdigest()[:24]


def latest(db, stress=0, combination=None):
    scope = f"coliseum:{stress}" + (":" + ":".join(combination) if combination else "")
    return (db.query(SupervisorReport).filter_by(report_type=REPORT, scope=scope)
            .order_by(SupervisorReport.run_at.desc(), SupervisorReport.id.desc()).first())


def refresh(db):
    """Materialize only when settlement evidence or configuration changed."""
    if db.get_bind().dialect.name == "postgresql":
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(391780311)")):
            return 0
    policy = rules()
    modes = sorted({0, get_settings().coliseum_stress_percent})
    bots = (db.query(Bot, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id)
            .filter(Bot.status.in_(("active", "paused")), BotConfig.experimental_group.is_distinct_from("prematch_pilot"))
            .order_by(Bot.id).all())
    cursor = db.query(func.count(S.decision_id), func.max(S.settled_at)).one()
    revision = _hash((REPORT, "replay-log-v2", policy, modes, day(now_utc()), tuple(cursor), [(bot.id, cfg.id) for bot, cfg in bots]))
    needed = [mode for mode in modes if not (stored := latest(db, mode)) or stored.payload.get("revision") != revision]
    if not needed:
        return 0
    data = defaultdict(list)
    incomplete = defaultdict(set)
    as_of = now_utc()
    for bot_id, kickoff in (db.query(D.bot_id, D.kickoff_utc).outerjoin(S, S.decision_id == D.id)
        .filter(D.bot_id.in_([bot.id for bot, _ in bots]), D.decision == "selected", D.decision_at <= as_of,
                D.kickoff_utc <= as_of, (S.decision_id.is_(None) | (S.settled_at > as_of))).distinct()):
        incomplete[bot_id].add(day(kickoff))
    for decision, settlement, league in (db.query(D, S, Competition.code).join(S, S.decision_id == D.id)
        .join(Match, Match.id == D.match_id).join(Competition, Competition.id == Match.competition_id).filter(D.bot_id.in_([bot.id for bot, _ in bots]),
            D.decision == "selected", D.decision_at <= S.settled_at, S.settled_at <= as_of,
            S.status.in_(("won", "lost", "void")), D.odds_price > 1, D.probability.is_not(None))
        .options(load_only(D.id, D.bot_id, D.bot_config_id, D.match_id, D.strategy_capture_match_id, D.strategy, D.band,
                           D.market_scope, D.market, D.decision_at, D.kickoff_utc, D.stake_cents, D.odds_price,
                           D.probability, D.capital_config_snapshot),
                 load_only(S.decision_id, S.settled_at, S.status, S.profit_cents))
        .order_by(D.bot_id, D.decision_at, D.match_id, D.id).yield_per(1000)):
        data[decision.bot_id].append((decision, settlement, league))
    prepared = []
    for bot, cfg in bots:
        rows = data[bot.id]
        real = real_metrics(cfg.initial_capital_cents, rows)
        marked = progression(cfg)
        excluded = incomplete[bot.id] | {day(as_of)}
        replay_rows = [entry for entry in rows if day(entry[0].kickoff_utc) not in excluded]
        universe = _hash((cfg.strategy, cfg.band, cfg.market_scope, cfg.competition_scope,
                          sorted(cfg.competition_codes or []), sorted(cfg.allowed_markets or []),
                          cfg.initial_capital_cents, inventory(rows), sorted(excluded & {day(d.kickoff_utc) for d, _, _ in rows})))
        prepared.append((bot, cfg, replay_rows, dict(id=bot.id, name=cfg.name, method=cfg.capital_method,
            rule=stake_rule(cfg), strategy=cfg.strategy, band=cfg.band, market_scope=cfg.market_scope,
            category=category(real["exposure_mean"], marked, policy), progression=marked,
            capital_allocation_versions=sorted(allocation_versions(rows)),
            universe=universe, **real)))
    kelly_ids = {d.strategy_capture_match_id for _, cfg, rows, _ in prepared if cfg.capital_method == "kelly"
                 for d, _, _ in rows if d.strategy_capture_match_id}
    captures = {c.match_id: c.payload for c in db.query(StrategyCapture).filter(StrategyCapture.match_id.in_(kelly_ids))} if kelly_ids else {}
    reliability = defaultdict(dict)
    kelly_sources = {}
    for _, cfg, rows, _ in prepared:
        if cfg.capital_method != "kelly":
            continue
        for d, _, league in rows:
            payload = captures.get(d.strategy_capture_match_id)
            market_scope = "only_corners" if d.market_scope == "corners_only" else d.market_scope
            pick = capture_choice(payload, d.strategy, d.band, market_scope) if payload else None
            if (not pick or (pick["market"], pick["price"], pick["probability"]) != (d.market, d.odds_price, d.probability)):
                continue
            prediction, reference = _kelly_inputs(db, pick, league, d.decision_at, reliability[d.decision_at])
            if not prediction or prediction.created_at > d.decision_at or not reference:
                continue
            kelly_sources[d.id] = (pick, prediction, reference)
    for mode in needed:
        output = []
        cache = {}
        for bot, cfg, rows, base in prepared:
            key = _hash((sorted(allocation_versions(rows)), cfg.capital_method, cfg.capital_method_params, cfg.exposure_rules, cfg.initial_capital_cents,
                [(d.bot_config_id == cfg.id, d.match_id, d.market, d.decision_at, d.kickoff_utc,
                  d.probability, d.odds_price, d.stake_cents, s.status, s.settled_at, s.profit_cents,
                  ((d.capital_config_snapshot or {}).get("adaptive") or {}).get("uncertainty_width"), league,
                  (d.strategy_capture_match_id, d.id in kelly_sources) if cfg.capital_method == "kelly" else None)
                 for d, s, league in rows]))
            if key not in cache:
                cache[key] = bootstrap(cfg, rows, policy, mode, kelly_sources)
            estimate, unavailable = cache[key]
            output.append({**base, "estimate": estimate, "unavailable": unavailable})
        grouped = defaultdict(list)
        for row in output:
            grouped[row["strategy"], row["band"], row["market_scope"]].append(row)
        meta = dict(revision=revision, policy=policy, stress=mode, available_stress=modes[-1])
        db.add(SupervisorReport(run_at=as_of, scope=f"coliseum:{mode}", report_type=REPORT, created_at=as_of, payload=meta))
        db.add_all([SupervisorReport(run_at=as_of, scope=f"coliseum:{mode}:" + ":".join(combination),
                                    report_type=REPORT, created_at=as_of, payload={**meta, "rows": subset})
                    for combination, subset in grouped.items()])
    return len(needed)


def probability_above(a, b):
    if not a["estimate"] or not b["estimate"] or a["universe"] != b["universe"]:
        return None
    return float(np.mean(_decode(a["estimate"]["path"]) > _decode(b["estimate"]["path"])))


def insufficient(row):
    evidence = row["estimate"] or {}
    return evidence.get("sample", row["settled"]) < 100 or evidence.get("days", row["days"]) < 20


def supervisor_rank(rows):
    return sorted((row for row in rows if row["estimate"]),
                  key=lambda r: (-r["estimate"]["growth"], -r["estimate"]["ratio"], r["id"]))


def leaders(rows):
    ranked = supervisor_rank(rows)
    if not ranked:
        return None, []
    leader = ranked[0]
    return leader, [row for row in ranked[1:] if probability_above(row, leader) >= .25]


def champion(rows, policy):
    safe = [row for row in supervisor_rank(rows) if not row["progression"]
            and row["estimate"]["ruin"] <= policy["champion_ruin"]
            and row["estimate"]["drawdown_risk"] <= policy["champion_drawdown"]]
    if not safe:
        return None, None
    top = safe[0]
    if insufficient(top):
        candidate = next((row for row in safe if row["category"] == "gladiadores"), None)
        return candidate, ("Muestra insuficiente. Líder elegible de Gladiadores" if candidate else
                           "Muestra insuficiente. Todavía no hay un Gladiador elegible")
    tied = [row for row in safe[1:] if not insufficient(row) and .25 <= probability_above(row, top) <= .75]
    winner = min([top, *tied], key=lambda row: row["exposure_mean"])
    return winner, ("Menor exposición media entre candidatos con diferencia no concluyente" if winner != top
                    else "Mayor crecimiento logarítmico mediano entre los candidatos dentro del filtro de seguridad")


def badge(row, top_ids, leader_ids, policy):
    score = row["estimate"]
    if row["progression"] or score and (
        score["ruin"] >= policy["ruin_badge"] or score["drawdown_risk"] >= policy["drawdown_badge"]
    ):
        return "Riesgo de ruina"
    if not score:
        return None
    if row["id"] in top_ids:
        return "Fiable" if row["id"] in leader_ids else "En racha"
    return "En racha" if row["equity"] > score["p75"] else None


def public(row, selected_day=None):
    if row is None:
        return None
    score = row["estimate"]
    distribution = None
    if score:
        distribution = {k: v for k, v in score.items() if k != "path"}
        if score.get("path") and score.get("days", 0) >= 5:
            values = _decode(score["path"])
            limit = max(1, len(values) // 20)
            distribution["cvar_final_cents"] = float(np.partition(values, limit-1)[:limit].mean())
    return {**{k: v for k, v in row.items() if k not in ("estimate", "daily")},
            "estimate": distribution,
            "day_net": row["daily"].get(selected_day, {}).get("net", 0) if selected_day else None,
            "day_settled": row["daily"].get(selected_day, {}).get("settled", 0) if selected_day else None,
            "warning": NOTICE if insufficient(row) else None}


def competition(data, strategy, band, market, universe=None):
    rows = [r for r in data["rows"] if (r["strategy"], r["band"], r["market_scope"]) == (strategy, band, market)]
    groups = defaultdict(list)
    for row in rows:
        groups[row["universe"]].append(row)
    if universe is None and groups:
        universe = max(groups, key=lambda key: (len(groups[key]) if groups[key][0]["settled"] else 0,
                                               groups[key][0]["settled"], len(groups[key])))
    return groups.get(universe, []), [{"id": key, "bots": len(value), "sample": value[0]["settled"]}
                                       for key, value in groups.items()], universe


def category_rows(rows, name, policy):
    group = [row for row in rows if row["category"] == name]
    ranked = sorted((row for row in group if row["settled"] and not row["fallen_at"]),
                    key=lambda r: (-r["net"], r["id"]))
    leader, tied = leaders([row for row in group if not row["fallen_at"]])
    top_ids = {row["id"] for row in ranked[:3]}
    leader_ids = {row["id"] for row in tied}
    if leader:
        leader_ids.add(leader["id"])
    tagged = [{**row, "badge": badge(row, top_ids, leader_ids, policy)} for row in ranked]
    return group, tagged, leader, tied
