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
from backend.app.models.cross_category.rating import cup_home_advantage, global_goal_baseline, home_advantage, rate_team
from backend.app.models.cross_category.tier_offsets import fit_tier_offsets
from backend.app.models.cross_category.elo import compute_global_elo, elo_match_probabilities

# v2 (fase 2, 2026-12-01) -- elegidos por validacion temporal walk-forward
# en dos ejes separados (fold de ajuste: Copa del Rey 2025/26, nunca el
# fold de evaluacion final) -- ver `python -m backend.app.models.
# cross_category.validate`. TEAM_DAMPENING fuerte (0.2): la forma de
# liga resulto ser un predictor mucho mas ruidoso del resultado de una
# eliminatoria a partido unico que el propio desnivel de categoria
# (TIER_DAMPENING=0.5) -- hallazgo real del backtest, no un prior.
TEAM_DAMPENING = 0.2
TIER_DAMPENING = 0.5
# Las predicciones de 1X2 se promedian 50/50 con un Elo global (ver
# cross_category/elo.py), que en el backtest final resulto el mejor
# candidato individual (Brier 0.656 frente a 0.664 del Poisson+tier y
# 0.667 de la referencia uniforme) -- la mezcla fue la mas ROBUSTA en
# los dos folds evaluados, no necesariamente la mejor en ninguno de los
# dos por separado. Elo no modela goles, asi que over/btts siguen
# usando solo el Poisson.
ELO_BLEND_WEIGHT = 0.5
DOMESTIC_CODES = ("laliga", "premier_league", "bundesliga", "serie_a", "ligue_1", "liga_f",
                  "afc_champions_league", "champions_league", "segunda_division", "championship",
                  "primera_rfef_g1", "primera_rfef_g2", "segunda_rfef_g1", "segunda_rfef_g2", "segunda_rfef_g5")
MODEL_NAME = "cross_category_poisson_elo_ensemble_v2"
LOOKAHEAD = dt.timedelta(days=10)


def _get_or_create_model_version(db: Session, competition_code: str, now: dt.datetime, validation_metrics: dict) -> ModelVersion:
    today = now.date()
    existing = db.query(ModelVersion).filter(
        ModelVersion.dataset_version == f"{competition_code}:cross_category_v2",
        ModelVersion.training_end == today,
    ).order_by(ModelVersion.id.desc()).first()
    if existing:
        return existing
    version = ModelVersion(
        name=MODEL_NAME, version=now.isoformat(), market_family="goals",
        training_start=None, training_end=today,
        features=["attack_rating", "defense_rating", "tier_offset", "global_elo"],
        hyperparameters={"shrink_k": 8.0, "team_dampening": TEAM_DAMPENING, "tier_dampening": TIER_DAMPENING,
                          "elo_blend_weight": ELO_BLEND_WEIGHT},
        metrics=validation_metrics, dataset_version=f"{competition_code}:cross_category_v2",
        calibration_method=None, artifact_path=None,
        # NUNCA True: este modelo no sustituye a ningun titular, se evalua
        # en paralelo (seccion 8/10 del brief v3.1). La v1 (is_active=
        # False tambien) queda intacta para poder comparar ambas por
        # separado -- nunca se borran predicciones historicas validas.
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
    adv = cup_home_advantage(db, competition_code, now, baseline) or home_advantage(db, DOMESTIC_CODES, now)
    elo_ratings = compute_global_elo(db, (*DOMESTIC_CODES, competition_code), now)
    metrics = validation_metrics or {
        "team_dampening": TEAM_DAMPENING, "tier_dampening": TIER_DAMPENING, "elo_blend_weight": ELO_BLEND_WEIGHT,
        "tier_offsets": offsets, "tier_offsets_se": offsets_se,
        "n_obs_fit": n_obs, "tier_pairs_seen": sorted(pairs),
        "note": ("Backtest temporal (ver cross_category/validate.py), 8 temporadas de Copa del Rey: en el "
                 "fold de validacion final (n=33, nunca tocado al elegir hiperparametros) el Brier de esta "
                 "mezcla Poisson+Elo (0.656) fue el mejor de los candidatos probados, por delante del "
                 "Poisson+tier solo (0.664), la frecuencia historica por diferencia de categoria (0.657) y "
                 "la referencia uniforme (0.667) -- pero un bootstrap sobre esas n=33 observaciones da solo "
                 "P~0.57-0.65 de que esa ventaja sea real y no ruido de muestra pequenha. Tratar como el "
                 "mejor candidato disponible, NO como una ventaja ya demostrada con confianza estadistica."),
        "joint_1x2": {"reason": "experimental_best_candidate_not_statistically_confirmed"},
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
        outputs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, TEAM_DAMPENING, TIER_DAMPENING)
        by_market = {o.market: o for o in outputs}
        r_home, r_away = elo_ratings.get(match.home_team_id), elo_ratings.get(match.away_team_id)
        if r_home and r_away and {"home_win", "draw", "away_win"} <= by_market.keys():
            p_elo = dict(zip(("home_win", "draw", "away_win"), elo_match_probabilities(r_home[0], r_away[0])))
            for market in ("home_win", "draw", "away_win"):
                out = by_market[market]
                poisson_only = out.probability
                out.probability = (1 - ELO_BLEND_WEIGHT) * poisson_only + ELO_BLEND_WEIGHT * p_elo[market]
                out.explanation = {**out.explanation, "elo_home": round(r_home[0], 1), "elo_away": round(r_away[0], 1),
                                    "elo_blend_weight": ELO_BLEND_WEIGHT, "poisson_only_probability": round(poisson_only, 4)}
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
