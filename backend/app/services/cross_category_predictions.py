"""Genera predicciones EXPERIMENTALES para competiciones cruzadas entre
categorias (hoy: Copa del Rey) usando el motor de
backend/app/models/cross_category -- nunca el pipeline Dixon-Coles/ML de
las ligas (ver docstring de ese paquete).

Aislado a proposito de generate_predictions_for_competition: crea su
propia ModelVersion (is_active=False SIEMPRE -- nunca se promociona
automaticamente, seccion 10 del brief v3.1) y sus propias filas de
Prediction, sin tocar ninguna fila de ninguna otra competicion.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.db.models.modeling import ModelVersion, Prediction
from backend.app.models.cross_category.predict import predict_match_markets
from backend.app.models.cross_category.rating import global_goal_baseline, home_advantage, rate_team
from backend.app.models.cross_category.tier_offsets import fit_tier_offsets

# Elegido por validacion temporal walk-forward (fold de ajuste: Copa del
# Rey 2025/26, nunca el fold de evaluacion final) -- ver
# `python -m backend.app.models.cross_category.validate`. Sin este freno
# el modelo resulto sobreconfiado en partidos de eliminatoria a partido
# unico (mas sorpresas que una liga con el mismo hueco de categoria).
CUP_DAMPENING = 0.35
DOMESTIC_CODES = ("laliga", "premier_league", "bundesliga", "serie_a", "ligue_1", "liga_f",
                  "afc_champions_league", "champions_league", "segunda_division", "championship",
                  "primera_rfef_g1", "primera_rfef_g2", "segunda_rfef_g1", "segunda_rfef_g2", "segunda_rfef_g5")
MODEL_NAME = "cross_category_elo_poisson"
LOOKAHEAD = dt.timedelta(days=10)


def _get_or_create_model_version(db: Session, competition_code: str, now: dt.datetime, validation_metrics: dict) -> ModelVersion:
    today = now.date()
    existing = db.query(ModelVersion).filter(
        ModelVersion.dataset_version == f"{competition_code}:cross_category_v1",
        ModelVersion.training_end == today,
    ).order_by(ModelVersion.id.desc()).first()
    if existing:
        return existing
    version = ModelVersion(
        name=MODEL_NAME, version=now.isoformat(), market_family="goals",
        training_start=None, training_end=today, features=["attack_rating", "defense_rating", "tier_offset"],
        hyperparameters={"shrink_k": 8.0, "cup_dampening": CUP_DAMPENING},
        metrics=validation_metrics, dataset_version=f"{competition_code}:cross_category_v1",
        calibration_method=None, artifact_path=None,
        # NUNCA True: este modelo no sustituye a ningun titular, se evalua
        # en paralelo (seccion 8/10 del brief v3.1).
        is_active=False,
    )
    db.add(version)
    db.flush()
    return version


def generate_cross_category_predictions(db: Session, competition_code: str, now: dt.datetime | None = None,
                                          validation_metrics: dict | None = None) -> list[Prediction]:
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
    if competition is None:
        return []

    offsets, offsets_se, n_obs, pairs = fit_tier_offsets(db, competition_code, DOMESTIC_CODES, now)
    baseline = global_goal_baseline(db, DOMESTIC_CODES, now)
    adv = home_advantage(db, DOMESTIC_CODES, now)
    metrics = validation_metrics or {
        "cup_dampening": CUP_DAMPENING, "tier_offsets": offsets, "tier_offsets_se": offsets_se,
        "n_obs_fit": n_obs, "tier_pairs_seen": sorted(pairs),
        "note": ("Backtest temporal (ver cross_category/validate.py): el Brier score de este modelo "
                 "NO ha superado de forma fiable a una referencia uniforme (1/3-1/3-1/3) en el fold de "
                 "validacion final. Tratar estas probabilidades como contexto exploratorio, no como "
                 "una ventaja ya demostrada."),
        "joint_1x2": {"reason": "experimental_not_validated_beyond_uniform"},
    }
    version = _get_or_create_model_version(db, competition_code, now, metrics)

    fixtures = db.query(Match).filter(
        Match.competition_id == competition.id, Match.status == "scheduled",
        Match.kickoff_utc > now, Match.kickoff_utc <= now + LOOKAHEAD,
    ).all()

    existing_match_ids = {
        p.match_id for p in db.query(Prediction).filter(
            Prediction.model_version_id == version.id, Prediction.match_id.in_([m.id for m in fixtures]),
        )
    } if fixtures else set()

    created = []
    for match in fixtures:
        if match.id in existing_match_ids:
            continue
        rh = rate_team(db, match.home_team_id, now, baseline)
        ra = rate_team(db, match.away_team_id, now, baseline)
        outputs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, CUP_DAMPENING)
        for out in outputs:
            prob = max(min(out.probability, 0.999), 0.001)
            prediction = Prediction(
                match_id=match.id, market=out.market, line=out.line, selection=out.selection,
                model_version_id=version.id, created_at=now,
                model_probability=prob, calibrated_probability=None,
                uncertainty_low=out.uncertainty_low, uncertainty_high=out.uncertainty_high,
                fair_odds=round(1 / prob, 4),
                confidence=out.confidence, data_quality=out.data_quality,
                explanation=out.explanation, features_used={
                    "model": MODEL_NAME, "coverage_home": out.explanation["coverage_home"],
                    "coverage_away": out.explanation["coverage_away"],
                },
            )
            db.add(prediction)
            created.append(prediction)
    db.flush()
    return created
