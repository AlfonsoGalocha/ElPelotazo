"""Frozen confirmatory looks and prospective virtual capital comparisons."""
from collections import defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
from statistics import mean

from scipy.stats import binomtest
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Table, select

from backend.app.db.database import Base
from backend.app.services import bot_research_statistics as stats, capital_lab as lab, coliseum, lab_settlement

ID = "evidence-2026-v2"
LOOK_SIZES = (150, 300, 500, 1000)
JANUARY = datetime(2026, 12, 31, 23)
PROTOCOLS = Table("bot_research_protocols", Base.metadata, Column("id", String(64), primary_key=True),
                  Column("starts_at", DateTime, nullable=False), Column("spec", JSON, nullable=False))
LOOKS = Table("bot_research_looks", Base.metadata,
              Column("protocol_id", ForeignKey("bot_research_protocols.id"), primary_key=True),
              Column("family", String(24), primary_key=True),
              Column("checkpoint", Integer, primary_key=True),
              Column("evaluated_at", DateTime, nullable=False), Column("payload", JSON, nullable=False))


def register(db, cutoff, competitions):
    row = db.execute(select(PROTOCOLS).where(PROTOCOLS.c.id == ID)).mappings().first()
    if row:
        return row
    from backend.app.services.capital_ranking import _catalog

    catalog = _catalog(db)
    names = ("fijo_10", "pct_media_2", "cai_equilibrada", "cai_v2_proteccion")
    methods = {name: dict(id=catalog[name].id, method=catalog[name].method, version=catalog[name].version,
                          params=catalog[name].params) for name in names if name in catalog}
    if set(methods) != set(names):
        raise ValueError("Faltan configuraciones del control de capital")
    spec = dict(checkpoints=list(stats.CHECKPOINTS), confirmatory=list(LOOK_SIZES),
                alpha=.05, look_alpha=.05 / (2 * len(LOOK_SIZES)), minimum_effective_days=8, paired_capital_coverage=.8,
                minimum_brier_advantage=.005, maximum_predictive_harm=.005, minimum_capital_gain=.01,
                scope="primary", competitions=sorted(competitions), settlement="auto", band="principal", cohort="no_corners",
                strategy="original", prediction_anchor="mercado", initial_capital_cents=30000,
                strategies=[s for s in lab.strategy_shadow.WEIGHTS if s != "mercado"], fixed="fijo_10", methods=methods,
                engine=f"capital-batch-v1/replay-{lab.MATH_VERSION}",
                model_rule="Versiones registradas en cada nueva captura. Control emparejado bajo la misma política.",
                january_at=JANUARY.isoformat()+"Z")
    db.execute(PROTOCOLS.insert().values(id=ID, starts_at=cutoff, spec=spec))
    return dict(id=ID, starts_at=cutoff, spec=spec)


def paired_test(values, minimum_days, *, advantage):
    groups = defaultdict(list)
    for day, value in values:
        groups[day].append(value)
    daily = [mean(values) for _, values in sorted(groups.items())]
    n = len(values)
    effective = n*n/sum(len(v)**2 for v in groups.values()) if n else 0.
    midpoint = len(daily)//2
    halves = [mean(v) if v else None for v in (daily[:midpoint], daily[midpoint:])]
    nonzero = [v for v in daily if v]
    if effective >= minimum_days and nonzero:
        p = binomtest(sum(v > 0 for v in nonzero), len(nonzero), alternative="greater").pvalue
    else:
        p = None
    uncertainty = stats.block_interval(values)
    effect = mean(v for _, v in values) if values else None
    return dict(n=n, days=len(daily), effective_days=effective, effect=effect, interval=uncertainty, halves=halves,
                p=p, stable=bool(halves[0] is not None and halves[1] is not None and min(halves) > 0),
                material=effect is not None and effect >= advantage)


def recorded_prefix(rows, starts_at, cutoff):
    """The first recorded observations remain the prefix when the job runs late."""
    eligible = [r for r in rows if r["capture"] >= starts_at.isoformat()
                and r.get("recorded_settlement") is not None and r["recorded_settlement"] <= cutoff]
    return sorted(eligible, key=lambda r: (r["recorded_settlement"], r["match_id"], r["market"]))


def capital_inputs(db, scope, settlement):
    return lab.HistoricalInputs(db, settlement_mode=settlement)


def capital_trajectory(inputs, spec, start, cutoff, verified_rows):
    """Replay every known decision, including stakes still open at the evaluation cut."""
    rows = inputs.history(band=spec["band"], competition=None, scope=spec["scope"], market=None,
                          date_from=start.date(), date_to=None, cohort="all", period=None, round_number=None)
    evidence = {r["match_id"]: r for r in verified_rows}
    selected = []
    observed = {}
    for row in reversed(rows):
        if row["league"] not in spec["competitions"] or not start.isoformat() <= row["capture"].rstrip("Z") < cutoff.isoformat():
            continue
        pick = lab._historical_pick(row, spec["strategy"], spec["cohort"])
        if not pick or not lab._market_scope_matches(pick["market"], spec["cohort"]):
            continue
        match_id = row["match_id"]
        witnessed = evidence.get(match_id)
        settled = (witnessed and witnessed["market"] == pick["market"]
                   and witnessed["price"] == pick["price"] and witnessed["recorded_settlement"] < cutoff)
        if settled:
            credit = pick.get("verified_credit_at")
            sports = "won" if witnessed["won"] else "lost"
            pick = {**pick, "outcome": sports, "traditional_outcome": sports}
            if not credit or credit.rstrip("Z") < start.isoformat():
                # Hypothetical promotions may be modelled in discovery only.
                pick["economic_outcome"] = "won" if pick.get("early_payout_evidence") == "verified" else pick["outcome"]
                pick.pop("verified_credit_at", None)
            observed[match_id, pick["market"], witnessed["won"]] = witnessed["recorded_settlement"]
        else:
            pick = {**pick, "outcome": "pending", "economic_outcome": "pending"}
            pick.pop("verified_credit_at", None)
        selected.append((row, pick))
    timing = lab._observed_history_times(inputs.db, selected, evidence=observed)
    summaries, profits = {}, {}
    for name, config in spec["methods"].items():
        result = lab._replay(inputs, selected, len(selected), config["method"], config["params"],
                             spec["initial_capital_cents"], "cumulative", timing, cutoff=cutoff)
        summaries[name] = {**result.summary(), "peak_exposure_cents": max(
            (point["committed_cents"] for point in result.capital_timeline), default=0)}
        profits[name] = {t["match_id"]: t["profit_cents"] for t in result.tickets if t.get("profit_cents") is not None}
    return summaries, profits


def look_results(spec, family, prefix, profits=None):
    minimum = spec["minimum_effective_days"]
    if family == "prediction":
        tested = {name: paired_test([
            (row["day"], (row["probabilities"]["mercado"]-row["won"])**2
             - (row["probabilities"][name]-row["won"])**2) for row in prefix
        ], minimum, advantage=spec["minimum_brier_advantage"]) for name in spec["strategies"]}
        quality = True
    else:
        fixed = profits[spec["fixed"]]
        tested = {name: paired_test([
            (coliseum.day(row["recorded_settlement"]), (values.get(row["match_id"], 0) - fixed.get(row["match_id"], 0))
             / spec["initial_capital_cents"]) for row in prefix
        ], minimum, advantage=spec["minimum_capital_gain"] / len(prefix)) for name, values in profits.items()
                  if name != spec["fixed"]}
        paired = stats.predictive([r for r in prefix if r["paired"]], spec["strategy"])
        quality = bool(paired["matches"] >= spec["paired_capital_coverage"] * len(prefix) and paired.get("brier_interval") and paired["brier_interval"][1] <= spec["maximum_predictive_harm"])
    adjusted = stats.holm({name: row["p"] if row["p"] is not None else 1. for name,row in tested.items()})
    return {name: {**row, "adjusted_p": adjusted[name], "quality_gate": quality,
                   "state": "validado" if (quality and row["stable"] and row["material"] and row["interval"]
                                            and row["interval"][0] > 0 and adjusted[name] <= spec["look_alpha"])
                   else "inconcluso"} for name,row in tested.items()}


def evaluate(db, protocol, selections, cutoff):
    spec, start = protocol["spec"], protocol["starts_at"]
    archives = {(r["family"], r["checkpoint"]): r["payload"] for r in db.execute(
        select(LOOKS).where(LOOKS.c.protocol_id == ID)).mappings()}
    def sample(strategy):
        key = strategy, spec["band"], spec["cohort"], spec["scope"], spec["settlement"]
        return recorded_prefix([r for r in selections.get(key, []) if r["competition"] in spec["competitions"]], start, cutoff)

    prediction = [r for r in sample(spec["prediction_anchor"]) if r["paired"]]
    capital = sample(spec["strategy"])
    inputs = capital_inputs(db, spec["scope"], spec["settlement"])
    summaries, _ = capital_trajectory(inputs, spec, start, cutoff, capital)
    for family, rows in (("prediction", prediction), ("capital", capital)):
        for size in spec["confirmatory"]:
            if len(rows) < size or (family, size) in archives:
                continue
            prefix = rows[:size]
            end = prefix[-1]["recorded_settlement"]
            if family == "capital":
                _, profits = capital_trajectory(inputs, spec, start, end + timedelta(microseconds=1), capital)
            else:
                profits = None
            ids = [(r["match_id"], r["market"]) for r in prefix]
            payload = dict(family=family, checkpoint=size, cutoff=end.isoformat()+"Z",
                           evidence=sha256(json.dumps(ids).encode()).hexdigest(),
                           models=sorted({str(r["model"]) for r in prefix}),
                           tests=look_results(spec, family, prefix, profits))
            db.execute(LOOKS.insert().values(protocol_id=ID, family=family, checkpoint=size,
                                            evaluated_at=cutoff, payload=payload))
            archives[family, size] = payload
    return dict(id=ID, starts_at=start.isoformat()+"Z", spec=spec, looks=list(archives.values()),
                progress={name: dict(n=len(rows), checkpoint=max((x for x in stats.CHECKPOINTS if x <= len(rows)), default=None),
                                     models=sorted({str(r["model"]) for r in rows}))
                          for name, rows in (("prediction", prediction), ("capital", capital))},
                capital=summaries)
