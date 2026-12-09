"""Pre-kickoff comparisons with executable prices and independent market references."""

import datetime as dt
import math
import random
import statistics
from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
from types import SimpleNamespace

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import joinedload, selectinload

from backend.app.config.settings import get_settings
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match, MatchOdds
from backend.app.db.models.modeling import ModelVersion, Prediction
from backend.app.db.models.publication import FixedStrategyCapture, StrategyCapture
from backend.app.models.calibration.coherent import RESULT, corrected_forecasts
from backend.app.normalization.bookmakers import is_excluded_bookmaker
from backend.app.prediction.anomaly import CONTRADICTION, HIGH_UNCERTAINTY, LOW_RELIABILITY, compute_anomaly_flags
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.prediction.market_labels import DOUBLE_CHANCE_COMPONENTS
from backend.app.prediction.opportunities import confirmed_quote_age, ranking_score, valid_probability
from backend.app.services import lab_settlement
from backend.app.services.publication_service import selection_outcome
from backend.app.services.strategy_consensus import market_in_variant, research_report
from backend.app.services.strategy_dashboard import round_performance, selection_calibration, selection_history, ticket_profit

from backend.app.normalization.competitions import (
    API_CANDIDATE_COMPETITIONS, CONTINENTAL_CHAMPIONS, EXPERIMENTAL_COMPETITIONS,
    PRIMARY_COMPETITIONS, competition_scope_codes,
)

WEIGHTS = {"original": 1., "corregida": None, "mixta_80_20": .8, "mixta_65_35": .65,
           "mixta_50_50": .5, "mixta_35_65": .35, "mixta_20_80": .2, "mercado": 0.}
BANDS = {"principal": (1.35, 1.90), "1.20-1.34": (1.20, 1.35), "1.35-1.50": (1.35, 1.51),
         "1.51-1.70": (1.51, 1.71), "1.71-1.90": (1.71, 1.90), "1.20-1.90": (1.20, 1.90),
         "1.30-1.70": (1.30, 1.70)}
ODDS_BREAKDOWN_BANDS = ("1.20-1.34", "1.35-1.50", "1.51-1.70", "1.71-1.90")
INCLUSIVE_UPPER_BANDS = {"principal", "1.71-1.90", "1.20-1.90", "1.30-1.70"}
LEAGUES = PRIMARY_COMPETITIONS
# v2-2: quote currency follows the last confirmed download (as in the ranking), not the origin stamp.
SCHEMA_VERSION = "shadow-v2-2"
# Midnight in Madrid after 29 November 2026, expressed as naive UTC.
FIXED_STRATEGIES = ("original", "corregida")
FIXED_BAND = "1.35-1.50"
FIXED_STAKE_CENTS = 10000
FIXED_CAPTURE_DEADLINE = dt.timedelta(minutes=15)
STRATEGY_CAPTURE_LEAD = dt.timedelta(hours=5)
PROSPECTIVE_CUTOFF = dt.datetime(2026, 11, 29, 23)
# Pedido real del usuario (2026-12-04, Galatasaray): `choose()` solo mira
# la puntuacion de cada candidato, que premia la cuota mas alta -- una
# unica casa con un precio desactualizado/aislado (Pinnacle a 1.47 cuando
# casi todo el mercado ya estaba en 1.37/1.40) se capturaba igual, sin que
# nada comprobase si alguna otra casa la respaldaba. Una cuota ahora solo
# es candidata si al menos otra casa distinta ofrece un precio cercano
# (`ODDS_CONSENSUS_MIN_HOUSES - 1` casas adicionales dentro de
# `ODDS_CONSENSUS_MAX_SPREAD`) -- nunca se promedia ni se sustituye el
# precio de la casa elegida, solo se descartan las aisladas que ninguna
# otra respalda. 4% separa claramente el caso real (1.47 vs 1.37/1.40,
# ~5-7%) de un movimiento normal de mercado entre casas serias.
#
# El chequeo solo se aplica si la seleccion tiene, en total, al menos
# `ODDS_CONSENSUS_MIN_HOUSES` casas distintas cotizandola -- confirmado
# contra datos reales (2026-12-04): `home_team_total_goals`/
# `away_team_total_goals` SIEMPRE llegan con una unica casa (nunca hay
# una segunda con la que comparar), asi que exigir consenso ahi no
# detectaria precios aislados, solo dejaria esos dos mercados sin ninguna
# selección posible para siempre. Decision explicita del usuario: cuando
# estructuralmente no hay nada con que comparar, la cuota pasa igual que
# antes; el filtro es para descartar la aislada DENTRO de un grupo que SI
# tiene varias casas, no para exigir cobertura que no existe.
ODDS_CONSENSUS_MIN_HOUSES = 2
ODDS_CONSENSUS_MAX_SPREAD = .04


def _consensus_filtered(quotes):
    groups = defaultdict(list)
    for quote in quotes:
        groups[(quote.market, quote.line, quote.selection)].append(quote)
    kept = []
    for group in groups.values():
        if len({quote.bookmaker for quote in group}) < ODDS_CONSENSUS_MIN_HOUSES:
            kept.extend(group)
            continue
        for quote in group:
            agreeing = sum(
                1 for other in group
                if other is not quote and other.bookmaker != quote.bookmaker
                and max(quote.price, other.price) / min(quote.price, other.price) - 1 <= ODDS_CONSENSUS_MAX_SPREAD
            )
            if agreeing >= ODDS_CONSENSUS_MIN_HOUSES - 1:
                kept.append(quote)
    return kept


def in_band(price, name):
    lo, hi = BANDS[name]
    return lo <= price <= hi if name in INCLUSIVE_UPPER_BANDS else lo <= price < hi


def independent_reference(rows, market, lookup, quote):
    kind, line, side = lookup[market]
    if market in DOUBLE_CHANCE_COMPONENTS:
        kind, line = "match_result", None
        wanted = [lookup[m][2] for m in DOUBLE_CHANCE_COMPONENTS[market]]
    else:
        wanted = [side]
    sides = {"match_result": {"home", "draw", "away"}, "btts": {"yes", "no"}}.get(kind, {"over", "under"})
    by_house = defaultdict(dict)
    for row in rows:
        if (row.bookmaker != quote.bookmaker and (row.market, row.line) == (kind, line)
                and row.selection in sides
                and abs(row.provider_updated_at - quote.provider_updated_at) <= dt.timedelta(hours=1)):
            by_house[row.bookmaker][row.selection] = row
    values, origins = [], []
    for group in by_house.values():
        if group.keys() != sides:
            continue
        timestamps = [r.provider_updated_at for r in group.values()]
        if max(timestamps) - min(timestamps) > dt.timedelta(minutes=15):
            continue
        implied = {s: 1 / r.price for s, r in group.items()}
        values.append(sum(implied[s] for s in wanted) / sum(implied.values()))
        origins.extend(group.values())
    if len(values) < 2:
        return None
    return {
        "probability": statistics.mean(values), "houses": len(values),
        "quote_ids": sorted(r.history_quote_id for r in origins),
        "first_origin": min(r.provider_updated_at for r in origins).isoformat(),
        "last_origin": max(r.provider_updated_at for r in origins).isoformat(),
    }


def probabilities_for(original, corrected, reference):
    probabilities = {"original": original, "corregida": corrected}
    if reference:
        probabilities.update({
            name: weight * original + (1-weight) * reference["probability"]
            for name, weight in WEIGHTS.items() if name not in probabilities
        })
    return probabilities


def candidate_score(probability, price, data_quality, confidence, low, high, age, max_age):
    width_quality = 1 - (high-low) if valid_probability(low) and valid_probability(high) and low <= high else 0
    return ranking_score(probability, probability * price - 1,
                         confidence if valid_probability(confidence) else 0,
                         data_quality if valid_probability(data_quality) else 0,
                         max(0, 1-age/max_age) if max_age else float(age == 0),
                         width_quality)


def choose(candidates, strategy, band, minimum):
    ranked = []
    for r in candidates:
        p = r["probabilities"].get(strategy)
        if p is None or p < minimum or not in_band(r["price"], band) or p * r["price"] <= 1:
            continue
        score = r["scores"][strategy]
        ranked.append((score, p, p * r["price"], -r["quote_id"], r))
    if not ranked:
        return None
    score, probability, ev_plus_one, _, record = max(ranked, key=lambda a: a[:4])
    return {**record, "probability": probability, "ev": ev_plus_one-1, "score": score}


def capture_strategy_due(db, now=None, *, experimental=False, preview_match_ids=None, fixed_bots=False, preview_decisions=False,
                         preview_candidates=False, preview_calibration=False):
    from backend.app.services.model_service import load_model_artifact
    from backend.app.services.prediction_service import (
        ALL_MARKET_TO_ODDS_LOOKUP as lookup, _market_line_and_selection, score_api_candidate, score_champions_candidate, shadow_result_forecasts,
    )

    cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    settings = get_settings()
    minimum = settings.shadow_min_probability
    max_age = settings.max_odds_age_minutes or settings.opportunity_max_odds_age_minutes

    @lru_cache(maxsize=None)
    def coherent_artifact(version):
        if (not version.artifact_path or not version.created_at or version.created_at > cutoff
                or not version.training_end or version.training_end > version.created_at.date()):
            return None
        try:
            artifact = load_model_artifact(version)
            return artifact if artifact.get("coherent_calibration", {}).get("temperature") is not None else None
        except (OSError, ValueError):
            return None

    @lru_cache(maxsize=None)
    def shadow_candidate(league):
        versions = db.query(ModelVersion).filter(
            ModelVersion.dataset_version.like(f"{league}:%"), ModelVersion.created_at <= cutoff,
            ModelVersion.is_active.is_(False),
        ).order_by(ModelVersion.created_at.desc()).limit(20)
        return next((version for version in versions if (version.metrics or {}).get(
            "joint_1x2", {}).get("reason") == "accepted" and coherent_artifact(version)), None)

    due = db.query(Match).join(Competition).filter(
        Competition.code.in_(EXPERIMENTAL_COMPETITIONS if experimental else LEAGUES), Match.status == "scheduled",
        Match.kickoff_utc > cutoff,
    )
    capture_model = FixedStrategyCapture if fixed_bots else StrategyCapture
    if fixed_bots:
        due = due.filter(
            Match.kickoff_utc >= cutoff + FIXED_CAPTURE_DEADLINE, Match.kickoff_utc <= cutoff + STRATEGY_CAPTURE_LEAD,
            ~Match.id.in_(db.query(FixedStrategyCapture.match_id)),
        )
    elif preview_match_ids is None:
        due = due.filter(Match.kickoff_utc <= cutoff + STRATEGY_CAPTURE_LEAD,
                         ~Match.id.in_(db.query(StrategyCapture.match_id)))
    else:
        due = due.filter(Match.id.in_(preview_match_ids))
    if preview_candidates:
        due = due.options(joinedload(Match.competition), selectinload(Match.odds).joinedload(MatchOdds.archived_quote))
    due = due.all()
    previews = {}
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    captured = 0
    candidate_rows = defaultdict(dict)
    for code in (() if experimental else API_CANDIDATE_COMPETITIONS):
        fixtures = [m for m in due if m.competition.code == code]
        if not fixtures:
            continue
        if code == "champions_league":
            candidate_version, outputs, _ = score_champions_candidate(db, fixtures, cutoff)
        else:
            candidate_version, outputs, _ = score_api_candidate(db, fixtures, cutoff, code)
        for row in outputs:
            if row.market not in lookup or not valid_probability(row.model_probability):
                continue
            line, selection = _market_line_and_selection(row.market)
            candidate_rows[row.match_id][row.market] = SimpleNamespace(
                id=None, created_at=cutoff, line=line, selection=selection,
                model_version=candidate_version, model_version_id=candidate_version.id,
                model_probability=row.model_probability, calibrated_probability=row.calibrated_probability,
                data_quality=row.data_quality, confidence=row.confidence, uncertainty_low=row.uncertainty_low,
                uncertainty_high=row.uncertainty_high, calibration_source=row.calibration_source,
            )
    def prediction_query():
        return db.query(Prediction).filter(Prediction.created_at <= cutoff).options(
            joinedload(Prediction.model_version)).order_by(Prediction.created_at, Prediction.id)

    predictions_by_match = defaultdict(dict)
    if preview_candidates and due:
        for prediction in prediction_query().filter(Prediction.match_id.in_([match.id for match in due])):
            if prediction.market in lookup and valid_probability(prediction.model_probability):
                predictions_by_match[prediction.match_id][prediction.market] = prediction
    for match in due:
        predictions = predictions_by_match[match.id] if preview_candidates else {
            prediction.market: prediction for prediction in prediction_query().filter(Prediction.match_id == match.id)
            if prediction.market in lookup and valid_probability(prediction.model_probability)
        }
        candidate_only = not predictions and bool(candidate_rows[match.id])
        if candidate_only:
            predictions = candidate_rows[match.id]
        raw = {m: p.model_probability for m, p in predictions.items()}
        marginals = {m: p.calibrated_probability for m, p in predictions.items()
                     if p.model_version.created_at <= cutoff and p.model_version.training_end
                     and p.model_version.training_end <= p.model_version.created_at.date()}
        result_versions = {predictions[m].model_version for m in RESULT if m in predictions}
        version = next(iter(result_versions)) if len(result_versions) == 1 else None
        artifact = coherent_artifact(version) if version else None
        correction_input = raw
        if artifact is None and all(m in raw for m in RESULT):
            candidate = shadow_candidate(match.competition.code)
            if candidate is not None:
                candidate_artifact = coherent_artifact(candidate)
                forecast = shadow_result_forecasts(db, match, candidate_artifact, cutoff)
                if all(m in forecast for m in RESULT):
                    correction_input = {**raw, **forecast}
                    artifact, version = candidate_artifact, candidate
        t = artifact["coherent_calibration"]["temperature"] if artifact else None
        corrected = ({
            market: (p.calibrated_probability if p.calibrated_probability is not None else p.model_probability,
                     p.calibration_source or "original_fallback")
            for market, p in predictions.items()
        } if candidate_only else corrected_forecasts(correction_input, marginals, t))
        quotes = _consensus_filtered([q for q in match.odds if q.snapshot_type == "pre_match" and not is_excluded_bookmaker(q.bookmaker)
                  and math.isfinite(q.price) and q.price > 1
                  and (age := confirmed_quote_age(q, cutoff)) is not None and age <= max_age])
        candidates = []
        # Capa de control de calidad (incidencia 2026-12-01, partido 30243):
        # antes de este punto, esta captura NUNCA consultaba `anomaly.py`
        # (CONTRADICCION/ALTA_INCERTIDUMBRE/SENAL_BAJA_FIABILIDAD), aunque
        # ese modulo ya existia y ya se usaba para el ranking principal de
        # senhales -- solo nunca se conecto aqui. No es un sistema nuevo ni
        # distinto, ni toca `candidate_score`/`choose`/WEIGHTS (las formulas
        # de las 8 estrategias, intactas): solo impide que una prediccion ya
        # senhalada como anomala por el mecanismo EXISTENTE llegue siquiera
        # a ser candidata, igual que una sin cuota valida ya no lo era.
        # `isinstance(p, Prediction)`: las SimpleNamespace de `candidate_rows`
        # (modelos aun no activos, "_candidate") no tienen todos los campos
        # que pide `compute_anomaly_flags` -- ese camino, ya filtrado por
        # otras vias, se deja igual que antes.
        real_predictions = [q for q in predictions.values() if isinstance(q, Prediction)]
        blocked_markets = {
            market
            for market, p in predictions.items()
            if isinstance(p, Prediction)
            and bool({CONTRADICTION, HIGH_UNCERTAINTY, LOW_RELIABILITY} & set(
                compute_anomaly_flags(p, real_predictions, settings)
            ))
        }
        for market, p in predictions.items():
            if market in blocked_markets:
                continue
            for quote in quotes:
                if (quote.market, quote.line, quote.selection) != lookup[market]:
                    continue
                reference = independent_reference(quotes, market, lookup, quote)
                corrected_p, source = corrected[market]
                probabilities = probabilities_for(raw[market], corrected_p, reference)
                age = confirmed_quote_age(quote, cutoff)
                scores = {name: candidate_score(prob, quote.price, p.data_quality, p.confidence, p.uncertainty_low,
                                                p.uncertainty_high, age, max_age)
                          for name, prob in probabilities.items()}
                candidates.append({
                    "market": market, "line": p.line, "selection": p.selection, "price": quote.price,
                    "bookmaker": quote.bookmaker, "quote_id": quote.history_quote_id,
                    "origin_at": quote.provider_updated_at.isoformat(), "fetched_at": quote.fetched_at.isoformat(),
                    "recorded_at": quote.recorded_at.isoformat(), "reference": reference,
                    "probabilities": probabilities, "scores": scores, "corrected_source": source,
                    "corrected_model_version_id": version.id if t and source in ("joint_temperature", "coherent_1x2") else p.model_version_id,
                    "prediction_id": p.id, "prediction_source": f"{match.competition.code.removesuffix('_league')}_candidate" if candidate_only else "stored_prediction",
                    "prediction_at": p.created_at.isoformat(), "model_version_id": p.model_version_id,
                    "research_quality": {"data_quality": p.data_quality, "confidence": p.confidence,
                                         "uncertainty_low": p.uncertainty_low, "uncertainty_high": p.uncertainty_high,
                                         "quote_confirmation_age_minutes": age,
                                         "calibration_source": getattr(p, "calibration_source", None)},
                })
        if preview_candidates and not preview_decisions:
            research_inputs = ({"calibration_inputs": (match, predictions, corrected)}
                               if preview_calibration else {})
            previews[match.id] = {"candidate_rows": candidates, "predictions": len(predictions),
                                  "blocked_markets": sorted(blocked_markets),
                                  "reason": "no_prediction" if not predictions else
                                  "no_valid_quotes" if not candidates else "no_eligible_market", **research_inputs}
            continue
        common = {}
        for row in sorted(candidates, key=lambda r: (-r["price"], r["quote_id"])):
            if row["reference"] and in_band(row["price"], "principal"):
                common.setdefault(row["market"], row)
        strategies, bands = (FIXED_STRATEGIES, (FIXED_BAND,)) if fixed_bots else (WEIGHTS, BANDS)
        decisions = {f"{strategy}:{band}": choose(candidates, strategy, band, minimum)
                     for strategy in strategies for band in bands}
        passes = {
            key: ("selected" if selected else ("no_prediction" if not predictions else
                  "no_valid_quotes" if not candidates else
                  "no_independent_reference" if not any(key.split(":")[0] in row["probabilities"] for row in candidates)
                  else "no_eligible_market"))
            for key, selected in decisions.items()
        }
        reason = ("no_prediction" if not predictions else "no_valid_quotes" if not candidates else
                  "no_eligible_market" if not any(value is not None for value in decisions.values()) else "captured")
        if preview_match_ids is not None:
            previews[match.id] = {
                "predictions": len(predictions), "verified_quotes": len(quotes),
                "candidates": len(candidates), "reason": reason, "decision_reasons": passes,
            }
            if preview_candidates:
                previews[match.id]["candidate_rows"] = candidates
            if preview_decisions:
                previews[match.id]["decisions"] = decisions
            continue
        # Retry missing inputs until the last scan that can meet the publication deadline.
        wait_until = FIXED_CAPTURE_DEADLINE + dt.timedelta(minutes=5) if fixed_bots else dt.timedelta(minutes=15)
        if reason in ("no_prediction", "no_valid_quotes") and match.kickoff_utc - cutoff > wait_until:
            continue
        captured_at = cutoff
        if fixed_bots:
            captured_at = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
            if match.kickoff_utc - captured_at < FIXED_CAPTURE_DEADLINE:
                continue
        # Guard a long-running capture that crossed kickoff after querying the fixtures.
        if (now is None and dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) >= match.kickoff_utc):
            continue
        research = {}
        if experimental and not fixed_bots:
            from backend.app.services.bot_bankroll import INITIAL_CENTS, evaluate_cut
            from backend.app.services.evaluation_service import market_track_records_with_provenance

            capital = dict(available=INITIAL_CENTS, equity=INITIAL_CENTS, reserved=0,
                           peak=INITIAL_CENTS, pending_matches=set())
            policy = evaluate_cut(
                db, [match], [], capital, cutoff, continuous=True,
                provenance=market_track_records_with_provenance(db, match.competition.code, as_of=cutoff),
            )
            research = {"competition_scope": "experimental", "bot_observation": {
                "tickets": policy["tickets"], "reason": policy["capital"]["reason"],
                "reference_capital_cents": INITIAL_CENTS,
            }}
            if now is None and dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) >= match.kickoff_utc:
                continue
        result = db.execute(insert(capture_model).values(
            match_id=match.id, captured_at=captured_at,
            payload={"version": SCHEMA_VERSION, "scheduled_kickoff": match.kickoff_utc.isoformat(),
                     "minimum": minimum, "max_age_minutes": max_age, "universe": len(predictions),
                     "candidate_count": len(candidates), "bands": BANDS, "reason": reason,
                     "blocked_by_quality_gate": sorted(blocked_markets),
                     "common": list(common.values()), "decisions": decisions, "decision_reasons": passes, **research},
        ).on_conflict_do_nothing(index_elements=["match_id"]).returning(capture_model.match_id))
        captured += result.scalar_one_or_none() is not None
    return captured if preview_match_ids is None else previews


def _probability_metrics(pairs):
    blocks = defaultdict(list)
    for p, outcome, kickoff in pairs:
        blocks[kickoff[:10]].append(((p-outcome)**2, -math.log(max(1e-12, p if outcome else 1-p))))
    values = [value for block in blocks.values() for value in block]
    interval = None
    if len(blocks) >= 5:
        rng = random.Random(42)
        samples = sorted(statistics.mean(v[0] for block in sample for v in block)
                         for _ in range(500) if (sample := rng.choices(list(blocks.values()), k=len(blocks))))
        interval = [samples[12], samples[-13]]
    return {
        "n": len(pairs), "date_blocks": len(blocks),
        "brier": statistics.mean(v[0] for v in values) if values else None,
        "log_loss": statistics.mean(v[1] for v in values) if values else None,
        "brier_interval": interval,
    }


def economics(rows, *, stake_cents=1000, stake_for=None):
    """`stake_for(row) -> int`, when given, overrides the flat `stake_cents`
    per row (Capital Lab's own engine, never duplicated here -- see
    `_capital_overlay`). With `stake_for=None` this is byte-for-byte the
    original flat-stake accounting (every row resolves to the same
    `stake_cents`, so `daily_volume`/`total_volume` below equal
    `stake_cents*count` exactly as before)."""
    resolve = stake_for or (lambda row: stake_cents)
    settled = [r for r in rows if r["outcome"] in ("won", "lost")]
    running = peak = drawdown = 0
    curve = []
    daily = defaultdict(int)
    daily_volume = defaultdict(int)
    by_kickoff = defaultdict(int)
    total_volume = 0
    for r in settled:
        amount = resolve(r)
        profit = ticket_profit(r, amount)
        by_kickoff[r["kickoff"]] += profit
        daily[r["kickoff"][:10]] += profit
        daily_volume[r["kickoff"][:10]] += amount
        total_volume += amount
    for kickoff, value in sorted(by_kickoff.items()):
        running += value
        peak = max(peak, running)
        drawdown = max(drawdown, peak-running)
        curve.append({"at": kickoff, "profit_cents": running})
    n = len(settled)
    interval = None
    if len(daily) >= 5:
        rng = random.Random(42)
        blocks = [(daily[day], daily_volume[day]) for day in daily]
        boot = sorted(sum(v for v,_ in sample)/volume
                      for _ in range(500) if (sample := rng.choices(blocks, k=len(blocks)))
                      and (volume := sum(k for _,k in sample)))
        interval = [boot[12], boot[-13]] if len(boot) > 24 else None
    payout = lab_settlement.payout_stats(
        {**r, "stake_cents": resolve(r), "profit_cents": ticket_profit(r, resolve(r))}
        for r in settled if r.get("early_payout_evidence")
    )
    return {
        "early_payout": payout,
        "economic_wins": sum(lab_settlement.economic_outcome(r) == "won" for r in settled),
        "selections": len(rows), "settled": n, "wins": sum(r["outcome"] == "won" for r in settled),
        "losses": sum(r["outcome"] == "lost" for r in settled), "void": sum(r["outcome"] == "void" for r in rows),
        "accuracy": sum(r["outcome"] == "won" for r in settled)/n if n else None,
        "calibration_gap": statistics.mean(r["probability"] - (r["outcome"] == "won") for r in settled) if n else None,
        "mean_odds": statistics.mean(r["price"] for r in settled) if n else None,
        "mean_probability": statistics.mean(r["probability"] for r in settled) if n else None,
        "mean_ev": statistics.mean(r["ev"] for r in settled) if n else None,
        "profit_cents": running, "roi": running/total_volume if total_volume else None, "drawdown_cents": drawdown,
        "roi_interval": interval, "curve": curve,
    }


def _capital_overlay(db, method, strategy, *, band, market, scope, competition, period, round_number, cohort,
                     date_from, date_to, with_future):
    """Virtual stake/profit for `strategy`'s own frozen decisions, read-only
    and computed EXCLUSIVELY through Capital Lab's existing engine
    (`capital_lab.replay_historical`/`compute_optimal_capitalization`/
    `_size`) -- never a new formula, never a ledger/ticket write. Returns
    `None` for an unknown method name.

    `with_future`, when true, also estimates (never commits) the NEXT
    stake from the live ledger state at "now" -- skipped for a method
    without a safe per-decision rule (joint/batch sizing, e.g. the CAI
    family) or for the bare retrospective-only analysis
    (`capital_lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME`), exactly like Capital
    Lab's own `needs_freeze` gate already refuses to run that one
    prospectively without an explicit freeze."""
    from backend.app.services import capital_lab
    from backend.app.services.capital_methods import LedgerState, METHOD_SIZERS

    if method == capital_lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME:
        replay, _ = capital_lab.compute_optimal_capitalization(
            db, strategy=strategy, band=band, market_scope="all", scope=scope, competition=competition,
            period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
            diagnostics=False)
        family, params = "optimal_fraction", None
    else:
        try:
            config = capital_lab.resolve_method_config(db, method)
        except ValueError:
            return None
        family, params = config.method, config.params
        replay = capital_lab.replay_historical(
            db, strategy=strategy, method=family, params=params, band=band, market_scope="all", scope=scope,
            market=market, competition=competition, period=period, round_number=round_number, cohort=cohort,
            date_from=date_from, date_to=date_to)
    stake_by_match = {ticket["match_id"]: ticket["stake_cents"] for ticket in replay.tickets}
    estimator = None
    if with_future and method != capital_lab.OPTIMAL_RETROSPECTIVE_METHOD_NAME and family in METHOD_SIZERS:
        settled = sum(1 for t in replay.tickets if t["decision"] == "selected" and t["status"] in ("won", "lost", "void"))
        ledger_state = LedgerState(
            available_cents=replay.available_cents, committed_cents=replay.committed_cents,
            protected_reserve_cents=replay.protected_reserve_cents, realized_profit_cents=replay.realized_profit_cents,
            realized_loss_cents=replay.realized_loss_cents, peak_equity_cents=replay.peak_equity_cents,
            settled_count=settled, initial_capital_cents=replay.initial_capital_cents)
        now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

        def estimator(decision, competition_code):
            return capital_lab._size(family, params, ledger_state, decision, db=db, competition_code=competition_code,
                                     decision_at=now, reliability_cache={}, intent=True)
    return {"stake_by_match": stake_by_match, "estimate": estimator}


def _weekend_dates(now):
    from zoneinfo import ZoneInfo

    madrid = ZoneInfo("Europe/Madrid")
    day = now.astimezone(madrid).date()
    friday = day - dt.timedelta(days=(day.weekday() - 4) % 7)
    return madrid, friday, friday + dt.timedelta(days=4)


def _strategy_period_filter(db, query, competition_codes, period, round_number=None):
    """Select the season and the last closed round independently for each league."""
    from sqlalchemy import func

    now = dt.datetime.now(dt.timezone.utc)
    if period == "weekend":
        madrid, start, end = _weekend_dates(now)
        start_utc, end_utc = (
            dt.datetime.combine(day, dt.time.min, madrid).astimezone(dt.timezone.utc).replace(tzinfo=None)
            for day in (start, end)
        )
        return query.filter(Match.kickoff_utc >= start_utc, Match.kickoff_utc < end_utc)
    if period in ("last_7_days", "last_30_days"):
        # Pedido por el Laboratorio de Capital (filtros genericos, seccion 2)
        # -- puramente aditivo, no afecta a "weekend"/"season"/"round" ya
        # existentes ni a sus llamantes actuales.
        days = 7 if period == "last_7_days" else 30
        cutoff = now.replace(tzinfo=None) - dt.timedelta(days=days)
        return query.filter(Match.kickoff_utc >= cutoff, Match.kickoff_utc <= now.replace(tzinfo=None))

    ranked = db.query(
        Match.competition_id.label("competition_id"), Match.season_id.label("season_id"),
        func.row_number().over(
            partition_by=Match.competition_id, order_by=(Match.kickoff_utc.desc(), Match.id.desc()),
        ).label("position"),
    ).join(Competition).filter(
        Competition.code.in_(competition_codes), Match.status == "finished",
        Match.kickoff_utc <= now.replace(tzinfo=None),
    ).subquery()
    seasons = db.query(ranked.c.season_id).filter(ranked.c.position == 1)
    if period in ("season", "round"):
        query = query.filter(Match.season_id.in_(seasons))
        return query.filter(Match.matchday == round_number) if period == "round" else query

    from backend.app.services.continuous_learning import closed_round_results

    fixtures = db.query(
        Match.id, Match.competition_id, Match.season_id, Match.round_name, Match.matchday,
        Match.status, Match.kickoff_utc, Match.home_goals, Match.away_goals,
    ).filter(Match.season_id.in_(seasons)).order_by(Match.kickoff_utc.desc(), Match.id.desc()).all()
    closed = closed_round_results(fixtures)
    latest = {}
    for fixture in fixtures:
        if fixture.id in closed:
            latest.setdefault(fixture.competition_id, (fixture.season_id, fixture.round_name or fixture.matchday))
    ids = [fixture.id for fixture in fixtures if latest.get(fixture.competition_id)
           == (fixture.season_id, fixture.round_name or fixture.matchday)]
    return query.filter(Match.id.in_(ids))


def strategy_report(db, band="principal", competition=None, *, scope="primary", market=None,
                    strategy=None, date_from=None, date_to=None, cohort="all", period=None, round_number=None, fixed_bots=False, stake_cents=None, history_limit=60, dashboard=None, capital_history=False, kickoff_before=None, settlement_mode="traditional", goal_evidence=None, promotion_evidence=None, capital_method=None):
    from backend.app.services.prematch import capture_choice, cohort_key, policy, upcoming_provisionals

    if not capital_history:
        settlement_mode = lab_settlement.scoped_mode(settlement_mode, scope, competition)
    capture_model = FixedStrategyCapture if fixed_bots else StrategyCapture
    stake_cents = stake_cents if stake_cents is not None else FIXED_STAKE_CENTS if fixed_bots else 1000
    query = db.query(capture_model, Match, observed_corner_total()).join(
        Match, Match.id == capture_model.match_id,
    ).filter(capture_model.captured_at < Match.kickoff_utc)
    visible = set(competition_scope_codes(scope))
    query = query.join(Competition).filter(Competition.code.in_(visible))
    if cohort == "baseline":
        query = query.filter(StrategyCapture.captured_at < PROSPECTIVE_CUTOFF)
    elif cohort == "prospective":
        query = query.filter(StrategyCapture.captured_at >= PROSPECTIVE_CUTOFF)
    if competition:
        codes = CONTINENTAL_CHAMPIONS if competition == "continental_champions" else (competition,)
        query = query.filter(Competition.code.in_(codes))
        visible.intersection_update(codes)
    period_fixtures = None
    if period in ("season", "latest_round", "round", "weekend", "last_7_days", "last_30_days"):
        query = _strategy_period_filter(db, query, visible, period, round_number)
    if not capital_history and period in ("round", "weekend", "last_7_days", "last_30_days"):
        schedule = db.query(Match).join(Competition).filter(Competition.code.in_(visible))
        period_fixtures = _strategy_period_filter(db, schedule, visible, period, round_number)
        period_fixtures = period_fixtures.order_by(Match.kickoff_utc, Match.id).all()
    if kickoff_before is not None:
        query = query.filter(Match.kickoff_utc < kickoff_before)
    if date_from:
        query = query.filter(Match.kickoff_utc >= date_from)
    if date_to:
        query = query.filter(Match.kickoff_utc < date_to + dt.timedelta(days=1))
    strategies = (strategy,) if strategy else FIXED_STRATEGIES if fixed_bots else tuple(WEIGHTS)
    if dashboard or capital_history:
        query = query.options(joinedload(Match.home_team), joinedload(Match.away_team),
                              joinedload(Match.competition), joinedload(Match.statistics))
    captures = query.order_by(Match.kickoff_utc, Match.id).all()
    eligible_captures = [
        (capture, match) for capture, match, _ in captures if match.status == "finished"
        and not fixed_bots and lab_settlement.uses_early_payout(match.competition.code, settlement_mode)
    ]
    if goal_evidence is None or callable(goal_evidence):
        eligible_matches = [match for _, match in eligible_captures]
        goal_evidence = (goal_evidence(eligible_matches) if callable(goal_evidence)
                         else lab_settlement.archived_goal_leads(db, eligible_matches))
    if promotion_evidence is None or callable(promotion_evidence):
        promotion_evidence = (promotion_evidence(eligible_captures) if callable(promotion_evidence)
                              else lab_settlement.archived_promotions(db, eligible_captures))
    view = "capital_history" if capital_history else dashboard and dashboard["view"]
    focused = dashboard and dashboard["focus"]
    capital = None
    if capital_method and focused and view in ("results", "upcoming"):
        # `with_future` siempre activo: tanto "Próximas selecciones" (dentro
        # de "results") como la pestaña "upcoming" muestran picks aun sin
        # capturar (provisionales), que solo pueden tener una estimacion
        # en vivo, nunca el importe comprometido en el replay.
        capital = _capital_overlay(db, capital_method, focused, band=band, market=market, scope=scope,
                                   competition=competition, period=period, round_number=round_number, cohort=cohort,
                                   date_from=date_from, date_to=date_to, with_future=True)
    seasons = {}
    if view == "evolution" and captures:
        from backend.app.db.models.core import Season

        seasons = dict(db.query(Season.id, Season.label).filter(
            Season.id.in_({match.season_id for _, match, _ in captures})).all())
    decisions = defaultdict(list)
    comparisons = defaultdict(list)
    quality_by_league = defaultdict(list)
    history = []
    fixture_counts = defaultdict(int)
    if view == "ranking":
        configurations = {(name, key, variant): {"wins": 0, "losses": 0, "profit_cents": 0, "current_win_streak": 0}
                          for name in strategies for key in BANDS for variant in ("all", "no_corners", "only_corners")}

    for capture, match, corners in captures:
        if not capital_history:
            fixture_counts[match.competition.code] += 1
        stats = match.statistics
        if corners is None and stats and stats.home_corners is not None and stats.away_corners is not None:
            if min(stats.home_corners, stats.away_corners) >= 0:
                corners = stats.home_corners + stats.away_corners

        def outcome(market):
            if match.status == "cancelled":
                return "void"
            if match.status != "finished":
                return "pending"
            settled = selection_outcome(market, match.home_goals, match.away_goals, corners)
            return "unverified" if settled is None else "won" if settled else "lost"

        def settlement(pick, result):
            market = pick["market"]
            enabled = not fixed_bots and lab_settlement.uses_early_payout(match.competition.code, settlement_mode)
            promotion = None
            if enabled and market in lab_settlement.WIN_MARKETS and promotion_evidence:
                promotion = promotion_evidence.get((capture.match_id, market, pick.get("bookmaker"), Decimal(str(pick["price"]))))
            return lab_settlement.settlement_details(
                market, result, goal_evidence.get(match.id), (match.home_goals, match.away_goals),
                enabled, promotion,
            )

        if view == "ranking":
            if match.status != "finished":
                continue
            for name in strategies:
                for key in BANDS:
                    for variant in ("all", "no_corners", "only_corners"):
                        row = capture_choice(capture.payload, name, key, variant)
                        if not row or not market_in_variant(row["market"], None if variant == "all" else variant):
                            continue
                        result = outcome(row["market"])
                        if result not in ("won", "lost"):
                            continue
                        details = settlement(row, result)
                        profit = ticket_profit({**row, "outcome": result, **details}, stake_cents)
                        paid_win = details.get("economic_outcome", result) == "won"
                        counts = configurations[name, key, variant]
                        counts["wins" if paid_win else "losses"] += 1
                        counts["profit_cents"] += profit
                        counts["current_win_streak"] = counts["current_win_streak"] + 1 if paid_win else 0
            continue

        label = f"{match.home_team.canonical_name} – {match.away_team.canonical_name}"
        fixture = {"match_id": match.id, "match": label, "league": match.competition.code,
                   "kickoff": match.kickoff_utc.isoformat()+"Z", "capture": capture.captured_at.isoformat()+"Z"}
        if view == "home":
            fixture["quality_gate_blocked"] = capture.payload.get("blocked_by_quality_gate")
        if view in ("results", "evolution", "export"):
            fixture["competition"] = match.competition.name
        if view == "results" and match.status == "finished":
            fixture["observed_corners"] = corners
        if view in ("results", "export"):
            fixture["teams"] = [{"name": team.canonical_name, "logo_url": team.logo_url}
                                for team in (match.home_team, match.away_team)]
        if capital_history:
            fixture["capital_round_key"] = (match.competition_id, match.season_id, match.round_name or match.matchday)
        if view == "evolution":
            fixture.update(season=seasons.get(match.season_id), round=match.round_name or match.matchday)
        tickets = {}
        for name in strategies:
            row = capture_choice(capture.payload, name, band, market)
            if row and not market_in_variant(row["market"], market):
                row = None
            tickets[name] = None
            if row:
                result = outcome(row["market"])
                tickets[name] = {**fixture, **row, "outcome": result, **settlement(row, result)}
                decisions[name].append(tickets[name])
        if capital_history and capture.payload.get("cohort_decisions"):
            fixture["cohort_decisions"] = {}
            for variant in ("all", "no_corners", "only_corners"):
                fixture["cohort_decisions"][variant] = {}
                for name in strategies:
                    pick = capture_choice(capture.payload, name, band, variant)
                    if pick and market_in_variant(pick["market"], market):
                        result = outcome(pick["market"])
                        fixture["cohort_decisions"][variant][name] = {**pick, "outcome": result, **settlement(pick, result)}
        history.append({**fixture, "decisions": tickets, "decision_reasons": {
            name: (capture.payload.get("cohort_reasons", {}).get(f"{name}:{band}:{cohort_key(market)}")
                   or capture.payload.get("decision_reasons", {}).get(f"{name}:{band}")) for name in strategies
        }, "bot_observation": capture.payload.get("bot_observation")})
        for row in (() if view in ("export", "home", "consensus", "capital_history") else capture.payload["common"]):
            if not market_in_variant(row["market"], market):
                continue
            result = outcome(row["market"])
            if result in ("won", "lost") and all(name in row["probabilities"] for name in WEIGHTS):
                for name in strategies:
                    observation = (row["probabilities"][name], result == "won", fixture["kickoff"])
                    comparisons[name].append(observation)
                    quality_by_league[name, match.competition.code].append(observation)

    if view == "ranking":
        rows = []
        for (name, key, variant), counts in configurations.items():
            settled = counts["wins"] + counts["losses"]
            if settled:
                rows.append({"strategy": name, "band": key, "variant": variant, **counts,
                             "settled": settled, "accuracy": counts["wins"] / settled,
                             "roi": counts["profit_cents"] / (stake_cents * settled)})
        rows.sort(key=lambda row: (-row["accuracy"], -row["settled"], -row["profit_cents"]))
        return {"ranking": rows, "configuration_count": len(configurations), "stake_cents": stake_cents}

    if capital_history:
        return {"history": history[::-1]}
    if view == "home":
        return {"history": history, "bands": BANDS, "band": band, "strategies": list(strategies)}
    if view == "consensus":
        return research_report(history[::-1], band, market, economics, _probability_metrics,
                               selection_calibration, stake_cents)

    def performance(rows):
        return economics(rows, stake_cents=stake_cents)

    extras = {}
    if view in ("results", "export"):
        stake_for = (lambda row: capital["stake_by_match"].get(row["match_id"], 0)) if capital and view == "results" else None
        page = selection_history(decisions[focused], stake_cents, dashboard, export=view == "export", stake_for=stake_for)
        if view == "export":
            return page
        extras["selection_history"] = page
    elif view == "evolution":
        extras["rounds"] = {name: round_performance(decisions[name], stake_cents, economics) for name in strategies}
    elif view == "calibration":
        extras["selection_calibration"] = selection_calibration(decisions[focused], _probability_metrics)

    def breakdown(rows, key):
        groups = defaultdict(list)
        for row in rows:
            groups[key(row)].append(row)
        return {k: performance(group) for k, group in groups.items()}

    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    upcoming = [row for row in history if dt.datetime.fromisoformat(row["kickoff"].rstrip("Z")) > now]
    if view in ("results", "upcoming") and not fixed_bots and cohort != "baseline":
        config = policy()
        future = db.query(Match).join(Competition).options(joinedload(Match.home_team), joinedload(Match.away_team),
             joinedload(Match.competition)).filter(Competition.code.in_(visible), Match.status == "scheduled",
             Match.kickoff_utc > now, Match.kickoff_utc <= now + dt.timedelta(minutes=config["open_minutes"]),
             ~Match.id.in_(db.query(StrategyCapture.match_id)))
        if date_from:
            future = future.filter(Match.kickoff_utc >= date_from)
        if date_to:
            future = future.filter(Match.kickoff_utc < date_to + dt.timedelta(days=1))
        if period in ("season", "latest_round", "round", "weekend", "last_7_days", "last_30_days"):
            future = _strategy_period_filter(db, future, visible, period, round_number)
        matches = future.all()
        live = upcoming_provisionals(db, matches, band, market, strategies, now)
        for match in matches:
            if match.id in live:
                upcoming.append({**live[match.id], "match_id": match.id,
                     "match": f"{match.home_team.canonical_name} – {match.away_team.canonical_name}",
                     "kickoff": match.kickoff_utc.isoformat() + "Z", "league": match.competition.code})
    if capital:
        for row in upcoming:
            pick = row["decisions"].get(focused)
            if not pick:
                continue
            if row["match_id"] in capital["stake_by_match"]:
                pick["capital_stake_cents"] = capital["stake_by_match"][row["match_id"]]
            elif capital.get("estimate"):
                outcome = capital["estimate"](pick, row["league"])
                pick["capital_stake_cents"] = outcome.stake_cents if outcome.decision == "selected" else None
    period_summary = None
    if period_fixtures is not None:
        stored = {match.id for _, match, _ in captures}
        missing = [match for match in period_fixtures if match.id not in stored]
        period_summary = {
            "scheduled": len(period_fixtures), "captured": len(period_fixtures) - len(missing),
            "missing": [
                {"match_id": m.id, "match": f"{m.home_team.canonical_name} – {m.away_team.canonical_name}",
                 "status": m.status, "kickoff": m.kickoff_utc.isoformat() + "Z"}
                for m in missing
            ],
        }
        if period == "weekend":
            _, friday, tuesday = _weekend_dates(now.replace(tzinfo=dt.timezone.utc))
            period_summary["from"] = friday.isoformat()
            period_summary["to"] = (tuesday - dt.timedelta(days=1)).isoformat()

    strategies_payload = {
        name: {**performance(decisions[name]), "common_quality": _probability_metrics(comparisons[name]),
               "coverage": len(decisions[name]) / len(captures) if captures else None,
               "by_scope": {group: performance([row for row in decisions[name] if row["league"] in
                                             competition_scope_codes(group)])
                            for group in ("primary", "experimental")},
               "by_league": {code: {**performance([row for row in decisions[name] if row["league"] == code]),
                                   "fixtures": count,
                                   "common_quality": _probability_metrics(quality_by_league[name, code]),
                                   "coverage": sum(row["league"] == code for row in decisions[name]) / count}
                             for code, count in fixture_counts.items()},
               "by_market": breakdown(decisions[name], lambda r: r["market"]),
               "by_odds": breakdown(decisions[name], lambda r: next(
                   (b for b in ODDS_BREAKDOWN_BANDS if in_band(r["price"], b)), "other"))}
        for name in strategies
    }
    if capital and view == "results":
        # Solo el resumen superior de la estrategia enfocada cambia de base
        # de staking -- by_scope/by_league/by_market/by_odds y las otras 7
        # estrategias siguen con el importe fijo de siempre (no son uno de
        # los puntos de contacto pedidos, ver strategy_lab-capital-method).
        strategies_payload[focused] = {
            **strategies_payload[focused],
            **economics(decisions[focused], stake_cents=stake_cents,
                        stake_for=lambda row: capital["stake_by_match"].get(row["match_id"], 0)),
        }
    return {
        **extras,
        "upcoming": upcoming, "stake_cents": stake_cents, "period_summary": period_summary,
        "mode": "prospective_shadow", "active_strategy": "existing_production", "validation": "experimental",
        "band": band, "bands": BANDS, "fixtures": len(captures), "competition_scope": scope,
        "fixtures_by_league": dict(fixture_counts), "cohort": cohort,
        "strategies": strategies_payload,
        "history": [] if dashboard else history[::-1] if history_limit is None else history[-history_limit:][::-1],
    }
