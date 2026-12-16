"""Research selector over timestamped Strategy Lab cuts and Capital Lab replays."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import cached_property
from itertools import product
from math import log, tanh
from statistics import correlation, mean

from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalMethodConfig
from backend.app.db.models.modeling import ModelVersion
from backend.app.normalization.competitions import competition_scope_codes
from backend.app.services import capital_lab as lab, capital_ranking as rank
from backend.app.services import historical_equilibrium as eq, lab_settlement, strategy_shadow as shadow
from backend.app.services.bot_research_statistics import block_interval
from backend.app.services.capital_methods import METHOD_SIZERS

VERSION = "selector-v1"
BANK = 30_000
KINDS = {"week": (1, 7), "weekend": (4, 4)}
SCOPES = ("all", "primary", "experimental")
MARKETS = ("all", "no_corners", "corners_only")
WEIGHTS = {"consistency": 25, "risk_return": 20, "recent": 15, "robustness": 15, "efficiency": 10}
MIN_PERIODS = 4
MIN_MATCHES = 30
MIN_DAYS = 8


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def stamp(value):
    return value.isoformat() + "Z"


def period(kind, day):
    weekday, duration = KINDS[kind]
    if day.weekday() != weekday:
        raise ValueError("Inicio de periodo inválido")
    return rank._utc_midnight(day), rank._utc_midnight(day + timedelta(days=duration))


def period_starts(kind, first, last):
    weekday, _ = KINDS[kind]
    day = first + timedelta(days=(weekday - first.weekday()) % 7)
    while day <= last:
        yield day
        day += timedelta(days=7)


def madrid_day(value):
    return value.replace(tzinfo=timezone.utc).astimezone(rank.MADRID).date()


def methods_at(configs, cutoff):
    result = {}
    for config in configs:
        if config["created_at"] >= cutoff or (config["retired_at"] and config["retired_at"] <= cutoff):
            continue
        if config["family"] == "optimal_fraction":
            computed = config["params"].get("computed_at")
            if not computed or rank._stamp(computed) >= cutoff:
                continue
        previous = result.get(config["name"])
        if previous is None or config["version"] > previous["version"]:
            result[config["name"]] = config
    return list(result.values())


def persist_config(config):
    return {**config, "created_at": stamp(config["created_at"]),
            "retired_at": stamp(config["retired_at"]) if config["retired_at"] else None}


def make_candidate(strategy, band, scope, market, config):
    return dict(id=f"{strategy}:{band}:{scope}:{market}:{config['id']}", strategy=strategy,
                band=band, scope=scope, market=market, method=persist_config(config))


def matches_method(candidate):
    method = candidate["method"]
    if method["family"] != "optimal_fraction":
        return True
    universe = method["params"].get("universe") or {}
    if universe.get("scope", "all") != candidate["scope"] or universe.get("competition"):
        return False
    return [candidate["strategy"], candidate["band"], candidate["market"]] in method["allowed"]



def frozen_pick(pick, model_times, captured, kickoff):
    """Only frozen probabilities and quotes whose provenance precedes the cut."""
    if not pick or not captured < kickoff or not pick.get("model_version_id"):
        return False
    model_version = model_times.get(pick["model_version_id"])
    if model_version is None:
        return False
    try:
        prediction_at = rank._stamp(pick["prediction_at"])
        recorded_at = rank._stamp(pick["recorded_at"])
        origin_at = rank._stamp(pick["origin_at"])
        fetched_at = rank._stamp(pick["fetched_at"])
        corrected = model_times.get(pick.get("corrected_model_version_id") or pick["model_version_id"])
        return (model_version <= captured and corrected is not None and corrected <= captured
                and prediction_at <= captured and origin_at <= fetched_at <= recorded_at <= captured)
    except (KeyError, ValueError, TypeError):
        return False


def strict_outcome(pick, fixture, evidence, cutoff):
    """Require one unambiguous sporting result observed before cutoff."""
    market = pick["market"]
    identifier = fixture["match_id"]
    kickoff = rank._stamp(fixture["kickoff"])
    known = [(won, evidence.get((identifier, market, won))) for won in (True, False)]
    known = [(won, at) for won, at in known if at and kickoff < at < cutoff]
    if len(known) != 1:
        return "pending", None
    won, at = known[0]
    return ("won" if won else "lost"), at


class Archive:
    def __init__(self, db):
        self.db = db
        self.inputs = lab.HistoricalInputs(db)
        self.evaluations = {}
        self.sets = {}
        self.scopes = {name: set(competition_scope_codes(name)) for name in SCOPES}

    @cached_property
    def model_times(self):
        return dict(self.db.query(ModelVersion.id, ModelVersion.created_at))

    @cached_property
    def configs(self):
        allowed = defaultdict(list)
        for ledger in self.db.query(CapitalLabLedger).filter_by(mode="prospective", bankroll_mode="cumulative"):
            allowed[ledger.method_config_id].append([ledger.strategy, ledger.band, ledger.market_scope])
        return [dict(id=row.id, name=row.name, family=row.method, version=row.version, params=row.params,
                     created_at=row.created_at, retired_at=row.retired_at, allowed=allowed[row.id])
                for row in self.db.query(CapitalMethodConfig) if row.method in METHOD_SIZERS]


    def universe(self, cutoff):
        for strategy, band, scope, market, config in product(
            shadow.WEIGHTS, shadow.BANDS, SCOPES, MARKETS, methods_at(self.configs, cutoff),
        ):
            candidate = make_candidate(strategy, band, scope, market, config)
            if matches_method(candidate):
                yield candidate

    def rows(self, band):
        return self.inputs.history(band=band, competition=None, scope="all", date_from=None,
                                   date_to=None, cohort="all", period=None, round_number=None)

    def picks(self, candidate, start, end, cutoff):
        key = (candidate["strategy"], candidate["band"], candidate["scope"], candidate["market"], start, end, cutoff)
        if key in self.sets:
            return self.sets[key]
        selected, excluded = [], 0
        timing = lab.SettlementTimes()
        rows = [r for r in self.rows(candidate["band"]) if start <= rank._stamp(r["kickoff"]) < end
                and start <= rank._stamp(r["capture"]) < cutoff and r["league"] in self.scopes[candidate["scope"]]]
        evidence = self.inputs.settlement_evidence({r["match_id"] for r in rows})
        for row in rows:
            pick = lab._historical_pick(row, candidate["strategy"], candidate["market"])
            if not pick or not lab._market_scope_matches(pick["market"], candidate["market"]):
                continue
            if not frozen_pick(pick, self.model_times, rank._stamp(row["capture"]), rank._stamp(row["kickoff"])):
                excluded += 1
                continue
            outcome, at = strict_outcome(pick, row, evidence, cutoff)
            identifier = row["match_id"]
            # Early hypothetical payments cannot certify cash available at the time.
            strict = {k: v for k, v in pick.items() if k not in (*lab_settlement.DETAIL_FIELDS, "verified_credit_recorded_at")}
            strict.update(outcome=outcome, traditional_outcome=outcome)
            timing[identifier] = at or cutoff
            timing.sports_at[identifier] = at or cutoff
            if at and pick.get("verified_credit_at") and pick.get("verified_credit_recorded_at"):
                credit = rank._stamp(pick["verified_credit_at"])
                recorded = rank._stamp(pick["verified_credit_recorded_at"])
                if credit <= recorded < cutoff:
                    timing[identifier] = credit
                    strict.update(economic_outcome="won", early_payout_evidence="verified",
                                  verified_credit_at=pick["verified_credit_at"])
            if at:
                timing.observed.add(identifier)
            selected.append((row, strict))
        self.sets[key] = selected, timing, excluded
        return self.sets[key]

    def run(self, candidate, start, end, cutoff, bank=BANK):
        selected, timing, excluded = self.picks(candidate, start, end, cutoff)
        method = candidate["method"]
        # The same frozen decisions can occur in several scopes and bands.
        fingerprint = tuple((row["match_id"], pick.get("quote_id"), pick["market"], pick["probability"],
                             pick["price"], pick["outcome"], pick.get("economic_outcome"), timing[row["match_id"]],
                             pick.get("prediction_id"), pick.get("corrected_model_version_id"))
                            for row, pick in selected)
        key = (method["id"], start, end, cutoff, bank, fingerprint)
        if key not in self.evaluations:
            members = {row["match_id"] for row, _ in selected}
            replay = lab._replay(self.inputs, selected, len(members), method["family"], method["params"],
                                 bank, "cumulative", timing, cutoff=cutoff)
            metrics, history, _, curve = rank._period_view(replay, timing, members, start, cutoff, False)
            daily = defaultdict(int)
            for ticket in history:
                daily[madrid_day(rank._stamp(ticket["kickoff"])).isoformat()] += ticket["profit_cents"]
            prediction = [(row, pick) for row, pick in selected if pick["outcome"] in rank.SETTLED]
            wins = sum(pick["outcome"] == "won" for _, pick in prediction)
            self.evaluations[key] = {
                "metrics": {**metrics, "funded_cents": sum(t["stake_cents"] for t in replay.tickets if t["decision"] == "selected")},
                "daily": dict(daily), "footprint": [(ticket["match_id"], ticket["market"]) for ticket in history],
                "models": sorted({pick["model_version_id"] for _, pick in selected} |
                                 {pick["corrected_model_version_id"] for _, pick in selected if pick.get("corrected_model_version_id")}),
                "accuracy": wins / len(prediction) if prediction else None, "sports_wins": wins,
                "sports_losses": len(prediction) - wins,
                "calibration_gap": mean(pick["probability"] - (pick["outcome"] == "won") for _, pick in prediction) if prediction else None,
                "growth": log(metrics["final_capital_cents"] / bank) if bank and metrics["final_capital_cents"] > 0 else None,
                "curve": [point for point in curve if point["kind"] == "settlement"],
                "history": [{k: ticket[k] for k in ("match_id", "market", "league", "kickoff", "settled_at",
                                                    "stake_cents", "profit_cents", "price", "status")} for ticket in history],
                "predictions": prediction,
                "payouts_verified": sum(t.get("early_payout_evidence") == "verified" for t in history),
            }
        return {**self.evaluations[key], "excluded": excluded}

    def clear_replays(self):
        self.evaluations.clear()
        self.sets.clear()


def scores(runs):
    active = [r for r in runs if r["metrics"]["volume_cents"]]
    if not active:
        return None
    profit = [r["metrics"]["net_profit_cents"] / BANK for r in active]
    daily = {day: total for run in active for day, total in run["daily"].items()}
    footprint = {tuple(p) for run in active for p in run["footprint"]}
    n = len({identifier for identifier, _ in footprint})
    drawdown = mean(r["metrics"]["max_drawdown_pct"] for r in active)
    roi = sum(r["metrics"]["net_profit_cents"] for r in active) / sum(r["metrics"]["volume_cents"] for r in active)
    consistency = 2 * mean(p > 0 for p in profit) - 1
    risk_return = tanh(mean(profit) / max(.05, drawdown))
    recent = tanh((mean(profit[-2:]) - mean(profit)) / .10)
    robustness = tanh(min(sum(profit) - max(0, max(profit)),
                          sum(profit) - max(0, max(daily.values())) / BANK) / .20)
    efficiency = tanh(roi / .20)
    dimensions = dict(consistency=consistency, risk_return=risk_return, recent=recent,
                      robustness=robustness, efficiency=efficiency)
    reliability = n / (n + 30) * len(active) / (len(active) + 4)
    score = 50 + 50 * reliability * sum(WEIGHTS[k] * v for k, v in dimensions.items()) / sum(WEIGHTS.values())
    return dict(score=score, dimensions=dimensions, reliability=reliability, periods=len(active), matches=n,
                days=len(daily), footprint=footprint, daily=daily, excluded=sum(r["excluded"] for r in runs),
                recent_profit=profit[-1] if runs[-1]["metrics"]["volume_cents"] else None,
                eligible=n >= MIN_MATCHES and len(active) >= MIN_PERIODS and len(daily) >= MIN_DAYS,
                profit_without_best_period_cents=round((sum(profit) - max(0, max(profit))) * BANK),
                profit_without_best_day_cents=round(sum(profit) * BANK) - max(0, max(daily.values())),
                peak_exposure_pct=max(r["metrics"]["peak_exposure_pct"] or 0 for r in active))


def overlap(left, right):
    a, b = left["footprint"], right["footprint"]
    jaccard = len(a & b) / len(a | b)
    if jaccard < .50 or jaccard >= .80:
        return jaccard, None
    days = sorted(left["daily"].keys() | right["daily"].keys())
    aligned = ([sample["daily"].get(day, 0) for day in days] for sample in (left, right))
    try:
        returns = correlation(*aligned) if len(days) >= 5 else None
    except ValueError:
        returns = None
    return jaccard, returns


def correlated(left, right):
    jaccard, returns = overlap(left, right)
    return jaccard >= .80 or (jaccard >= .50 and returns is not None and returns >= .90)


def sensitivity(candidates):
    if not candidates:
        return None
    def weighted(item, weights):
        return sum(weights[k] * value for k, value in item["dimensions"].items()) / sum(weights.values()) * item["reliability"]
    baseline = {r["id"] for r in candidates[:3]}
    return min(len(baseline & {r["id"] for r in sorted(candidates, key=lambda row: weighted(row, {**WEIGHTS, key: WEIGHTS[key] * factor}), reverse=True)[:3]})
               for key in WEIGHTS for factor in (.8, 1.2))


def paired_summary(rows):
    if not rows:
        return None
    values = [value for _, value in rows]
    return dict(periods=len(rows), positive=sum(v > 0 for v in values), delta_cents=sum(values),
                without_best_cents=sum(values) - max(0, max(values)), interval_cents=block_interval(rows))


def fixed_reference(archive, cutoff):
    configs = [c for c in archive.configs if c["name"] == "fijo_10" and c["family"] == "fixed"
               and c["created_at"] < cutoff]
    if not configs:
        return None
    return make_candidate("original", "principal", "all", "no_corners", min(configs, key=lambda c: c["created_at"]))


def summarize_candidate(row):
    return {k: v for k, v in row.items() if k not in ("footprint", "daily", "runs")}


def historical_equilibrium(rows):
    if not rows:
        return None
    eq.score_rows(rows)
    ranked = [row for row in rows if row["historical"].get("score") is not None]
    return max(ranked, key=lambda row: row["historical"]["score"])["candidate"] if ranked else None


def equilibrium_input(candidate, runs, cutoff, *, minimum=10):
    history = [t for run in runs for t in run["history"]]
    if len(history) < minimum:
        return None
    history.sort(key=lambda t: t["settled_at"])
    net = sum(t["profit_cents"] for t in history)
    volume = sum(t["stake_cents"] for t in history)
    initial = BANK
    peak = initial
    equity = initial
    drawdown = 0
    curve = []
    for ticket in history:
        equity += ticket["profit_cents"]
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        curve.append(dict(at=ticket["settled_at"], equity_cents=equity, committed_cents=0))
    metrics = dict(initial_capital_cents=initial, final_capital_cents=equity, net_profit_cents=net, roi=net / volume,
                   volume_cents=volume, max_drawdown_cents=max(r["metrics"]["max_drawdown_cents"] for r in runs),
                   max_drawdown_pct=drawdown)
    fixed = sum(round(1000 * (t["price"] - 1)) if t["status"] == "won" else -1000 for t in history)
    historical = eq.capital_metrics(history, curve, metrics, history[0]["settled_at"], stamp(cutoff), None, fixed)
    if historical:
        # Independent replays can compare returns and risk; exposure comes from the actual batch paths.
        historical["peak_exposure_pct"] = max(r["metrics"]["peak_exposure_pct"] or 0 for r in runs)
    return dict(id=candidate["id"], candidate=candidate, eligible=True, method=candidate["method"]["name"],
                historical=historical, metrics=metrics, prediction_quality=eq.prediction_metrics(
                    [item for run in runs for item in run["predictions"]]))


def training(archive, kind, day, cutoff, first, *, partial=False):
    start, end = period(kind, day)
    if cutoff > start:
        raise ValueError("El corte de información es posterior al comienzo")
    windows = [period(kind, past) for past in period_starts(kind, first, day - timedelta(days=1))]
    windows = [(a, b) for a, b in windows if b <= start]
    universe = list(archive.universe(cutoff))
    scored = []
    for candidate in universe:
        created = rank._stamp(candidate["method"]["created_at"])
        runs = [archive.run(candidate, max(a, created + timedelta(microseconds=1)), b, cutoff)
                for a, b in windows if created < (min(b, cutoff) if partial else a)]
        evidence = scores(runs)
        if evidence:
            scored.append({**evidence, "id": candidate["id"], "candidate": candidate, "runs": runs})

    return start, end, windows, universe, scored

def select(archive, kind, day, cutoff, first):
    start, end, windows, universe, scored = training(archive, kind, day, cutoff, first)
    reference = fixed_reference(archive, cutoff)
    scored.sort(key=lambda r: (r["score"], r["matches"], r["id"]), reverse=True)
    groups = []
    for row in scored:
        group = next((representative for representative in groups if correlated(row, representative)), None)
        if group is None:
            row["group"] = row["id"]
            row["group_size"] = 1
            groups.append(row)
        else:
            row["group"] = group["id"]
            group["group_size"] += 1
    qualified = [r for r in groups if r["eligible"] and r["score"] > 50 and
                 r["profit_without_best_period_cents"] > 0]
    best = qualified[0] if qualified else None
    alternatives = [summarize_candidate(r) for r in groups if r is not best][:2]
    recent = max((r for r in scored if r["recent_profit"] is not None),
                 key=lambda r: (r["recent_profit"], r["id"]), default=None)
    return dict(kind=kind, day=day.isoformat(), start=stamp(start), end=stamp(end), cutoff=stamp(cutoff),
                choice=best["candidate"] if best else reference, evidence=summarize_candidate(best) if best else None,
                status="selected" if best else "fixed_reference" if reference else "insufficient",
                reason="Destaca tras retirar su mejor periodo y supera el mínimo de evidencia." if best else
                       "Ninguna familia de selecciones acreditó una ventaja robusta con los datos anteriores al corte.",
                alternatives=alternatives, universe_size=len(universe), scored=len(scored), groups=len(groups),
                training_periods=len(windows), sensitivity_top3=sensitivity(groups),
                references=dict(fixed=reference, equilibrium=historical_equilibrium([
                    item for r in groups if (item := equilibrium_input(r["candidate"], r["runs"], cutoff))
                ]),
                                previous=recent["candidate"] if recent else None),
                candidate_methods=sorted({c["method"]["id"] for c in universe}),
                ranking_evidence=[dict(id=r["id"], score=r["score"], matches=r["matches"], periods=r["periods"],
                                       dimensions=r["dimensions"], group=r["group"])
                                  for r in scored])


def fixed_stake_reference(archive, candidate, fixed):
    if not candidate or not fixed:
        return None
    config = next((c for c in archive.configs if c["id"] == fixed["method"]["id"]), None)
    if config is None:
        return None
    return make_candidate(candidate["strategy"], candidate["band"], candidate["scope"], candidate["market"], config)


def public_metrics(run):
    return {key: value for key, value in run.items()
            if key not in ("history", "predictions", "footprint", "daily", "curve")}


def evaluate(archive, record, now, banks):
    start, end = (rank._stamp(record[key]) for key in ("start", "end"))
    cutoff = rank._stamp(record["cutoff"])
    choices = {"selector": record.get("choice"), **record["references"]}
    choices["same_picks_fixed"] = fixed_stake_reference(archive, choices["selector"], choices["fixed"])
    comparison = {}
    for key, candidate in choices.items():
        if not candidate or now <= start:
            continue
        independent = archive.run(candidate, start, end, now)
        opening = banks.get(key, BANK)
        cumulative = archive.run(candidate, start, end, now, bank=opening) if opening is not None and opening > 0 else None
        comparison[key] = dict(candidate=candidate, **public_metrics(independent),
                               cumulative=public_metrics(cumulative) if cumulative else None)

    all_results = []
    ideal_candidate = None
    if now >= end and record["status"] != "missed":
        for candidate in archive.universe(cutoff):
            result = archive.run(candidate, start, end, now)
            if result["metrics"]["volume_cents"]:
                if ideal_candidate is None or (
                    result["metrics"]["net_profit_cents"] > max_profit or
                    (result["metrics"]["net_profit_cents"] == max_profit and candidate["id"] < ideal_candidate["id"])
                ):
                    ideal_candidate = candidate
                    max_profit = result["metrics"]["net_profit_cents"]
                all_results.append(dict(id=candidate["id"], profit_cents=result["metrics"]["net_profit_cents"],
                                        volume_cents=result["metrics"]["volume_cents"],
                                        financed=len(result["history"]), exposure=result["metrics"]["peak_exposure_pct"]))
        all_results.sort(key=lambda r: (-r["profit_cents"], r["id"]))
    return dict(as_of=stamp(now), comparison=comparison, universe_results=all_results,
                ideal={**all_results[0], "candidate": ideal_candidate} if all_results else None)
