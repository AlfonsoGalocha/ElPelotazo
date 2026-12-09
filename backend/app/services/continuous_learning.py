"""Orchestrate training and evaluate paired, frozen forecasts."""

import datetime as dt
import io
import json
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

import joblib
import numpy as np
from sqlalchemy import or_, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match, MatchOddsHistory
from backend.app.db.models.modeling import ModelVersion
from backend.app.db.models.publication import ModelComparisonCut
from backend.app.features.goals import build_match_feature_table
from backend.app.normalization.competitions import CONTINENTAL_CHAMPIONS, V3_EXPERIMENTAL_COMPETITIONS
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.prediction.opportunities import valid_probability
from backend.app.services.corner_tracking import (
    TRACKED, candidate_info, corner_probabilities, frozen_rows, summarize_corners, tracked_artifact,
)
from backend.app.services.experimental_market_research import freeze_research_rows, research_report
from backend.app.services.match_service import load_matches_dataframe
from backend.app.services.model_service import train_competition_models
from backend.app.services.prediction_service import ALL_MARKET_TO_ODDS_LOOKUP, _predict_fixture_markets
from backend.app.services.publication_service import selection_outcome

TRAIN_LOCK = 16420825
PROMOTION_LOCK = 16420826
COVERED = ("laliga", "premier_league", "bundesliga", "ligue_1", "serie_a",
           *CONTINENTAL_CHAMPIONS, "liga_f")
TERMINAL = {"finished", "cancelled"}
RESULT = ("home_win", "draw", "away_win")

# Cuanta evidencia PAREADA y SIN FUGAS (congelada antes del partido, ver
# `capture_comparisons`) hace falta para dejar que un candidato sustituya
# al modelo que de verdad sirve predicciones. Mucho mas exigente que
# `promotion_service.MIN_OUT_OF_SAMPLE_MATCHES` (20, ese umbral solo
# decide si hay "algo que mostrar" en el informe) -- esto decide una
# activacion real, exige una muestra de varias semanas, nunca una sola
# jornada de suerte.
MIN_FROZEN_PROMOTION_MATCHES = 100
# Un candidato debe seguir cumpliendo el umbral en CADA revision diaria
# durante al menos esto, de forma continuada, antes de poder coronarse --
# mismo principio que `CHALLENGE_MIN_DAYS` del Campeon-Aspirante de Centro
# de Bots (`bot_center_champion.py`): alcanzar la barra una vez nunca
# basta, tiene que sostenerse.
PROMOTION_SUSTAIN_DAYS = 7


def utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


@contextmanager
def training_slot(db):
    # Training commits versions internally, so keep the lock on a dedicated
    # connection for the entire job rather than on the writing transaction.
    engine = db.get_bind()
    if engine.dialect.name != "postgresql":
        yield True
        return
    with engine.connect() as connection:
        acquired = connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": TRAIN_LOCK}).scalar()
        connection.commit()
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": TRAIN_LOCK})
                connection.commit()


def closed_round_results(fixtures):
    groups = defaultdict(list)
    for fixture in fixtures:
        key = fixture.round_name or fixture.matchday
        if key is not None:
            groups[fixture.season_id, key].append(fixture)
    return {
        match.id for group in groups.values()
        if all(match.status in TERMINAL for match in group)
        for match in group if match.status == "finished"
        and match.home_goals is not None and match.away_goals is not None
        and min(match.home_goals, match.away_goals) >= 0
    }


def versions_for(db, competition_code, cutoff):
    versions = db.query(ModelVersion).filter(
        or_(ModelVersion.dataset_version.like(f"{competition_code}:%"),
            ModelVersion.dataset_version.like(f"learning:{competition_code}:%")),
        ModelVersion.created_at <= cutoff,
    ).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc()).all()
    active = next((version for version in versions if version.is_active is not False), None)
    candidate = next((version for version in versions if version.is_active is False
                      and version.training_end and version.training_end <= version.created_at.date()
                      and (active is None or version.created_at > active.created_at)), None)
    return active, candidate


def train_due(db, competition_codes=COVERED):
    reports = []
    with training_slot(db) as acquired:
        if not acquired:
            return [{"status": "training_already_running"}]
        for competition in db.query(Competition).filter(Competition.code.in_(competition_codes)).order_by(Competition.code):
            fixtures = db.query(Match).filter_by(competition_id=competition.id).all()
            completed = closed_round_results(fixtures)
            open_results = {
                match.id for match in fixtures if match.status == "finished"
                and (match.round_name is not None or match.matchday is not None) and match.id not in completed
            }
            if not completed:
                continue
            _, previous = versions_for(db, competition.code, utcnow())
            manifest = (previous.hyperparameters or {}).get("learning_manifest", {}) if previous else {}
            if completed <= set(manifest.get("closed_round_result_ids", [])):
                continue
            result = train_competition_models(
                db, competition.code, rolling=True, skip_unchanged=True, closed_result_ids=completed,
                open_round_result_ids=open_results,
            )
            reports.append(result)
    return reports


def _artifact(version):
    data = Path(version.artifact_path).read_bytes()
    return joblib.load(io.BytesIO(data)), sha256(data).hexdigest()


def capture_comparisons(db, *, cutoff=None, clock=utcnow):
    cutoff = cutoff or clock()
    groups = defaultdict(list)
    due = db.query(Match).join(Competition).filter(
        Competition.code.in_((*COVERED, *V3_EXPERIMENTAL_COMPETITIONS)), Match.status == "scheduled",
        Match.kickoff_utc > cutoff, Match.kickoff_utc <= cutoff + dt.timedelta(hours=1),
        ~Match.id.in_(db.query(ModelComparisonCut.match_id)),
    ).all()
    for fixture in due:
        groups[fixture.competition.code].append(fixture)
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    count = 0
    for code in sorted(groups, key=lambda code: code in V3_EXPERIMENTAL_COMPETITIONS):
        fixtures = groups[code]
        active, candidate = versions_for(db, code, cutoff)
        rolling_pair = active and candidate and active.artifact_path and candidate.artifact_path
        tracked = tracked_artifact(code, cutoff) if code in TRACKED else None
        research = code in V3_EXPERIMENTAL_COMPETITIONS and candidate and candidate.artifact_path
        if not rolling_pair and tracked is None and not research:
            continue
        target_ids = {match.id for match in fixtures}
        data = load_matches_dataframe(db, fixtures[0].competition_id)
        if data.empty:
            continue
        historical = (data["status"] == "finished") & (data["date"] < cutoff)
        data = data.loc[historical | data["match_id"].isin(target_ids)].copy()
        # Explicitly mask any score/stat fields on the target fixtures.
        factual_columns = [column for column in data if column.startswith(("home_", "away_", "observed_"))
                           and column not in ("home_team_id", "away_team_id")]
        data.loc[data["match_id"].isin(target_ids), factual_columns] = np.nan
        table = build_match_feature_table(data.sort_values(["date", "match_id"]))
        target = table[table["match_id"].isin(target_ids)]
        if target.empty:
            continue
        data_hash = sha256(data.to_json(orient="records", date_format="iso", double_precision=15).encode()).hexdigest()
        forecasts, versions = {}, []
        titular_artifact = titular_hash = None
        if active and active.artifact_path:
            titular_artifact, titular_hash = _artifact(active)
        for version in ((active, candidate) if rolling_pair else ()):
            artifact, artifact_hash = (titular_artifact, titular_hash) if version is active else _artifact(version)
            versions.append({"id": version.id, "sha256": artifact_hash})
            output = defaultdict(dict)
            for row in _predict_fixture_markets(target.copy(), artifact, {}):
                p = row.calibrated_probability if row.calibrated_probability is not None else row.model_probability
                if row.market in ALL_MARKET_TO_ODDS_LOOKUP and valid_probability(p):
                    _, line, side = ALL_MARKET_TO_ODDS_LOOKUP[row.market]
                    output[row.match_id][row.market] = {"p": float(p), "line": line, "selection": side}
            forecasts[version.id] = output
        researched = defaultdict(list)
        experimental_reference = defaultdict(dict)
        if research:
            artifact, artifact_hash = _artifact(candidate)
            for row in _predict_fixture_markets(target.copy(), artifact, {}):
                researched[row.match_id].append(row)
            versions = [{"id": candidate.id, "sha256": artifact_hash}]
            previous = db.query(ModelVersion).filter(
                ModelVersion.is_active.is_(False), ModelVersion.id != candidate.id,
                ModelVersion.created_at <= candidate.created_at, ModelVersion.artifact_path.isnot(None),
                or_(ModelVersion.dataset_version.like(f"{code}:%"), ModelVersion.dataset_version.like(f"learning:{code}:%")),
            ).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc()).first()
            if previous:
                previous_artifact, previous_hash = _artifact(previous)
                versions.append({"id": previous.id, "sha256": previous_hash})
                for row in _predict_fixture_markets(target.copy(), previous_artifact, {}):
                    p = row.calibrated_probability if row.calibrated_probability is not None else row.model_probability
                    if valid_probability(p):
                        experimental_reference[row.match_id][row.market] = float(p)
        tracking_predictions = corner_probabilities(target, tracked)
        titular_corners = corner_probabilities(target, titular_artifact) if tracked is not None else {}
        quotes = defaultdict(list)
        if tracking_predictions:
            for quote in db.query(MatchOddsHistory).filter(
                MatchOddsHistory.match_id.in_(target_ids), MatchOddsHistory.market == "corners_total",
                MatchOddsHistory.snapshot_type == "pre_match", MatchOddsHistory.recorded_at <= cutoff,
            ):
                quotes[quote.match_id].append(quote)
        if research:
            for quote in db.query(MatchOddsHistory).filter(
                MatchOddsHistory.match_id.in_(target_ids), MatchOddsHistory.snapshot_type == "pre_match",
                MatchOddsHistory.recorded_at <= cutoff,
            ):
                quotes[quote.match_id].append(quote)
        for match in fixtures:
            research_rows = freeze_research_rows(researched[match.id], quotes[match.id], cutoff) if research else []
            a, b = ([forecasts[version["id"]][match.id] for version in versions] if rolling_pair and not research else ({}, {}))
            corners = frozen_rows(tracking_predictions.get(match.id, {}), titular_corners.get(match.id, {}),
                                  quotes[match.id], cutoff) if tracked is not None else []
            common = sorted(a.keys() & b.keys())
            generated_at = clock()
            if (not common and not corners and not research_rows) or generated_at >= match.kickoff_utc:
                continue
            payload = {
                "models": versions, "input_sha256": data_hash, "data_cutoff": cutoff.isoformat() + "Z",
                "scheduled_kickoff": match.kickoff_utc.isoformat() + "Z",
                "feature_row": json.loads(target[target["match_id"] == match.id].iloc[0].to_json(
                    date_format="iso", double_precision=15,
                )),
                "round": str(match.round_name or match.matchday),
                "rows": [dict(market=market, line=a[market]["line"], selection=a[market]["selection"],
                              titular=a[market]["p"], candidate=b[market]["p"]) for market in common],
            }
            if research_rows:
                payload["experimental_research"] = research_rows
                if experimental_reference[match.id]:
                    payload["experimental_previous"] = experimental_reference[match.id]
            if corners:
                payload["corner_tracking"] = {
                    "candidate": candidate_info(code),
                    "titular": {"id": active.id, "sha256": titular_hash} if titular_hash else None,
                    "rows": corners,
                }
            result = db.execute(insert(ModelComparisonCut).values(
                match_id=match.id, captured_at=generated_at, payload=payload,
            ).on_conflict_do_nothing(index_elements=["match_id"]))
            count += max(result.rowcount, 0)
    return count


def _scores(rows):
    a = np.asarray([row[2] for row in rows])
    b = np.asarray([row[3] for row in rows])
    y = np.asarray([row[4] for row in rows])
    multiclass = a.ndim == 2

    def losses(p):
        error = (p - y) ** 2
        if multiclass:
            return error.sum(axis=1), -np.log(np.clip((p * y).sum(axis=1), 1e-12, 1))
        actual = np.where(y, p, 1 - p)
        return error, -np.log(np.clip(actual, 1e-12, 1))

    a_brier, a_log = losses(a)
    b_brier, b_log = losses(b)
    clusters = defaultdict(list)
    for index, row in enumerate(rows):
        clusters[row[0]].append(index)
    rounds = defaultdict(list)
    for match_id, indices in clusters.items():
        rounds[rows[indices[0]][1]].extend(indices)

    def interval(delta):
        if len(rounds) < 3:
            return None
        values = list(rounds.values())
        rng = np.random.default_rng(42)
        samples = [
            float(delta[np.concatenate([values[i] for i in rng.integers(len(values), size=len(values))])].mean())
            for _ in range(400)
        ]
        return np.quantile(samples, [.025, .975]).tolist()

    def calibration(p):
        p, actual = p.ravel(), y.ravel()
        return [
            {"lower": index / 10, "n": int(mask.sum()), "predicted": float(p[mask].mean()),
             "observed": float(actual[mask].mean())}
            for index in range(10)
            if (mask := np.minimum((p * 10).astype(int), 9) == index).any()
        ]

    return {
        "matches": len(clusters), "observations": len(rows), "rounds": len(rounds),
        "titular": {"brier": float(a_brier.mean()), "log_loss": float(a_log.mean()), "calibration": calibration(a)},
        "candidate": {"brier": float(b_brier.mean()), "log_loss": float(b_log.mean()), "calibration": calibration(b)},
        "delta": {"brier": float((b_brier - a_brier).mean()), "log_loss": float((b_log - a_log).mean()),
                  "brier_interval": interval(b_brier - a_brier), "log_loss_interval": interval(b_log - a_log)},
    }


def _frozen_observations(db, cutoff):
    """Pareja, partido a partido y mercado a mercado, lo que predijo cada
    `ModelVersion` ANTES del pitido inicial (`ModelComparisonCut`, escrito
    por `capture_comparisons`) con lo que de verdad paso. Nunca recalcula
    features con el estado actual de la base de datos -- por eso esta
    evidencia (a diferencia de `promotion_service.evaluate_and_promote`)
    si puede sustentar una activacion real, ver `promote_from_frozen_evidence`."""
    observations = defaultdict(lambda: defaultdict(list))
    corner_cuts = defaultdict(list)
    experimental_cuts = defaultdict(list)
    experimental_pairs = defaultdict(lambda: defaultdict(list))
    for cut, match, corners in db.query(ModelComparisonCut, Match, observed_corner_total()).join(
        Match, Match.id == ModelComparisonCut.match_id,
    ).filter(ModelComparisonCut.captured_at <= cutoff, ModelComparisonCut.captured_at < Match.kickoff_utc):
        payload = cut.payload
        key = tuple(model["id"] for model in payload["models"])
        if match.status == "finished" and corners is None and match.statistics:
            home, away = match.statistics.home_corners, match.statistics.away_corners
            if home is not None and away is not None and min(home, away) >= 0:
                corners = home + away
        if "experimental_research" in payload:
            experimental_cuts[match.competition_id].append((payload, match, corners))
            if len(key) == 2 and match.status == "finished" and match.home_goals is not None and match.away_goals is not None:
                previous = payload.get("experimental_previous", {})
                for row in payload["experimental_research"]:
                    market = row["market"]
                    outcome = selection_outcome(market, match.home_goals, match.away_goals, corners)
                    p = row["probabilities"]["corregida"]
                    if p is None:
                        p = row["probabilities"]["original"]
                    if outcome is not None and market in previous:
                        experimental_pairs[match.competition_id][(*key, market)].append((
                            match.id, (match.season_id, payload["round"]), previous[market], p, outcome,
                        ))
            continue
        if tracking := payload.get("corner_tracking"):
            settled_corners = corners if match.status == "finished" and match.kickoff_utc <= cutoff else None
            corner_cuts[tracking["candidate"]["sha256"]].append((tracking["rows"], settled_corners))
        if not key or match.status != "finished" or match.kickoff_utc > cutoff:
            continue
        markets = {row["market"]: row for row in payload["rows"]}
        if match.home_goals is None or match.away_goals is None:
            continue
        outcome = "home_win" if match.home_goals > match.away_goals else (
            "away_win" if match.away_goals > match.home_goals else "draw"
        )
        round_id = (match.season_id, payload["round"])
        if all(market in markets for market in RESULT):
            sides = [[markets[market][model] for market in RESULT] for model in ("titular", "candidate")]
            if all(abs(sum(side) - 1) < 1e-6 for side in sides):
                observations[key]["1x2"].append((match.id, round_id, *sides, [m == outcome for m in RESULT]))
        for market, row in markets.items():
            if market in RESULT:
                continue
            actual = selection_outcome(market, match.home_goals, match.away_goals, corners)
            if actual is not None:
                observations[key][market].append((match.id, round_id, row["titular"], row["candidate"], actual))
    return observations, corner_cuts, experimental_cuts, experimental_pairs


def comparison_report(db, *, as_of=None):
    from backend.app.services.promotion_service import MIN_OUT_OF_SAMPLE_MATCHES

    cutoff = as_of or utcnow()
    observations, corner_cuts, experimental_cuts, experimental_pairs = _frozen_observations(db, cutoff)

    def info(version):
        if version is None:
            return None
        manifest = (version.hyperparameters or {}).get("learning_manifest", {})
        ids = manifest.get("new_base_fit_match_ids")
        last_id = (manifest.get("base_fit_match_ids") or [None])[-1]
        last_match = db.get(Match, last_id) if last_id is not None else None
        status = "unverified_historical_availability" if manifest else "legacy_manifest_unverified"
        if version.training_end and version.training_end > version.created_at.date():
            status = "inconsistent_training_cutoff"
        return {"id": version.id, "trained_at": version.created_at.isoformat() + "Z",
                "last_round": (last_match.round_name or str(last_match.matchday)) if last_match else None,
                "new_fit_matches": len(ids) if ids is not None else None,
                "dataset_sha256": manifest.get("dataset_sha256"),
                "certification": status}

    output = []
    for competition in db.query(Competition).filter(Competition.code.in_((*COVERED, *V3_EXPERIMENTAL_COMPETITIONS))).order_by(Competition.name):
        active, candidate = versions_for(db, competition.code, cutoff)
        metrics = {}
        if active and candidate:
            metrics = {k: _scores(rows) for k, rows in observations[active.id, candidate.id].items() if rows}
        paired = max((metric["matches"] for metric in metrics.values()), default=0)
        history = db.query(ModelVersion).filter(
            or_(ModelVersion.dataset_version.like(f"{competition.code}:%"),
                ModelVersion.dataset_version.like(f"learning:{competition.code}:%")),
            ModelVersion.created_at <= cutoff,
        ).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc()).limit(5)
        entry = {
            "competition": competition.code, "name": competition.name,
            "titular": info(active), "candidate": info(candidate), "metrics": metrics,
            "comparison_status": "no_titular" if not active else (
                "insufficient_sample" if paired < MIN_OUT_OF_SAMPLE_MATCHES else "paired_evidence_available"
            ),
            "promotion_status": _promotion_status(candidate, metrics),
            "history": [{"id": row.id, "created_at": row.created_at.isoformat() + "Z",
                         "state": "in_service" if active and row.id == active.id else
                         "inactive" if row.is_active is False else "legacy"}
                        for row in history],
        }
        if competition.code in V3_EXPERIMENTAL_COMPETITIONS:
            entry["experimental_research"] = research_report(experimental_cuts[competition.id])
            entry["experimental_capture_count"] = len(experimental_cuts[competition.id])
            versions_observed = defaultdict(list)
            for observation in experimental_cuts[competition.id]:
                versions_observed[observation[0]["models"][0]["id"]].append(observation)
            entry["experimental_version_pairs"] = [
                {"candidate_id": current, "reference_id": previous, "market": market, "scores": _scores(rows)}
                for (current, previous, market), rows in experimental_pairs[competition.id].items()
            ]
            entry["experimental_by_version"] = {
                version_id: research_report(cuts) for version_id, cuts in versions_observed.items()
            }
        if competition.code in TRACKED:
            pinned = candidate_info(competition.code)
            entry["corner_tracking"] = dict(candidate=pinned, **summarize_corners(corner_cuts[pinned["sha256"]]))
        output.append(entry)
    return output


def _qualifies(metrics):
    """Puerta de calidad para una activacion real. El mercado `1x2` (el
    unico que toda competicion tiene siempre) debe mostrar una mejora
    ESTADISTICAMENTE real (intervalo de confianza de la diferencia de
    Brier por debajo de cero entero, nunca solo la media) sobre una
    muestra pareada grande (`MIN_FROZEN_PROMOTION_MATCHES`). Ningun OTRO
    mercado puede mostrar una regresion igual de real -- nunca cambiar un
    1x2 mejor por un cordners/btts peor."""
    primary = metrics.get("1x2")
    if not primary or primary["matches"] < MIN_FROZEN_PROMOTION_MATCHES:
        return False, "insufficient_frozen_sample"
    interval = primary["delta"]["brier_interval"]
    if not interval or interval[1] >= 0:
        return False, "no_significant_improvement"
    for market, metric in metrics.items():
        if market == "1x2":
            continue
        regression_interval = metric["delta"]["brier_interval"]
        if regression_interval and regression_interval[0] > 0:
            return False, f"regression_on_{market}"
    return True, None


def _promotion_status(candidate, metrics):
    if candidate is None:
        return "no_candidate"
    tracking = (candidate.hyperparameters or {}).get("frozen_promotion") or {}
    if tracking.get("status") == "promoted":
        return "promoted"
    qualifies, reason = _qualifies(metrics)
    if not qualifies:
        return f"not_qualified:{reason}"
    sustained = tracking.get("sustained_days", 0)
    return f"qualifying:{sustained}/{PROMOTION_SUSTAIN_DAYS}_days"


def promote_from_frozen_evidence(db, *, now=None, competition_codes=COVERED):
    """Trabajo diario: la UNICA via por la que un candidato reentrenado
    puede llegar a sustituir al modelo que de verdad sirve predicciones
    (`learning-train`/`train_due` solo crea candidatos inactivos, nunca
    activa nada). Usa EXCLUSIVAMENTE la evidencia congelada sin fugas de
    `_frozen_observations` (capturada ANTES del pitido inicial) -- nunca
    la comparacion "replay" de `promotion_service.evaluate_and_promote`,
    que recalcula features con el estado ACTUAL de la base de datos y
    puede filtrar informacion que el sistema solo supo despues (ver el
    docstring de ese modulo).

    Peticion real del usuario: "quiero que el modelo aprenda... necesito
    un modelo que este aprendiendo cada dia" -- sin renunciar a la otra
    peticion real detras de `ModelVersion.is_active` (ver su comentario en
    `db/models/modeling.py`): "no quiero reentrenamientos automaticos que
    puedan empeorar el sistema sin validacion". Ambas se cumplen aqui: los
    candidatos se reentrenan sin parar, pero solo sustituyen al titular
    tras sostener una mejora real, sin fugas y significativa durante
    `PROMOTION_SUSTAIN_DAYS` dias seguidos -- igual que el Campeon-Aspirante
    de Centro de Bots nunca corona por una sola jornada.
    """
    now = now or utcnow()
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PROMOTION_LOCK})
    observations, *_ = _frozen_observations(db, now)
    reports = []
    for code in competition_codes:
        active, candidate = versions_for(db, code, now)
        if not active or not candidate or not candidate.artifact_path:
            continue
        metrics = {k: _scores(rows) for k, rows in observations[active.id, candidate.id].items() if rows}
        qualifies, reason = _qualifies(metrics)
        tracking = (candidate.hyperparameters or {}).get("frozen_promotion") or {}
        if not qualifies:
            if tracking.get("status") == "qualifying":
                candidate.hyperparameters = {
                    **(candidate.hyperparameters or {}),
                    "frozen_promotion": {"status": "not_qualified", "reason": reason, "checked_at": now.isoformat()},
                }
                db.flush()
            reports.append({"competition": code, "promoted": False, "reason": reason})
            continue
        first_qualified_at = tracking.get("first_qualified_at")
        first_qualified = dt.datetime.fromisoformat(first_qualified_at) if first_qualified_at else now
        sustained_days = (now - first_qualified).days
        if sustained_days < PROMOTION_SUSTAIN_DAYS:
            candidate.hyperparameters = {
                **(candidate.hyperparameters or {}),
                "frozen_promotion": {"status": "qualifying", "first_qualified_at": first_qualified.isoformat(),
                                     "sustained_days": sustained_days, "checked_at": now.isoformat()},
            }
            db.flush()
            reports.append({"competition": code, "promoted": False, "reason": "qualifying",
                            "sustained_days": sustained_days, "required_days": PROMOTION_SUSTAIN_DAYS})
            continue
        active.is_active = False
        candidate.is_active = True
        candidate.hyperparameters = {
            **(candidate.hyperparameters or {}),
            "frozen_promotion": {"status": "promoted", "promoted_at": now.isoformat(), "sustained_days": sustained_days,
                                 "previous_model_version_id": active.id,
                                 "matched_fixtures_1x2": metrics["1x2"]["matches"]},
        }
        db.flush()
        reports.append({"competition": code, "promoted": True, "previous_model_version_id": active.id,
                        "new_model_version_id": candidate.id, "sustained_days": sustained_days})
    return reports
