"""Append-only research projections. Operational records are read only."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
import json
from time import perf_counter, process_time

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Table, event, func, select, text
from sqlalchemy.orm import joinedload

from backend.app.db.database import Base, session_scope
from backend.app.db.models.bot_center import Bot, BotArenaSnapshot, BotCenterDecision as D, BotConfig, BotSettlement as S, SupervisorReport
from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalLabSettlement, CapitalLabTicket, CapitalMethodConfig
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match, MatchOddsHistory
from backend.app.db.models.modeling import Prediction, PredictionResult, PredictionSnapshot
from backend.app.db.models.publication import StrategyCapture
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.services import bot_research_matrix as matrix, bot_research_protocol as protocol, bot_research_statistics as stats, capital_lab as lab, coliseum, lab_settlement, senate
from backend.app.services.bot_center_listing import latest_report_ids
from backend.app.services.bot_research_provenance import decision_provenance
from backend.app.services.prematch import capture_choice
from backend.app.services.publication_service import selection_outcome
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

VERSION = "research-v7"
SCOPES = ("primary", "experimental")
COHORTS = ("all", "no_corners", "corners_only")
RUNS = Table("bot_research_runs", Base.metadata, Column("id", Integer, primary_key=True),
             Column("revision", String(64), nullable=False, unique=True), Column("created_at", DateTime, nullable=False),
             Column("payload", JSON, nullable=False))
EXPERIMENTS = Table("bot_research_experiments", Base.metadata, Column("id", Integer, primary_key=True),
                    Column("fingerprint", String(64), nullable=False, unique=True),
                    Column("starts_at", DateTime, nullable=False), Column("ends_at", DateTime, nullable=False),
                    Column("spec", JSON, nullable=False))
EVALUATIONS = Table("bot_research_evaluations", Base.metadata,
                    Column("experiment_id", ForeignKey("bot_research_experiments.id"), primary_key=True),
                    Column("evaluated_at", DateTime, nullable=False), Column("payload", JSON, nullable=False))


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def stamp(value):
    from datetime import datetime, timezone

    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(timezone.utc).replace(tzinfo=None) if result.tzinfo else result
    except ValueError:
        return None


def family(market):
    for name in ("corners", "cards", "double_chance", "home_team", "away_team", "over", "under"):
        if market.startswith(name + "_"):
            return {"home_team": "goles_equipo", "away_team": "goles_equipo", "over": "goles", "under": "goles"}.get(name, name)
    return "1x2" if market in ("home_win", "draw", "away_win") else market


def verified(pick, match_id, capture, predictions, odds):
    prediction = predictions.get(pick.get("prediction_id"))
    quote = odds.get(pick.get("quote_id"))
    times = [stamp(pick.get(key)) for key in ("prediction_at", "recorded_at", "fetched_at")]
    return bool(prediction and quote and all(t is not None and t <= capture for t in times)
                and prediction.match_id == quote.match_id == match_id
                and prediction.market == pick["market"] and prediction.created_at == times[0]
                and prediction.model_version_id == pick.get("model_version_id")
                and quote.recorded_at == times[1] and quote.price == pick.get("price")
                and quote.bookmaker == pick.get("bookmaker"))


def archived_picks(capture):
    return [pick for pick in [*(capture.payload.get("common") or []),
                             *(capture.payload.get("decisions") or {}).values(),
                             *(capture.payload.get("cohort_decisions") or {}).values()] if pick]


def evidence(db, cutoff):
    captures = db.execute(select(StrategyCapture, Match, Competition.code, observed_corner_total())
                          .join(Match, Match.id == StrategyCapture.match_id)
                          .join(Competition, Competition.id == Match.competition_id)
                          .where(StrategyCapture.captured_at < Match.kickoff_utc,
                                 Match.kickoff_utc < cutoff, Match.status == "finished")
                          .options(joinedload(Match.statistics))
                          .order_by(Match.kickoff_utc, Match.id)).all()
    raw_by_match = {c.match_id: archived_picks(c) for c, *_ in captures}
    raw = [pick for picks in raw_by_match.values() for pick in picks]
    pred_ids = {row["prediction_id"] for row in raw if row.get("prediction_id")}
    quote_ids = {row["quote_id"] for row in raw if row.get("quote_id")}
    pred = {r.id: r for r in db.scalars(select(Prediction).where(Prediction.id.in_(pred_ids)))}
    missing = pred_ids - pred.keys()
    if missing:
        snapshots = db.scalars(select(PredictionSnapshot)
                               .where(PredictionSnapshot.original_prediction_id.in_(missing),
                                      PredictionSnapshot.match_id.in_({m.id for _, m, _, _ in captures}))
                               .order_by(PredictionSnapshot.id.desc()))
        for archived in snapshots:
            pred.setdefault(archived.original_prediction_id, archived)
    odds = {r.id: r for r in db.scalars(select(MatchOddsHistory).where(MatchOddsHistory.id.in_(quote_ids)))}
    clocks = lab._settlement_evidence(db, {m.id for _, m, _, _ in captures})
    possible = defaultdict(set)
    for c, m, code, _ in captures:
        for pick in raw_by_match[c.match_id]:
            possible[m.id].update(pick.get("reference", {}).get("quote_ids", []) if pick.get("reference") else [])
    ref_ids = set().union(*possible.values()) - odds.keys() if possible else set()
    odds.update((r.id, r) for r in db.scalars(select(MatchOddsHistory).where(MatchOddsHistory.id.in_(ref_ids))))
    leads = lab_settlement.archived_goal_leads(db, [m for _, m, _, _ in captures])
    promotions = lab_settlement.archived_promotions(db, [(c, m) for c, m, _, _ in captures])
    rows, pairs, selections, incomplete = {}, {}, defaultdict(list), {}
    for c, m, code, corners in captures:
        scope = "primary" if code in lab.strategy_shadow.PRIMARY_COMPETITIONS else "experimental"
        policy = c.payload.get("selection_policy_version")
        if not policy and c.payload.get("version"):
            policy = f'schema:{c.payload["version"]}'
        if corners is None and m.statistics:
            home, away = m.statistics.home_corners, m.statistics.away_corners
            if home is not None and away is not None and min(home, away) >= 0:
                corners = home + away
        event_outcomes = {}
        common_picks = {id(pick) for pick in c.payload.get("common", []) if pick}
        common_pairs = set()
        for pick in raw_by_match[c.match_id]:
            market = pick["market"]
            key = m.id, market
            if market not in event_outcomes:
                event_outcomes[market] = selection_outcome(market, m.home_goals, m.away_goals, corners)
            won = event_outcomes[market]
            probabilities = pick.get("probabilities") or {}
            reference = (pick.get("reference") or {}).get("quote_ids") or []
            defects = []
            if won is None:
                defects.append("resultado no reconstruible")
            if not policy:
                defects.append("política o esquema sin identificar")
            if pick.get("prediction_id") not in pred:
                defects.append("predicción original ausente del archivo")
            if pick.get("quote_id") not in odds:
                defects.append("cuota elegida ausente del archivo")
            if not verified(pick, m.id, c.captured_at, pred, odds) and not defects:
                defects.append("cuota, modelo o marcas de tiempo discordantes")
            paired = bool(reference and all(i in odds and odds[i].match_id == m.id
                                            and odds[i].recorded_at <= c.captured_at for i in reference)
                          and all(0 <= probabilities.get(strategy, -1) <= 1 for strategy in WEIGHTS))
            if defects:
                incomplete[key] = sorted(set(incomplete.get(key, ())) | set(defects))
                continue
            record = dict(match_id=m.id, market=market, family=family(market), day=coliseum.day(m.kickoff_utc),
                             kickoff=m.kickoff_utc.isoformat(), capture=c.captured_at.isoformat(),
                             recorded_settlement=clocks.get((m.id, market, won)), won=won, scope=scope,
                             two_goal_lead=lab_settlement.reached_two_goal_lead(market, leads.get(m.id)),
                             competition=code, season=m.season_id, round=m.round_name or m.matchday,
                             model=pick["model_version_id"], corrected_model=pick.get("corrected_model_version_id"),
                             policy=policy, probabilities=probabilities, uncertainty=pick.get("research_quality") or {},
                             paired=paired)
            existing_event = rows.setdefault(key, record)
            existing_event.setdefault("verified_sources", set()).add((pick.get("quote_id"), pick.get("prediction_id")))
            if paired:
                pairs.setdefault(key, record)
                if id(pick) in common_picks:
                    common_pairs.add(key)
        for strategy in WEIGHTS:
            for band in BANDS:
                for cohort in COHORTS:
                    pick = capture_choice(c.payload, strategy, band, "only_corners" if cohort == "corners_only" else cohort)
                    if not pick or not lab._market_scope_matches(pick["market"], cohort):
                        continue
                    event = rows.get((m.id, pick["market"]))
                    if not event or not verified(pick, m.id, c.captured_at, pred, odds):
                        continue
                    event = {**event, "probabilities": pick.get("probabilities") or {},
                             "model": pick["model_version_id"], "corrected_model": pick.get("corrected_model_version_id")}
                    event["paired"] = (m.id, pick["market"]) in pairs and all(
                        event["probabilities"].get(name) == pairs[m.id, pick["market"]]["probabilities"].get(name)
                        for name in WEIGHTS)
                    event["legacy_paired"] = (m.id, pick["market"]) in common_pairs
                    # La ventaja de 2 goles siempre cuenta como acierto (pedido
                    # explicito del usuario) -- ya no hay una segunda hipotesis
                    # "sin ventaja de 2 goles" que investigar para experimentales.
                    details = lab_settlement.settlement_details(
                        pick["market"], "won" if event["won"] else "lost", leads.get(m.id),
                        (m.home_goals, m.away_goals),
                        promotions.get((m.id, pick["market"], pick["bookmaker"], Decimal(str(pick["price"])))))
                    selections[strategy, band, cohort, scope, "auto"].append(
                        {**event, "price": pick["price"], "economic_won": details.get(
                            "economic_outcome", "won" if event["won"] else "lost") == "won",
                         "payout_evidence": details.get("early_payout_evidence")})
    return list(pairs.values()), list(rows.values()), selections, {k: v for k, v in incomplete.items() if k not in rows}


def configuration_key(config):
    return fingerprint([config.strategy, config.band, config.capital_method, config.capital_method_params,
                        config.initial_capital_cents, config.competition_scope, sorted(config.competition_codes or []),
                        config.market_scope, sorted(config.allowed_markets or []), config.exposure_rules,
                        config.decision_timestamp_offset_minutes, config.family, config.adaptive_policy])


def inventory(db, cutoff, historical, gaps=None, *, include_matrix=False):
    gaps = gaps or {}
    configs = {c.id: c for c in db.scalars(select(BotConfig))}
    signatures = {identifier: configuration_key(c) for identifier,c in configs.items()}
    statuses = dict(db.execute(select(Bot.status, func.count()).group_by(Bot.status)).all())
    match_keys = {(r["match_id"], r["market"]): r for r in historical}
    captured = {r.match_id: r for r in db.scalars(select(StrategyCapture).where(StrategyCapture.captured_at <= cutoff))}
    verified_config, raw_config = defaultdict(set), defaultdict(set)
    prospective, rounds, days = set(), set(), set()
    defects = defaultdict(set)
    clocks, series, recorded_provenance = {}, {}, set()
    raw = 0
    operational = db.execute(select(D.bot_config_id, D.match_id, D.market, D.strategy, D.decision_at, D.kickoff_utc,
                                    D.sequence_label, S.settled_at, S.status, D.probability, D.odds_price, D.band,
                                    D.market_scope, D.odds_bookmaker, D.capital_config_snapshot, D.stake_cents,
                                    D.capital_committed_before_cents, S.profit_cents, D.strategy_capture_match_id)
                             .outerjoin(S, (S.decision_id == D.id) & (S.settled_at <= cutoff))
                             .where(D.decision_at <= cutoff, D.decision == "selected").order_by(D.id)).all()
    batches = Counter()
    if include_matrix:
        for record in operational:
            batches[record.bot_config_id, record.decision_at] += record.stake_cents
    for rec in operational:
        key = rec.match_id, rec.market
        if include_matrix:
            config = configs[rec.bot_config_id]
            _, _, entries = series.setdefault(config.id, (config.name, config.initial_capital_cents, {}))
            entries[f"{rec.match_id}:{rec.market}"] = (
                rec.profit_cents, rec.capital_committed_before_cents + batches[config.id, rec.decision_at],
                rec.decision_at.isoformat(),
            )
        if rec.status not in ("won", "lost"):
            continue
        raw += 1
        signature = signatures[rec.bot_config_id]
        raw_config[signature].add(key)
        event = match_keys.get(key)
        source = captured.get(rec.strategy_capture_match_id)
        pick = capture_choice(source.payload, rec.strategy, rec.band,
                              "only_corners" if rec.market_scope == "corners_only" else rec.market_scope) if source else None
        snapshot = (rec.capital_config_snapshot or {}).get("research_provenance")
        if rec.sequence_label != "real_time":
            defects[key].add("decisión no prospectiva")
        elif source is None or source.match_id != rec.match_id:
            defects[key].add("captura original no enlazada al partido")
        elif not source.captured_at <= rec.decision_at < rec.kickoff_utc <= rec.settled_at:
            defects[key].add("cronología operativa incompatible")
        elif event is None:
            defects[key].update(gaps.get(key) or ["mercado ausente del universo emparejado archivado"])
        elif pick and (pick.get("quote_id"), pick.get("prediction_id")) not in event["verified_sources"]:
            defects[key].add("la cuota o predicción exacta de la decisión no es verificable")
        elif (pick is None or pick.get("market") != rec.market or pick.get("price") != rec.odds_price
                or pick.get("bookmaker") != rec.odds_bookmaker or rec.probability is None
                or abs(pick.get("probability", -1) - rec.probability) >= 1e-10
                or ((rec.status == "won") != event["won"]
                    and not (rec.status == "won" and event.get("two_goal_lead")))):
            defects[key].add("selección, precio, probabilidad o resultado discordante")
        elif snapshot and snapshot != decision_provenance(source, rec.match_id, rec.kickoff_utc, pick):
            defects[key].add("huella de captura discordante")
        else:
            verified_config[signature].add(key)
            prospective.add(key)
            if snapshot:
                recorded_provenance.add(key)
            clocks[key] = min(clocks.get(key, rec.settled_at), rec.settled_at)
            days.add(event["day"])
            if event["round"] is not None:
                rounds.add((event["competition"], event["season"], event["round"]))
    rejected = {key: sorted(reasons) for key,reasons in defects.items() if key not in prospective}
    counts = [len(verified_config.get(key, ())) for key in set(signatures.values())]
    boundaries = (0, *stats.CHECKPOINTS, float("inf"))
    ledger_counts = dict(db.execute(select(CapitalLabLedger.mode, func.count())
                                    .join(CapitalLabTicket, CapitalLabTicket.ledger_id == CapitalLabLedger.id)
                                    .join(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id)
                                    .where(CapitalLabSettlement.settled_at <= cutoff).group_by(CapitalLabLedger.mode)).all())
    result = dict(bots=sum(statuses.values()), active=statuses.get("active", 0), draft=statuses.get("draft", 0),
                  distinct_configs=len(counts), settled_operations=raw, prospective_events=len(prospective),
                  prospective_matches=len({m for m, _ in prospective}), days=len(days), rounds=len(rounds),
                  configurations_with_prospective=len(verified_config), raw_events=len(set().union(*raw_config.values())),
                  incomplete_operational_events=len(rejected), linked_provenance_events=len(recorded_provenance),
                  provenance_reasons=dict(Counter(reason for reasons in rejected.values() for reason in reasons)),
                  provenance_examples=[dict(match_id=k[0], market=k[1], reasons=v) for k,v in sorted(rejected.items())],
                  capital_persisted=ledger_counts, max_config_matches=max(counts, default=0),
                  configurations_100=sum(n >= 100 for n in counts),
                  buckets=[dict(lower=lo, upper=None if hi == float("inf") else hi-1,
                                count=sum(lo <= n < hi for n in counts)) for lo, hi in zip(boundaries,boundaries[1:])])
    return (result, clocks, matrix.packed(series)) if include_matrix else result


def register_experiments(db, cutoff, rows):
    """Frozen primary-market control plus a paired, predeclared comparison family."""
    matching = [r for r in rows if r["scope"] == "primary" and not r["policy"].startswith("schema:")]
    versions = Counter((r["model"], r["corrected_model"], r["policy"]) for r in matching)
    if not versions or db.scalar(select(func.count()).select_from(EXPERIMENTS)
                                 .where(EXPERIMENTS.c.ends_at > cutoff,
                                        EXPERIMENTS.c.spec["nomination"].as_string().is_(None))):
        return
    (model, corrected, policy), _ = versions.most_common(1)[0]
    for strategy in ("original", "corregida", "mercado"):
        spec = dict(version=VERSION, strategy=strategy, band="principal", cohort="no_corners", scope="primary",
                    competitions=sorted({r["competition"] for r in matching if r["policy"] == policy}),
                    market_scope="no_corners", capital_method="fixed", parameters={"stake_cents": 1000},
                    settlement_mode="auto", model=model, corrected_model=corrected, policy=policy,
                    capital_engine=f"capital-batch-v1/replay-{lab.MATH_VERSION}", control="mercado",
                    baseline_only=strategy == "mercado", metric="Brier emparejado, signo por fecha de Madrid",
                    discovery_end=cutoff.isoformat(), min_matches=100, min_days=10,
                    checkpoints=list(stats.CHECKPOINTS), alpha=.05, material_delta=.005,
                    hypothesis="Ventaja predictiva incremental frente al mercado sin margen",
                    author="Protocolo determinista del Supervisor", horizon_days=90)
        db.execute(EXPERIMENTS.insert().values(fingerprint=fingerprint(spec), starts_at=cutoff,
                                              ends_at=cutoff + timedelta(days=90), spec=spec))


def register_nominations(db, cutoff, candidates, universes):
    """Preregister an independent cohort only after the discovery gates pass."""
    if not candidates or db.scalar(select(func.count()).select_from(EXPERIMENTS)
                                   .where(EXPERIMENTS.c.ends_at > cutoff,
                                          EXPERIMENTS.c.spec["nomination"].as_string().is_not(None))):
        return
    for candidate in candidates:
        key = tuple(candidate["id"].split(":"))
        strategy, band, cohort, scope, mode = key
        versions = Counter((r["model"], r["corrected_model"], r["policy"]) for r in universes[key]
                           if not r["policy"].startswith("schema:"))
        if not versions:
            continue
        model, corrected, policy = versions.most_common(1)[0][0]
        spec = dict(version=VERSION, nomination=candidate["id"], strategy=strategy, band=band, cohort=cohort,
                    scope=scope, settlement_mode=mode, competitions=candidate["competitions"], markets=candidate["markets"],
                    model=model, corrected_model=corrected, policy=policy, market_scope=cohort,
                    capital_method="fixed", parameters={"stake_cents": 1000}, baseline_only=False,
                    capital_engine=f"capital-batch-v1/replay-{lab.MATH_VERSION}", control="mercado", anchor=strategy,
                    metric="Brier emparejado, signo por fecha de Madrid", discovery_end=cutoff.isoformat(),
                    min_matches=100, min_days=10, checkpoints=list(stats.CHECKPOINTS), alpha=.05,
                    material_delta=.005, horizon_days=90,
                    hypothesis="Ventaja predictiva en la selección congelada frente al mercado sin margen",
                    discovery={key: candidate.get(key) for key in ("matches", "days", "roi", "roi_interval", "period", "paired_delta")},
                    author="Regla de investigación del Supervisor")
        db.execute(EXPERIMENTS.insert().values(fingerprint=fingerprint(spec), starts_at=cutoff,
                                              ends_at=cutoff + timedelta(days=spec["horizon_days"]), spec=spec))


def experiments(db, cutoff, selections):
    reports, pending, p_values = [], [], {}
    stored = dict(db.execute(select(EVALUATIONS.c.experiment_id, EVALUATIONS.c.payload)).all())
    for item in db.execute(select(EXPERIMENTS).order_by(EXPERIMENTS.c.id)).mappings():
        s = item["spec"]
        end = min(cutoff, item["ends_at"])
        # Both probabilities are scored on the same market-control selection and frozen capture.
        key = s.get("anchor", s["control"]), s["band"], s["cohort"], s["scope"], s["settlement_mode"]
        eligible = [r for r in selections.get(key, []) if r["competition"] in s["competitions"]
                    and r.get("legacy_paired", r.get("paired", True))
                    and (not s.get("markets") or r["market"] in s["markets"])
                    and (r["model"], r["corrected_model"], r["policy"]) == (s["model"], s["corrected_model"], s["policy"])
                    and stamp(r["capture"]) >= item["starts_at"] and stamp(r["kickoff"]) < end
                    and r["recorded_settlement"] is not None and r["recorded_settlement"] <= end]
        n = len({r["match_id"] for r in eligible})
        report = dict(id=item["id"], ends_at=item["ends_at"].isoformat() + "Z",
                      starts_at=item["starts_at"].isoformat() + "Z", spec=s, matches=n,
                      checkpoint=max((v for v in s["checkpoints"] if n >= v), default=None), state="en validación")
        reports.append(report)
        if item["id"] in stored:
            report.update(stored[item["id"]])
        elif cutoff >= item["ends_at"]:
            result = stats.confirmatory(eligible, s["strategy"], s["min_matches"], s["min_days"])
            pending.append((report, result))
            if not s["baseline_only"]:
                p_values[item["id"]] = result["p"] if result["p"] is not None else 1.
    adjusted = stats.holm(p_values)
    for report, result in pending:
        p = adjusted.get(report["id"])
        effect, spec = result["effect"], report["spec"]
        state = "inconcluso"
        if spec["baseline_only"]:
            state = "control completado"
        elif p is not None and p <= spec["alpha"]:
            state = "validado" if effect <= -spec["material_delta"] else "refutado" if effect >= spec["material_delta"] else state
        outcome = {**result, "state": state, "adjusted_p": p}
        db.execute(EVALUATIONS.insert().values(experiment_id=report["id"], evaluated_at=cutoff, payload=outcome))
        report.update(outcome)
    return reports


def overlap(a, b):
    first = {(r["match_id"], r["market"]) for r in a}
    second = {(r["match_id"], r["market"]) for r in b}
    return len(first & second) / len(first | second) if first or second else 0.


def selection_report(universes, historical):
    comparisons, shortlists = [], []
    coverage = Counter((r["scope"], r["match_id"]) for r in historical)
    for key, rows in sorted(universes.items()):
        strategy, band, cohort, scope, mode = key
        result = stats.selection(rows)
        paired = stats.predictive([r for r in rows if r.get("paired", True)], strategy)
        universe_size = sum(code == scope for code, _ in coverage)
        result.update(dict(id=":".join(key), strategy=strategy, band=band, cohort=cohort, scope=scope, settlement_mode=mode,
                           competitions=sorted({r["competition"] for r in rows}),
                           markets=sorted({r["market"] for r in rows}),
                           period=[rows[0]["day"], rows[-1]["day"]], paired_delta=paired.get("brier_delta"),
                           paired_interval=paired.get("brier_interval"),
                           coverage=result["matches"] / universe_size if universe_size else None,
                           payout=dict(Counter(r["payout_evidence"] for r in rows if r["payout_evidence"]))))
        comparisons.append(result)
        if result["state"] == "candidato" and paired["matches"] >= 100 and paired.get("brier_interval") and paired["brier_interval"][1] < 0:
            shortlists.append((result, rows))
    shortlisted, equivalents = [], []
    for result, rows in sorted(shortlists, key=lambda x: (-x[0]["days"], -x[0]["matches"], x[0]["id"])):
        similar = next((other["id"] for other, chosen in shortlisted if overlap(rows, chosen) >= .9), None)
        if similar:
            equivalents.append(dict(id=result["id"], representative=similar))
        elif len(shortlisted) < 4:
            shortlisted.append((result, rows))
    identities = Counter(fingerprint(sorted({(r["match_id"], r["market"]) for r in rows})) for rows in universes.values())
    counts = dict(with_100=sum(r["matches"] >= 100 for r in comparisons),
                  positive_fixed=sum((r.get("roi") or 0) > 0 for r in comparisons),
                  favorable_market_descriptive=sum((r["paired_delta"] or 0) < 0 for r in comparisons),
                  favorable_market_interval=sum(bool(r["paired_interval"] and r["paired_interval"][1] < 0) for r in comparisons),
                  concentrated=sum((r.get("roi") or 0) > 0 and r.get("without_best_day") is not None
                                   and r["without_best_day"] <= 0 for r in comparisons),
                  inconsistent=sum(len(r.get("halves") or []) == 2 and None not in r["halves"]
                                   and r["halves"][0] * r["halves"][1] < 0 for r in comparisons),
                  redundant=sum(n-1 for n in identities.values()), insufficient=sum(r["matches"] < 100 for r in comparisons))
    return comparisons, [result for result, _ in shortlisted], equivalents, counts


def capital_reference(db, strategy="original", band="principal", cohort="no_corners", scope="primary", mode="auto"):
    # The existing replay supplies sizing, economic outcomes and the settlement clock.
    from backend.app.services.capital_ranking import _catalog

    rows = []
    inputs = lab.HistoricalInputs(db)
    for name, config in sorted(_catalog(db).items()):
        result = lab.replay_historical(db, strategy=strategy, method=config.method, params=config.params,
                                       band=band, market_scope=cohort, scope=scope, inputs=inputs)
        summary = result.summary()
        rows.append(dict(method=name, family=config.method, version=config.version, **summary,
                         peak_exposure_cents=max((p["committed_cents"] for p in result.capital_timeline), default=0)))
    fixed = next((row for row in rows if row["method"] == "fijo_10"), None)
    if fixed:
        for row in rows:
            row["net_vs_fixed_cents"] = row["net_profit_cents"] - fixed["net_profit_cents"]
    return dict(strategy=strategy, band=band, cohort=cohort, scope=scope, settlement_mode=mode,
                engine=f"capital-batch-v1/replay-{lab.MATH_VERSION}", rows=rows)


def context_reports(db):
    last_senate = db.execute(select(senate.SESSIONS).order_by(senate.SESSIONS.c.cutoff.desc(),
                                                           senate.SESSIONS.c.id.desc()).limit(1)).mappings().first()
    arena = db.execute(select(func.count(), func.max(BotArenaSnapshot.computed_at),
                              func.count(func.distinct(BotArenaSnapshot.selection_fingerprint)))
                       .where(BotArenaSnapshot.period == "cumulative")).one()
    supervisor = db.execute(select(SupervisorReport.id, SupervisorReport.run_at, SupervisorReport.payload)
                            .where(SupervisorReport.report_type == coliseum.REPORT)
                            .order_by(SupervisorReport.id.desc()).limit(1)).mappings().first()
    latest_states = latest_report_ids(db)
    state_expr = SupervisorReport.payload["state"].as_string()
    states = dict(db.execute(select(state_expr, func.count()).join(latest_states,
        (latest_states.c.id == SupervisorReport.id) & (latest_states.c.position == 1)).group_by(state_expr)).all())
    senate_context = None
    if last_senate:
        payload = last_senate["payload"]
        senate_context = dict(id=last_senate["id"], at=last_senate["cutoff"].isoformat() + "Z",
                              hypotheses=payload.get("hypotheses", [])[:8],
                              evaluations=payload.get("hypothesis_evaluations", [])[:8])
    return dict(senate=senate_context, supervisor_states={str(k): v for k, v in states.items()}, arena=dict(rows=arena[0], at=arena[1].isoformat() + "Z" if arena[1] else None,
                                                fingerprints=arena[2]),
                coliseum=dict(id=supervisor["id"], at=supervisor["run_at"].isoformat() + "Z",
                              source="Remuestreo de jornadas del Coliseo") if supervisor else None)


def latest(db):
    return db.execute(select(RUNS).order_by(RUNS.c.id.desc()).limit(1)).mappings().first()


def run(db, cutoff=None, *, force=False):
    started, cpu = perf_counter(), process_time()
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(391780422)")):
            return None
    now = senate.utcnow()
    cutoff = cutoff or now
    if cutoff > now:
        raise ValueError("El corte de investigación no puede estar en el futuro")
    prereg = protocol.register(db, cutoff, lab.strategy_shadow.PRIMARY_COMPETITIONS)
    previous = latest(db)
    context = context_reports(db)
    signals = [
        VERSION, lab.MATH_VERSION, context.get("senate", {}).get("id") if context["senate"] else None,
        db.scalar(select(func.max(S.settled_at))), db.scalar(select(func.max(PredictionResult.settled_at))),
        db.scalar(select(func.max(StrategyCapture.captured_at))), db.scalar(select(func.max(D.id))),
        db.execute(select(Bot.status, func.count()).group_by(Bot.status).order_by(Bot.status)).all(),
        db.scalar(select(func.max(BotConfig.id))), db.scalar(select(func.max(CapitalMethodConfig.id))),
        fingerprint([tuple(row) for row in db.execute(
            select(Match.id, Match.home_goals, Match.away_goals, Match.kickoff_utc,
                   StrategyCapture.captured_at, observed_corner_total())
            .join(StrategyCapture, StrategyCapture.match_id == Match.id)
            .where(Match.status == "finished").order_by(Match.id))]),
    ]
    due = db.scalar(select(func.count()).select_from(EXPERIMENTS)
                    .outerjoin(EVALUATIONS, EXPERIMENTS.c.id == EVALUATIONS.c.experiment_id)
                    .where(EVALUATIONS.c.experiment_id.is_(None), EXPERIMENTS.c.ends_at <= cutoff))
    january = cutoff >= protocol.JANUARY
    revision = fingerprint([str(s) for s in signals] + [due, january])
    if previous and previous["revision"] == revision and not force:
        return previous["id"]
    existing = db.scalar(select(RUNS.c.id).where(RUNS.c.revision == revision))
    if existing is not None:
        return existing
    historical, verified_historical, universes, incomplete = evidence(db, cutoff)
    operational, clocks, vectors = inventory(db, cutoff, verified_historical, incomplete, include_matrix=True)
    for rows in universes.values():
        for row in rows:
            clock = clocks.get((row["match_id"], row["market"]))
            if clock and (row["recorded_settlement"] is None or clock < row["recorded_settlement"]):
                row["recorded_settlement"] = clock
    accumulation = protocol.evaluate(db, prereg, universes, cutoff)
    predicted = {strategy: stats.predictive(historical, strategy) for strategy in WEIGHTS}
    partitions = defaultdict(list)
    for row in historical:
        for dimension, value in (("familia", row["family"]), ("competición", row["competition"]),
                                 ("periodo", row["day"][:7]), ("modelo", str(row["model"])),
                                 ("política", row["policy"])):
            partitions[dimension, value].append(row)
    predictive_segments = [{"dimension": k[0], "segment": k[1],
                            "strategies": {s: stats.predictive(rows, s) for s in WEIGHTS}}
                           for k, rows in sorted(partitions.items())]
    model_markets = defaultdict(list)
    for row in historical:
        model_markets[row["family"], row["model"], row["corrected_model"], row["policy"]].append(row)
    calibrations = [{"family": key[0], "model": key[1], "corrected_model": key[2], "policy": key[3], "strategy": strategy,
                     "bins": bins}
                    for key, rows in sorted(model_markets.items(), key=lambda item: str(item[0]))
                    for strategy in WEIGHTS if (bins := stats.calibration(rows, strategy))]
    selection, candidates, equivalents, counts = selection_report(universes, historical)
    validation = experiments(db, cutoff, universes)
    for item in candidates:
        comparison = capital_reference(db, item["strategy"], item["band"], item["cohort"], item["scope"], item["settlement_mode"])
        # Research eligibility comes from the fixed control. Capital is an independent sensitivity analysis.
        item["capital"] = next((r for r in comparison["rows"] if r["method"] == "fijo_10"), None)
    quarantine = db.scalar(select(RUNS.c.payload).where(RUNS.c.payload["version"].as_string() == "research-v4")
                           .order_by(RUNS.c.id.desc()).limit(1))
    if quarantine:
        old = quarantine["inventory"]
        operational["provenance_before"] = {
            "events": old["prospective_events"], "excluded": old["provenance_reasons"],
            "recovered": sum((r["match_id"], r["market"]) in clocks
                             for r in old.get("provenance_examples", [])),
        }
    validated = sum(item["state"] == "validado" for look in accumulation["looks"] for item in look["tests"].values())
    contradicted = any(r["state"] == "refutado" for r in validation)
    active = bool(accumulation)
    state = ("Evidencia contradictoria" if contradicted else "Evidencia independiente favorable" if validated
             else "Hipótesis en validación" if active
             else "Resultados preliminares" if candidates else "Evidencia insuficiente")
    findings = []
    if not candidates:
        findings.append(dict(source="Supervisor científico", title="Ninguna configuración reúne los criterios de candidatura",
                             evidence=f'{counts["with_100"]} universos de selección alcanzan 100 partidos comparables.',
                             impact="Cero configuraciones en seguimiento candidato.", state="exploración",
                             next="Continuar los controles prospectivos congelados."))
    for name, result in predicted.items():
        interval = result.get("brier_interval")
        if name != "mercado" and interval and interval[0] > 0:
            findings.append(dict(source="Supervisor científico", title=f"{name} registra mayor error Brier que el mercado",
                                 evidence=f'{result["matches"]} partidos emparejados. Intervalo descriptivo por fechas.',
                                 impact="La diferencia observada debilita la hipótesis de ventaja predictiva.",
                                 state="observación", next="Comprobar el resultado en el horizonte independiente."))
    if context["senate"]:
        for hypothesis in context["senate"]["hypotheses"][:2]:
            findings.append(dict(source="Gran Senado", title=f'Contraste registrado · {hypothesis["id"]}',
                                 evidence=f'Sesión {context["senate"]["id"]}', impact="Hipótesis de investigación.",
                                 state=hypothesis["state"], next="Consultar la evolución en el registro del Senado."))
    # Standalone context for comparing capital methods on the same captured decisions.
    capital = capital_reference(db)
    payload = dict(version=VERSION, at=cutoff.isoformat()+"Z", state=state, inventory=operational,
                   historical=dict(events=len(historical), matches=len({r["match_id"] for r in historical}),
                                   days=len({r["day"] for r in historical}), verified_events=len(verified_historical), incomplete_events=len(incomplete)),
                   predictive=predicted, segments=predictive_segments, calibration=calibrations, selections=selection,
                   selection_counts=counts, candidates=candidates, equivalents=equivalents, experiments=validation,
                   capital=capital, protocol=accumulation, matrix=vectors,
                   january_review_at=(previous["payload"].get("january_review_at") or cutoff.isoformat()+"Z")
                       if january and previous else cutoff.isoformat()+"Z" if january else None,
                   context=context, findings=findings[:6],
                   performance=dict(seconds=round(perf_counter()-started, 3), cpu_seconds=round(process_time()-cpu, 3)))
    return db.scalar(RUNS.insert().values(revision=revision, created_at=cutoff, payload=payload).returning(RUNS.c.id))


if __name__ == "__main__":
    from backend.app.db.database import engine

    sql_queries = 0

    @event.listens_for(engine, "before_cursor_execute")
    def count_query(*_):
        global sql_queries
        sql_queries += 1

    with session_scope() as database:
        identifier = run(database)
        print(f"Centro de conclusiones · evaluación {identifier if identifier is not None else 'concurrente'} · SQL {sql_queries}")
