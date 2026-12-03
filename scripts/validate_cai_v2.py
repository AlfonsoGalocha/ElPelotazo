"""Reproduce the audited CAI comparison in a read-only PostgreSQL session."""

import argparse
from collections import defaultdict
from datetime import datetime
import json
import math
import random
import statistics

from sqlalchemy import text

from backend.app.db.database import SessionLocal
from backend.app.services import adaptive_capital as cai, capital_lab as lab


STRATEGY = "mixta_80_20"
BAND = "1.20-1.90"
CAPITAL = 30000
RATES = (.55, .60, .65, .70, .75, .80, .84)


def instant(value):
    return datetime.fromisoformat(value.rstrip("Z"))


def trace_rows(result):
    events = []
    for ticket in result.tickets:
        if ticket["stake_cents"]:
            events.append((instant(ticket["decision_at"]), 0, ticket["match_id"], ticket["stake_cents"], 0))
            if ticket.get("settled_at"):
                events.append((instant(ticket["settled_at"]), 1, ticket["match_id"],
                               -ticket["stake_cents"], ticket["profit_cents"]))
    committed = net = peak = 0
    trace = []
    for at, kind, match, change, profit in sorted(events):
        committed += change
        net += profit
        peak = max(peak, committed)
        trace.append(dict(at=at.isoformat() + "Z", kind="settlement" if kind else "commit",
                          match_id=match, available_cents=CAPITAL + net - committed,
                          committed_cents=committed, net_cents=net, equity_cents=CAPITAL + net))
    return trace, peak


def stress(inputs, selected, paths, seed):
    """Continue the 35-opportunity prefix and replace every suffix outcome."""
    rows = sorted(selected, key=lambda pick: (pick[0]["capture"], pick[0]["match_id"]))
    cut = rows[35][0]["capture"]
    before = [(row, pick) for row, pick in rows if row["capture"] < cut]
    later = [(row, pick) for row, pick in rows if row["capture"] >= cut]
    timing = lab._observed_history_times(inputs.db, before)
    # A synthetic future does not inherit the actual future's ingestion times.
    timing.update({row["match_id"]: cai.historical_end(instant(row["kickoff"])) for row, _ in later})
    rng = random.Random(seed)
    dates = sorted({instant(row["kickoff"]).date() for row, _ in later})
    groups = sorted({(row["league"], instant(row["kickoff"]).date()) for row, _ in later})
    scenarios = defaultdict(list)
    for _ in range(paths):
        days = {}
        previous = 0.
        for date in dates:
            previous = .65 * previous + math.sqrt(1 - .65**2) * rng.gauss(0, .05)
            days[date] = previous
        shared = {key: rng.gauss(0, .05) for key in groups}
        shocks = []
        for row, pick in later:
            day = instant(row["kickoff"]).date()
            quality = cai.opportunity(row["match_id"], row["league"], instant(row["kickoff"]), pick)
            shock = days[day] + shared[row["league"], day] + rng.gauss(0, quality.uncertainty / 3)
            shocks.append((rng.random(), shock))
        for rate in RATES:
            simulated = [(row, {**pick, "outcome": "won" if u < min(.99, max(.01, rate + shock)) else "lost"})
                         for (row, pick), (u, shock) in zip(later, shocks)]
            for seed_config in cai.V2_SEEDS:
                result = lab._replay(inputs, before + simulated, len(rows), "cai", seed_config["params"],
                                     CAPITAL, "cumulative", timing)
                scenarios[seed_config["name"], rate].append(result.equity_cents)
    return {"paths": paths, "seed": seed, "cut": cut, "prefix_count": len(before), "suffix_count": len(later),
            "rows": [dict(method=method, rate=rate, median_cents=statistics.median(values),
                          probability_of_loss=sum(value < CAPITAL for value in values) / len(values),
                          cvar_cents=statistics.mean(sorted(values)[:max(1, len(values) // 20)]))
                     for (method, rate), values in sorted(scenarios.items())]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-ids", required=True, help="IDs de la auditoría separados por comas")
    parser.add_argument("--paths", type=int, default=160)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    ids = {int(value) for value in args.match_ids.split(",")}
    if len(ids) != 50 or args.paths < 1:
        parser.error("Se requieren 50 IDs distintos y un número positivo de trayectorias.")
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        inputs = lab.HistoricalInputs(db)
        rows = inputs.history(band=BAND, competition=None, scope="all", date_from=None, date_to=None,
                              cohort="all", period=None, round_number=None)
        selected = [(row, row["decisions"][STRATEGY]) for row in rows
                    if row["match_id"] in ids and row["decisions"].get(STRATEGY)
                    and lab._market_scope_matches(row["decisions"][STRATEGY]["market"], "no_corners")]
        assert len(selected) == 50
        baseline = lab._replay(inputs, selected, 50, "fixed", {"stake_cents": 1000}, CAPITAL, "cumulative")
        assert (baseline.summary()["wins"], baseline.summary()["losses"], baseline.equity_cents) == (42, 8, 40600)
        inputs.load_predictions({pick["prediction_id"] for _, pick in selected if pick.get("prediction_id")})
        selected = [(row, lab._adaptive_prediction(row, pick, inputs.predictions)) for row, pick in selected]
        timing = lab._observed_history_times(db, selected)
        configurations = [seed for seed in lab.REFERENCE_METHOD_SEEDS if seed["method"] in ("percent", "fixed")]
        configurations += [cai.SEEDS[1], *cai.V2_SEEDS]
        comparisons = []
        archived_outcomes = {row["match_id"]: pick["outcome"] for row, pick in selected}
        for config in configurations:
            result = lab._replay(inputs, selected, 50, config["method"], config["params"], CAPITAL,
                                 "cumulative", timing)
            trace, peak = trace_rows(result)
            tickets = sorted(result.tickets, key=lambda ticket: (ticket["decision_at"], ticket["match_id"]))
            assert all(row["available_cents"] >= 0 for row in trace)
            comparisons.append(dict(method=config["name"], summary=result.summary(), max_committed_cents=peak,
                                    trace=trace, adaptive=cai.diagnostics(tickets, CAPITAL) if config["method"] == "cai" else None,
                                    last_ten=[{**ticket, "archived_outcome": archived_outcomes[ticket["match_id"]]}
                                              for ticket in tickets[-10:]]))
        sensitivity = []
        for retention in (0, 2500, 5000, 7500):
            params = {**cai.V2_SEEDS[-1]["params"], "retention_bps": retention}
            result = lab._replay(inputs, selected, 50, "cai", params, CAPITAL, "cumulative", timing)
            sensitivity.append(dict(retention_bps=retention, summary=result.summary(),
                                    peak=trace_rows(result)[1]))
        print(json.dumps(dict(baseline=baseline.summary(), comparisons=comparisons, sensitivity=sensitivity,
                              stress=stress(inputs, selected, args.paths, args.seed)), ensure_ascii=False))


if __name__ == "__main__":
    main()
