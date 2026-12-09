"""Append-only calibration experiment using Strategy Lab's frozen inputs."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
from pathlib import Path
import re

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert

from backend.app.calibration_shadow.coherence import bernoulli, family, project
from backend.app.calibration_shadow.estimators import METHODS, apply, apply_partial, fit
from backend.app.calibration_shadow.protocol import LEGACY_UNVERIFIED, MIN_EVALUATION_MATCHES, at, day, digest, metrics, train_and_evaluate
from backend.app.db.models import Match, Prediction, PredictionResult
from backend.app.db.models.calibration_shadow import CalibrationArtifact, CalibrationCut
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.services.publication_service import selection_outcome

CONTROLS = ("original", "corrected", "market")
FORECASTS = (*CONTROLS, "coherence_only", *METHODS)
SCOPES = ("all", "no_corners", "corners_only")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def stamp(timestamp):
    return timestamp.isoformat() + "Z"


def model_key(prediction):
    features = getattr(prediction, "features_used", None) or {}
    sha = features.get("model_artifact_sha256")
    batch = getattr(prediction, "feature_set_version", None)
    if isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha) and batch:
        return prediction.model_version_id, sha, str(batch)
    return None


def scope_candidates(candidates, scope):
    return [row for row in candidates if scope == "all" or
            row["market"].startswith("corners") == (scope == "corners_only")]


def capture(db, match, cutoff, recorded, predictions, corrected, candidates, config, previous, active):
    from backend.app.services.prematch import _pick, evaluate
    from backend.app.services.strategy_shadow import candidate_score

    if recorded >= match.kickoff_utc:
        return {}
    competition = match.competition.code
    registry = {}
    groups = defaultdict(dict)
    forecasts = {}
    eligible = {market: p for market, p in predictions.items()
                if p.created_at <= cutoff and bernoulli(market) and 0 <= p.model_probability <= 1}
    for market, p in eligible.items():
        key = model_key(p)
        corrected_p, source = corrected.get(market, (None, None))
        forecasts[market] = dict(prediction_id=p.id, base_version_id=p.model_version_id,
                                 prediction_at=stamp(p.created_at), provenance=key,
                                 corrected_source=source, values={"original": p.model_probability})
        if corrected_p is not None and 0 <= corrected_p <= 1:
            forecasts[market]["values"]["corrected"] = corrected_p
        if key and p.model_version.created_at <= p.created_at:
            groups[key][market] = p.model_probability

    for (version, sha, batch), raw in groups.items():
        projection = project(raw)
        for market, probability in projection.items():
            forecasts[market]["values"]["coherence_only"] = probability
        if version in LEGACY_UNVERIFIED:
            continue
        if (version, sha) not in registry:
            registry[version, sha] = db.scalars(select(CalibrationArtifact).where(
                CalibrationArtifact.base_version_id == version, CalibrationArtifact.base_hash == sha,
                CalibrationArtifact.competition == competition, CalibrationArtifact.trained_at <= cutoff
            ).order_by(CalibrationArtifact.trained_at.desc(), CalibrationArtifact.artifact_hash).limit(1)).first()
        artifact = registry[version, sha]
        if artifact is None or at(artifact.payload["latest_result"]) >= cutoff:
            continue
        params = artifact.payload["parameters"]
        for method in METHODS:
            if method == "partial":
                projected, fitted = {}, set()
                for group, choice in artifact.payload["partial"].items():
                    try:
                        subset = {market: p for market, p in raw.items() if family(market) == group}
                        if not subset:
                            continue
                        blend, used = apply_partial(subset, choice["method"], params[choice["method"]], choice["alpha"])
                    except ValueError:
                        continue
                    projected.update(blend)
                    fitted.update(used)
            else:
                projected, fitted = apply(raw, method, params[method])
            for market in fitted & projected.keys():
                forecasts[market]["values"][method] = projected[market]
                forecasts[market]["artifact_hash"] = artifact.artifact_hash

    frozen = []
    for row in candidates:
        market = row["market"]
        if market not in forecasts:
            continue
        record = {**row, "probabilities": dict(row["probabilities"]), "scores": dict(row["scores"])}
        quality = row["research_quality"]
        for method, probability in forecasts[market]["values"].items():
            if method in CONTROLS:
                continue
            record["probabilities"][method] = probability
            record["scores"][method] = candidate_score(
                probability, row["price"], quality["data_quality"], quality["confidence"],
                quality["uncertainty_low"], quality["uncertainty_high"],
                quality["quote_confirmation_age_minutes"], config["confirmation_minutes"])
        if row.get("reference") and row["reference"].get("probability") is not None:
            forecasts[market].setdefault("market_reference", row["reference"]["probability"])
        frozen.append(record)

    for row in frozen:
        for method in METHODS:
            row["probabilities"].setdefault(method, row["probabilities"]["original"])
            row["scores"].setdefault(method, row["scores"]["original"])
    states = evaluate(frozen, previous, cutoff, config, strategies=("coherence_only", *METHODS))
    if active is None:
        return states

    decisions = {}
    for key, state in states.items():
        method, band, scope = key.split(":")
        decisions[f"{scope.replace('only_corners', 'corners_only')}:{band}:{method}"] = _pick(state, frozen)
    for key, pick in active["cohort_decisions"].items():
        method, band, scope = key.split(":")
        if method in ("original", "corregida"):
            label = "corrected" if method == "corregida" else method
            decisions[f"{scope.replace('only_corners', 'corners_only')}:{band}:{label}"] = pick
    decisions = {key: ({field: pick[field] for field in ("market", "quote_id", "price", "probability",
                                                        "score", "corrected_model_version_id")} if pick else None)
                 for key, pick in decisions.items()}
    for record in forecasts.values():
        reference = record.pop("market_reference", None)
        if reference is not None:
            record["values"]["market"] = reference
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as cut_insert
    else:
        cut_insert = insert
    db.execute(cut_insert(CalibrationCut).values(match_id=match.id, captured_at=recorded, payload=dict(
        competition=competition, kickoff=stamp(match.kickoff_utc), forecasts=forecasts, decisions=decisions,
        candidates=frozen, minimum=config["minimum"], max_age_minutes=config["confirmation_minutes"],
        evaluated_at=stamp(cutoff), policy_version=config["version"]
    )).on_conflict_do_nothing(index_elements=["match_id"]))
    return states


def settlement_query(as_of):
    return (select(Prediction, PredictionResult, Match, observed_corner_total())
            .join(PredictionResult, PredictionResult.prediction_id == Prediction.id)
            .join(Match, Match.id == Prediction.match_id)
            .where(Match.status == "finished", Prediction.created_at < Match.kickoff_utc,
                   PredictionResult.settled_at > Match.kickoff_utc, PredictionResult.settled_at <= as_of,
                   or_(PredictionResult.settlement_status.is_(None), PredictionResult.settlement_status.in_(("won", "lost")))))


def verified_outcome(prediction, result, match, corners):
    if not bernoulli(prediction.market):
        return None
    if corners is None:
        stats = match.statistics
        if stats and stats.home_corners is not None and stats.away_corners is not None and min(stats.home_corners, stats.away_corners) >= 0:
            corners = stats.home_corners + stats.away_corners
    outcome = selection_outcome(prediction.market, match.home_goals, match.away_goals, corners)
    return int(outcome) if outcome is not None and bool(outcome) == result.outcome else None


@lru_cache(maxsize=256)
def file_hash(filename):
    if filename and Path(filename).is_file():
        with open(filename, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    return None


def experimental_fit(rows):
    """Freeze a prospectively testable artifact when a historical holdout is impossible."""
    params = fit(rows)
    if not any(params.values()):
        return None
    return dict(revision="calibration-shadow-v1", parameters=params, partial={}, final={}, walk_forward=[],
                test_match_ids=[], validation_match_ids=[], fit_match_ids=sorted({r["match_id"] for r in rows}),
                eligible_prediction_ids={"fit": sorted(r["prediction_id"] for r in rows)},
                fit_first_prediction=min(r["predicted_at"] for r in rows),
                fit_last_prediction=max(r["predicted_at"] for r in rows),
                fit_latest_result=max(r["settled_at"] for r in rows), latest_result=max(r["settled_at"] for r in rows),
                market_families={group: sorted({r["market"] for r in rows if family(r["market"]) == group})
                                 for group in {family(r["market"]) for r in rows}})


def sufficient_new_settlements(previous_payload, rows):
    """Only worth reajusting a (version, competition, hash) group once enough
    NEW settlements arrived since the artifact already covering it -- without
    this, the scheduler would redo the same fit every cycle on an unchanged
    sample and append a near-duplicate artifact each time."""
    if previous_payload is None:
        return True
    previous_latest = at(previous_payload["latest_result"])
    new_matches = {r["match_id"] for r in rows if at(r["settled_at"]) > previous_latest}
    return len(new_matches) >= MIN_EVALUATION_MATCHES


def train(db, as_of):
    groups = defaultdict(list)
    exclusions = Counter()
    seen = set()
    for p, result, match, corners in db.execute(settlement_query(as_of).order_by(Prediction.created_at.desc(), Prediction.id.desc())):
        version = p.model_version
        key = model_key(p)
        if version.id in LEGACY_UNVERIFIED:
            exclusions[f"legacy_{version.id}"] += 1
            continue
        if not key or file_hash(version.artifact_path) != key[1]:
            exclusions["unverified_base_hash"] += 1
            continue
        if not version.training_end or version.training_end >= version.created_at.date() or version.created_at > p.created_at:
            exclusions["unverified_base_dates"] += 1
            continue
        y = verified_outcome(p, result, match, corners)
        if y is None or not 0 <= p.model_probability <= 1:
            exclusions["unsupported_or_unverified_outcome"] += 1
            continue
        bucket = version.id, match.competition.code, key[1]
        unique = bucket, match.id, p.market
        if unique in seen:
            continue
        seen.add(unique)
        groups[bucket].append(dict(match_id=match.id, prediction_id=p.id, market=p.market, p=p.model_probability,
                                  y=y, kickoff=stamp(match.kickoff_utc), predicted_at=stamp(p.created_at),
                                  prediction_batch=key[2], settled_at=stamp(result.settled_at), day=day(match.kickoff_utc)))
    artifacts = []
    candidates = []
    skipped = []
    for (version, competition, base_hash), rows in sorted(groups.items()):
        candidates.append(dict(version=version, competition=competition, matches=len({r["match_id"] for r in rows}), rows=len(rows)))
        previous = db.scalars(select(CalibrationArtifact).where(
            CalibrationArtifact.base_version_id == version, CalibrationArtifact.base_hash == base_hash,
            CalibrationArtifact.competition == competition,
        ).order_by(CalibrationArtifact.trained_at.desc()).limit(1)).first()
        if not sufficient_new_settlements(previous.payload if previous else None, rows):
            exclusions["awaiting_new_settlements"] += 1
            skipped.append(dict(version=version, competition=competition, base_hash=base_hash))
            continue
        report = train_and_evaluate(rows, as_of)
        certified_protocol = report is not None
        if not certified_protocol:
            exclusions["insufficient_temporal_blocks"] += 1
            report = experimental_fit(rows)
        if report is None:
            continue
        report["evaluation_status"] = ("historical_holdout" if certified_protocol else "awaiting_prospective_holdout")
        created = utcnow()
        report.update(base_version=version, base_hash=base_hash, competition=competition,
                      trained_at=stamp(created), data_as_of=stamp(as_of))
        sha = digest(report)
        db.add(CalibrationArtifact(artifact_hash=sha, base_version_id=version, base_hash=base_hash,
                                   competition=competition, trained_at=created, payload=report))
        artifacts.append(dict(hash=sha, **report))
    return dict(artifacts=artifacts, exclusions=dict(exclusions), scopes=candidates, skipped=skipped, as_of=stamp(as_of))


def economics(pairs, method):
    result = Counter(selected=0, settled=0, won=0, appeared=0, disappeared=0, changed=0)
    profit = 0.
    for decisions, outcomes in pairs:
        pick, original = decisions.get(method), decisions.get("original")
        if pick:
            result["selected"] += 1
            outcome = outcomes.get(pick["market"])
            if outcome:
                result["settled"] += 1
                result["won"] += outcome[0]
                profit += pick["price"] - 1 if outcome[0] else -1
        if pick and not original:
            result["appeared"] += 1
        elif original and not pick:
            result["disappeared"] += 1
        elif pick and original and pick["market"] != original["market"]:
            result["changed"] += 1
    return dict(result, hits=result["won"], misses=result["settled"] - result["won"],
                virtual_profit=profit, roi=profit/result["settled"] if result["settled"] else None)


def metric_row(method, competition, market, pairs):
    candidate = metrics([row for row, _ in pairs])
    original = metrics([base for _, base in pairs])
    return dict(method=method, competition=competition, market=market, candidate=candidate, original=original,
                brier_delta=candidate["brier"] - original["brier"], log_loss_delta=candidate["log_loss"] - original["log_loss"],
                insufficient_sample=candidate["matches"] < MIN_EVALUATION_MATCHES)


def evolution(pairs):
    """Cumulative Brier (candidate vs Original) day by day, over the exact
    same frozen predictions/versions/capture instants already paired for
    `metric_row` -- nunca una muestra distinta."""
    by_day = {}
    candidate_sq, original_sq = 0., 0.
    for n, (row, base) in enumerate(sorted(pairs, key=lambda pair: pair[0]["day"]), start=1):
        candidate_sq += (row["forecast"] - row["y"]) ** 2
        original_sq += (base["forecast"] - row["y"]) ** 2
        by_day[row["day"]] = (n, candidate_sq / n, original_sq / n)
    return [dict(day=d, n=v[0], brier=v[1], original_brier=v[2]) for d, v in sorted(by_day.items())]


def report(db, as_of, limit=None, scope="all", band="principal", competition=None):
    cuts = [(cut, match) for cut, match in db.execute(
        select(CalibrationCut, Match).join(Match, Match.id == CalibrationCut.match_id)
        .where(CalibrationCut.captured_at <= as_of, CalibrationCut.captured_at < Match.kickoff_utc)
        .order_by(CalibrationCut.captured_at, CalibrationCut.match_id))
        if not competition or cut.payload["competition"] == competition]
    outcomes = defaultdict(dict)
    forecast_metrics = defaultdict(list)
    economics_pairs = []
    by_id = {cut.match_id: cut for cut, _ in cuts}
    if by_id:
        for p, result, match, corners in db.execute(settlement_query(as_of).where(
            Prediction.match_id.in_(by_id)).order_by(PredictionResult.settled_at, Prediction.id)):
            cut = by_id[match.id]
            if p.market not in cut.payload["forecasts"] or p.created_at > cut.captured_at:
                continue
            if (outcome := verified_outcome(p, result, match, corners)) is not None:
                outcomes[match.id].setdefault(p.market, (outcome, result.settled_at))
    settled_ids = sorted(outcomes, key=lambda match_id: (min(x[1] for x in outcomes[match_id].values()), match_id))
    selected = set(settled_ids[:limit]) if limit else None
    for cut, match in cuts:
        if selected is not None and cut.match_id not in selected:
            continue
        observed = outcomes.get(cut.match_id, {})
        prefix = f"{scope}:{band}:"
        picks = {key.removeprefix(prefix):pick for key,pick in cut.payload["decisions"].items() if key.startswith(prefix)}
        economics_pairs.append((picks, observed))
        for market, record in cut.payload["forecasts"].items():
            if market not in observed or not scope_candidates([{"market": market}], scope):
                continue
            values = record["values"]
            for method, p in values.items():
                row = dict(match_id=match.id, day=day(match.kickoff_utc), y=observed[market][0], forecast=p)
                for key in ((method,"all","all"), (method,cut.payload["competition"],market), (method,"family",family(market))):
                    forecast_metrics[key].append((row, dict(row, forecast=values["original"])))
    artifact_rows = list(db.execute(select(
        CalibrationArtifact.artifact_hash, CalibrationArtifact.competition, CalibrationArtifact.base_version_id,
        CalibrationArtifact.trained_at, CalibrationArtifact.payload)))
    artifacts = [dict(hash=h, competition=c, base_version_id=v, trained_at=stamp(t),
                      evaluation_status=payload.get("evaluation_status")) for h, c, v, t, payload in artifact_rows]
    return dict(as_of=stamp(as_of), captured=len(cuts), settled_matches=len(settled_ids),
                evaluated_matches=len(selected) if selected is not None else len(settled_ids),
                first_capture=stamp(cuts[0][0].captured_at) if cuts else None,
                last_capture=stamp(cuts[-1][0].captured_at) if cuts else None,
                competitions=sorted({cut.payload["competition"] for cut, _ in cuts}),
                metrics=[metric_row(m, c, k, pairs) for (m,c,k),pairs in sorted(forecast_metrics.items())],
                evolution={m: evolution(forecast_metrics.get((m,"all","all"), [])) for m in FORECASTS if m != "market"},
                selection={m:economics(economics_pairs,m) for m in FORECASTS if m != "market"},
                artifacts=artifacts, last_trained_at=stamp(max(t for *_, t, _ in artifact_rows)) if artifact_rows else None,
                reconstructed_artifacts=sum(1 for a in artifacts if a["evaluation_status"] == "historical_holdout"),
                prospective_only_artifacts=sum(1 for a in artifacts if a["evaluation_status"] == "awaiting_prospective_holdout"))
