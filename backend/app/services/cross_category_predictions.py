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
from backend.app.models.cross_category.predict import MarketOutput, predict_match_markets
from backend.app.models.cross_category.rating import cup_home_advantage, global_goal_baseline, home_advantage, rate_team
from backend.app.models.cross_category.tier_offsets import fit_tier_offsets
from backend.app.models.cross_category.elo import compute_global_elo, elo_match_probabilities
from backend.app.models.cross_category.advancement import historical_tiebreak_home_rate, predict_advancement

COPA_DEL_REY_DOMESTIC = ("laliga", "premier_league", "bundesliga", "serie_a", "ligue_1", "liga_f",
                         "afc_champions_league", "champions_league", "segunda_division", "championship",
                         "primera_rfef_g1", "primera_rfef_g2", "segunda_rfef_g1", "segunda_rfef_g2", "segunda_rfef_g5")
AFC_DOMESTIC = ("saudi_pro_league", "uae_pro_league", "qatar_stars_league", "japan_j1_league",
                "korea_k_league_1", "china_super_league", "thailand_league_1", "uzbekistan_super_league",
                "iran_persian_gulf_pro_league", "australia_a_league", "vietnam_v_league_1",
                "malaysia_super_league", "jordan_pro_league", "iraq_premier_league")

# Hiperparametros por cup, elegidos cada uno por su propia validacion
# temporal walk-forward (nunca con el fold final, ver `python -m
# backend.app.models.cross_category.validate`/`validate_afc`) -- misma
# arquitectura reutilizada en los dos casos (seccion 5 fase 3: "evita
# crear arquitecturas completamente independientes"), solo los numeros
# del freno y el universo de ligas domesticas cambian.
CUP_CONFIG = {
    "copa_del_rey": {
        "domestic_codes": COPA_DEL_REY_DOMESTIC, "team_dampening": 0.2, "tier_dampening": 0.5,
        "elo_blend_weight": 0.5,
        "note": ("Backtest temporal (ver cross_category/validate.py), 8 temporadas de Copa del Rey: en el "
                 "fold de validacion final (n=33, nunca tocado al elegir hiperparametros) el Brier de esta "
                 "mezcla Poisson+Elo (0.656) fue el mejor de los candidatos probados, por delante del "
                 "Poisson+tier solo (0.664), la frecuencia historica por diferencia de categoria (0.657) y "
                 "la referencia uniforme (0.667) -- pero un bootstrap sobre esas n=33 observaciones da solo "
                 "P~0.57-0.65 de que esa ventaja sea real y no ruido de muestra pequenha. El partial pooling "
                 "jerarquico simple (sin el puente de desnivel por regresion) resulto PEOR que la uniforme "
                 "(0.670) en este fold -- no sustituye al desnivel estimado explicitamente. Tratar como el "
                 "mejor candidato disponible, NO como una ventaja ya demostrada con confianza estadistica."),
    },
    "afc_champions_league": {
        "domestic_codes": AFC_DOMESTIC, "team_dampening": 0.35, "tier_dampening": 0.7,
        "elo_blend_weight": 0.5,
        "note": ("Backtest temporal (ver cross_category/validate_afc.py), 3 folds (temporadas 2024/25 "
                 "ajuste, 2025/26 y 2026/27 validacion, nunca tocadas al elegir hiperparametros): Brier "
                 "0.609-0.662 frente a 0.667 de la uniforme en los folds de validacion (bate claramente a "
                 "la uniforme en el fold mas reciente). El modelo TITULAR de AFC no tiene ninguna prediccion "
                 "historica sobre partidos ya jugados (solo 304, todas de partidos aun programados) -- no es "
                 "posible un backtest historico 'mismos partidos' contra el, ver validate_afc.py para la "
                 "comparacion EN VIVO (no puntuable) sobre los partidos de hoy. Candidato EXPERIMENTAL, nunca "
                 "sustituye al modelo activo."),
    },
}
MODEL_NAME = "cross_category_poisson_elo_ensemble_v2"
LOOKAHEAD = dt.timedelta(days=10)


def _get_or_create_model_version(db: Session, competition_code: str, now: dt.datetime, validation_metrics: dict,
                                  team_dampening: float, tier_dampening: float, elo_blend_weight: float) -> ModelVersion:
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
        hyperparameters={"shrink_k": 8.0, "team_dampening": team_dampening, "tier_dampening": tier_dampening,
                          "elo_blend_weight": elo_blend_weight},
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
    config = CUP_CONFIG.get(competition_code)
    if competition is None or config is None:
        return []
    domestic_codes = config["domestic_codes"]
    team_dampening, tier_dampening, elo_blend_weight = config["team_dampening"], config["tier_dampening"], config["elo_blend_weight"]

    offsets, offsets_se, n_obs, pairs = fit_tier_offsets(db, competition_code, domestic_codes, now)
    baseline = global_goal_baseline(db, domestic_codes, now)
    adv = cup_home_advantage(db, competition_code, now, baseline) or home_advantage(db, domestic_codes, now)
    elo_ratings = compute_global_elo(db, (*domestic_codes, competition_code), now)
    tiebreak_home_rate, tiebreak_n = historical_tiebreak_home_rate(db, competition_code, now)
    metrics = validation_metrics or {
        "team_dampening": team_dampening, "tier_dampening": tier_dampening, "elo_blend_weight": elo_blend_weight,
        "tier_offsets": offsets, "tier_offsets_se": offsets_se,
        "n_obs_fit": n_obs, "tier_pairs_seen": sorted(pairs),
        "tiebreak_home_rate": tiebreak_home_rate, "tiebreak_n_obs": tiebreak_n,
        "note": config["note"],
        "joint_1x2": {"reason": "experimental_best_candidate_not_statistically_confirmed"},
    }
    version = _get_or_create_model_version(db, competition_code, now, metrics, team_dampening, tier_dampening, elo_blend_weight)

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
        outputs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, team_dampening, tier_dampening)
        by_market = {o.market: o for o in outputs}
        r_home, r_away = elo_ratings.get(match.home_team_id), elo_ratings.get(match.away_team_id)
        if r_home and r_away and {"home_win", "draw", "away_win"} <= by_market.keys():
            p_elo = dict(zip(("home_win", "draw", "away_win"), elo_match_probabilities(r_home[0], r_away[0])))
            for market in ("home_win", "draw", "away_win"):
                out = by_market[market]
                poisson_only = out.probability
                out.probability = (1 - elo_blend_weight) * poisson_only + elo_blend_weight * p_elo[market]
                out.explanation = {**out.explanation, "elo_home": round(r_home[0], 1), "elo_away": round(r_away[0], 1),
                                    "elo_blend_weight": elo_blend_weight, "poisson_only_probability": round(poisson_only, 4)}
        # Mercado "quien pasa de ronda" (fase 3, seccion 4) -- SEPARADO
        # del 1X2: combina el 1X2 ya calculado (con Elo mezclado si
        # aplica) con la tasa real de desempate de esta cup, nunca
        # mezclado con home_win/draw/away_win como si fuera lo mismo.
        if {"home_win", "draw", "away_win"} <= by_market.keys():
            h, d, a = by_market["home_win"], by_market["draw"], by_market["away_win"]
            tot = h.probability + d.probability + a.probability
            adv_probs = predict_advancement(h.probability / tot, d.probability / tot, a.probability / tot, tiebreak_home_rate)
            adv_explanation = {**h.explanation, "tiebreak_home_rate": tiebreak_home_rate, "tiebreak_n_obs": tiebreak_n,
                                "market_90min_home": round(h.probability / tot, 4), "market_90min_draw": round(d.probability / tot, 4),
                                "market_90min_away": round(a.probability / tot, 4)}
            for side, prob in (("home", adv_probs["home"]), ("away", adv_probs["away"])):
                outputs.append(MarketOutput(
                    market="advances_to_next_round", selection=side, probability=round(prob, 4),
                    confidence=h.confidence, data_quality=h.data_quality,
                    uncertainty_low=max(0.0, prob - 0.1), uncertainty_high=min(1.0, prob + 0.1),
                    explanation=adv_explanation,
                ))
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
