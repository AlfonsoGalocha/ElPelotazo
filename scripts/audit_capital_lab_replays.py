"""Read-only recalculation of Capital Lab's catalog and stored bankroll scopes."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path
import sys
import types
from resource import RUSAGE_SELF, getrusage
from time import perf_counter, process_time
from statistics import median
from sqlalchemy import event

from sqlalchemy import text

from backend.app.db.database import SessionLocal
from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalMethodConfig
from backend.app.db.models.matches import Match
from backend.app.services import capital_lab as lab, capital_math
from backend.app.services.capital_ranking import _catalog
from backend.app.services.strategy_shadow import BANDS, WEIGHTS


def baseline(path):
    if path is None:
        return None
    module = types.ModuleType("backend.app.services.capital_lab_before")
    sys.modules[module.__name__] = module
    exec(compile(Path(path).read_text(), str(path), "exec"), module.__dict__)
    return module


def _max_concurrent_count(tickets):
    """Spec 7: 'exposicion simultanea maxima' en NUMERO de operaciones
    abiertas a la vez (el importe en euros ya lo da `peak`, via el pico de
    `committed_cents` del timeline) -- barrido clasico de intervalos
    abiertos (commit) / cerrados (settle), apertura antes que cierre en el
    mismo instante exacto."""
    events = []
    for row in tickets:
        if row["decision"] != "selected":
            continue
        events.append((row["decision_at"], 1))
        if row.get("settled_at"):
            events.append((row["settled_at"], -1))
    events.sort(key=lambda e: (e[0], -e[1]))
    count = peak_count = 0
    for _, delta in events:
        count += delta
        peak_count = max(peak_count, count)
    return peak_count


def _equal_intent_spread(tickets):
    """Spec 7: 'diferencias de asignacion entre selecciones equivalentes'.
    Agrupa por lote las operaciones que pidieron EXACTAMENTE el mismo
    importe (antes de restricciones conjuntas) y devuelve la mayor
    diferencia observada en lo finalmente asignado -- deberia ser siempre 0;
    un valor positivo es la firma exacta del bug de reparto secuencial que
    corrigio capital-batch-v1 (caso #2170)."""
    by_batch = defaultdict(list)
    for row in tickets:
        allocation = row.get("allocation")
        if row.get("batch_id") and allocation and allocation.get("requested_cents") is not None:
            by_batch[row["batch_id"]].append((allocation["requested_cents"],
                                               allocation.get("assigned_cents", row["stake_cents"])))
    worst = 0
    for members in by_batch.values():
        by_request = defaultdict(list)
        for requested, assigned in members:
            by_request[requested].append(assigned)
        for assigned in by_request.values():
            if len(assigned) > 1:
                worst = max(worst, max(assigned) - min(assigned))
    return worst


def metrics(replay):
    stakes = sorted(row["stake_cents"] for row in replay.tickets if row["stake_cents"])
    result = replay.summary()
    timeline = getattr(replay, "capital_timeline", [])
    peak = max((point["committed_cents"] for point in timeline), default=None)
    payout = result.get("early_payout", {})
    groups = defaultdict(list)
    for point in timeline:
        groups[point.get("round")].append(point)
    exposure = seconds = 0.
    for series in groups.values():
        for left, right in zip(series, series[1:]):
            duration = (datetime.fromisoformat(right["at"].rstrip("Z")) -
                        datetime.fromisoformat(left["at"].rstrip("Z"))).total_seconds()
            exposure += duration * left["committed_cents"]
            seconds += duration
    limits = Counter(constraint for ticket in replay.tickets
                     for constraint in (ticket.get("allocation") or {}).get("constraints", []))
    for ticket in replay.tickets:
        adaptive = ticket.get("adaptive")
        if adaptive and adaptive.get("proration_factor", 1) < 1 and adaptive.get("requested_cents", 0):
            limits["prorrateo CAI"] += 1
        if adaptive and not adaptive.get("kelly"):
            limits["sin ventaja CAI"] += 1
    distribution = {f"p{p}_stake": stakes[(len(stakes)-1)*p//100] if stakes else None
                    for p in (5, 25, 75, 95)}
    distribution.update({f"below_{threshold}": sum(stake < threshold for stake in stakes)
                         for threshold in (10, 50, 100, 200, 500)})

    return dict(payout_hypothetical=payout.get("hypothetical", 0), payout_verified=payout.get("verified", 0),
                payout_converted=payout.get("converted", 0), payout_insufficient=payout.get("insufficient", 0), final=result["final_capital_cents"], profit=result["net_profit_cents"], roi=result["roi"],
                drawdown=result["max_drawdown_cents"], peak=peak, committed=result["committed_cents"],
                min_stake=min(stakes, default=0), max_stake=max(stakes, default=0),
                mean_stake=round(sum(stakes)/len(stakes), 2) if stakes else 0,
                median_stake=median(stakes) if stakes else None, mean_exposure_cents=round(exposure/seconds, 2) if seconds else None,
                constraints=json.dumps(limits, sort_keys=True), **distribution,
                volume=result["volume_cents"], operations=result["operations"], abstentions=result["abstained"],
                reduced=sum(bool((row.get("allocation") or {}).get("constraints")) for row in replay.tickets),
                max_concurrent=_max_concurrent_count(replay.tickets),
                equal_intent_spread=_equal_intent_spread(replay.tickets))


def main():
    parser = ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--before")
    parser.add_argument("--before-same-settlement", action="store_true")
    parser.add_argument("--before-legacy-optimizer", action="store_true")
    parser.add_argument("--method", help="Limit the replay to one catalog configuration")
    parser.add_argument("--settlement-mode", choices=("auto", "early_payout", "traditional"), default="traditional")
    args = parser.parse_args()
    old = baseline(args.before)
    start, cpu = perf_counter(), process_time()
    counts = Counter()
    seen = set()
    with SessionLocal() as db, open(args.out, "w", newline="") as output:
        def count_query(*_):
            counts["sql_queries"] += 1

        event.listen(db.connection(), "before_cursor_execute", count_query)
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        inputs = lab.HistoricalInputs(db, settlement_mode=args.settlement_mode)
        configs = _catalog(db)
        ledgers = db.query(CapitalLabLedger, CapitalMethodConfig).join(
            CapitalMethodConfig, CapitalMethodConfig.id == CapitalLabLedger.method_config_id
        ).filter(CapitalLabLedger.mode == "prospective").all()
        competitions = sorted({row[0] for row in db.execute(text(
            "SELECT DISTINCT c.code FROM strategy_captures s JOIN matches m ON m.id=s.match_id "
            "JOIN competitions c ON c.id=m.competition_id WHERE c.enabled IS NOT FALSE"))})
        fixture_index = dict(db.query(Match.id, Match.season_id))
        history_args = dict(scope="all", competition=None, date_from=None, date_to=None, cohort="all", round_number=None)
        histories = {band: inputs.history(band=band, period=None, **history_args) for band in BANDS}
        ids = {row["match_id"] for history in histories.values() for row in history}
        evidence = inputs.settlement_evidence(ids)
        picks = {}
        for (strategy, band, cohort) in product(WEIGHTS, BANDS, lab.MARKET_SCOPES):
            picks[strategy, band, cohort] = [(row, pick) for row in histories[band]
                if (pick := lab._historical_pick(row, strategy, cohort))
                and lab._market_scope_matches(pick["market"], cohort)]
        prediction_ids = {pick["prediction_id"] for values in picks.values() for _, pick in values if pick.get("prediction_id")}
        inputs.load_predictions(prediction_ids)
        inputs.load_reliability([entry for series in picks.values() for entry in series])
        periods = {}
        for period in ("season", "latest_round", "weekend", "last_7_days", "last_30_days"):
            periods[period] = {band: {row["match_id"] for row in inputs.history(band=band, period=period, **history_args)}
                               for band in BANDS}
        writer = None
        cache = {}

        def emit(context, strategy, band, cohort, config, raw, capital=30000, mode="cumulative"):
            nonlocal writer
            if args.method and config.name != args.method:
                return
            counts["scenarios"] += 1
            if config.method == "optimal_fraction" and config.params.get("computed_at"):
                universe = config.params.get("universe") or {}
                computed = config.params["computed_at"].rstrip("Z")
                if (not context.startswith("ledger:") and
                    (universe.get("competition") is not None or universe.get("scope") not in (None, "all"))):
                    counts["frozen_scope_not_comparable"] += 1
                    return
                raw = [(row, pick) for row, pick in raw if row["capture"].rstrip("Z") >= computed]
            mode = "cumulative" if config.method == "cai" else mode
            config_params = config.params
            if config.name == lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME:
                pairs = [(pick["price"], lab.lab_settlement.economic_outcome(pick)) for _, pick in raw
                         if pick["outcome"] in ("won", "lost", "void")]
                config_params = {"fraction": capital_math.optimize_fraction(pairs).fraction or 0.}
            selected = raw if config.method != "cai" else [(row, lab._adaptive_prediction(row, pick, inputs.predictions))
                                                          for row, pick in raw]
            timing = lab._observed_history_times(db, selected, evidence=evidence)
            signature = (strategy, band, cohort, config.method, json.dumps(config_params, sort_keys=True),
                         capital, mode, tuple(row["match_id"] for row, _ in selected))
            cached = cache.get(signature)
            if cached is None:
                result = lab._replay(inputs, selected, len(selected), config.method, config_params, capital, mode, timing)
                if old:
                    baseline_timing = old._observed_history_times(db, selected, evidence=evidence)
                    old_params = config_params
                    if config.name == lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME:
                        old_pairs = [(p["price"], lab.lab_settlement.economic_outcome(p)
                                      if args.before_same_settlement else p["outcome"])
                                     for _, p in raw if p["outcome"] in ("won", "lost", "void")]
                        old_params = {"fraction": capital_math.optimize_fraction(
                            old_pairs, include_boundaries=not args.before_legacy_optimizer,
                        ).fraction or 0.}
                    previous = old._replay(inputs, selected, len(selected), config.method, old_params,
                                           capital, mode, baseline_timing)
                    prior = metrics(previous)
                else:
                    prior = {}
                invalid = any(point["available_cents"] < 0 or point["committed_cents"] < 0
                    or point["reserve_cents"] < 0 or point["equity_cents"] != (
                        point["available_cents"] + point["committed_cents"] + point["reserve_cents"])
                    for point in result.capital_timeline)
                if mode == "cumulative":
                    invalid |= result.equity_cents != capital + result.realized_profit_cents - result.realized_loss_cents
                current_metrics = metrics(result)
                # Spec 2/7: ninguna combinacion reproducible puede mostrar
                # diferencias entre selecciones que pidieron exactamente lo
                # mismo en el mismo lote -- si aparece, es el bug de reparto
                # secuencial, no una propiedad legitima del metodo.
                invalid |= bool(current_metrics["equal_intent_spread"])
                cached = (current_metrics, prior, invalid)
                if len(cache) < 70_000:
                    cache[signature] = cached
                counts["unique_replays"] += 1
            current, prior, invalid = cached
            counts["recalculated"] += 1
            counts["with_selections"] += bool(selected)
            counts["invalid"] += bool(invalid)
            counts["stored_ledgers"] += context.startswith("ledger:")
            seen.update((row["match_id"], pick["market"]) for row, pick in selected)
            row = dict(context=context, strategy=strategy, band=band, cohort=cohort, method=config.name,
                       mode=mode, settlement_mode=args.settlement_mode, capital=capital, selections=len(selected), observed_clock=len(timing.observed),
                       reconciled=not invalid, **current, **{f"before_{k}": value for k, value in prior.items()})
            if writer is None:
                writer = csv.DictWriter(output, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)

        for ledger, config in ledgers:
            raw = picks.get((ledger.strategy, ledger.band, ledger.market_scope), [])
            if ledger.scope_key:
                comp, season, round_label = ledger.scope_key.split(":", 2)
                raw = [(row, pick) for row, pick in raw if row["league"] == comp
                       and str(fixture_index[row["match_id"]]) == season and str(row["capital_round_key"][-1]) == round_label]
            emit(f"ledger:{ledger.id}", ledger.strategy, ledger.band, ledger.market_scope, config, raw,
                 ledger.initial_capital_cents, ledger.bankroll_mode)
        from types import SimpleNamespace
        scenarios = [*configs.values(), SimpleNamespace(name=lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME,
                                                        method="optimal_fraction", params={})]
        for (strategy, band, cohort), raw in picks.items():
            segments = {"historico":raw, **{period: [(r, p) for r, p in raw if r["match_id"] in members[band]]
                        for period, members in periods.items()}}
            groups = {}
            for row, pick in raw:
                groups.setdefault(f"competicion:{row['league']}", []).append((row, pick))
                groups.setdefault(f"jornada:{row['league']}:{fixture_index[row['match_id']]}:{row['capital_round_key'][-1]}", []).append((row, pick))
            segments.update({f"competicion:{code}":groups.get(f"competicion:{code}", []) for code in competitions})
            segments.update({key: value for key, value in groups.items() if key.startswith("jornada:")})
            for context, selected in segments.items():
                for config in scenarios:
                    emit(context, strategy, band, cohort, config, selected)
                    if context == "historico" and config.method != "cai":
                        emit(context, strategy, band, cohort, config, selected, mode="per_round")
        counts.update(configs=len(configs), bands=len(BANDS), fixtures=len(ids), competitions=len(competitions),
                      markets=len(seen), active_ledgers=len(ledgers))
        counts["duration_s"] = round(perf_counter()-start,2)
        counts["cpu_s"] = round(process_time()-cpu,2)
        counts["rss_kib"] = getrusage(RUSAGE_SELF).ru_maxrss
        print(json.dumps(counts, ensure_ascii=False))
        if counts["invalid"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
