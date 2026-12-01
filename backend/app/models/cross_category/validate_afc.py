"""Validacion temporal del candidato AFC Champions League Elite --
REUTILIZA exactamente las mismas funciones que validate.py (Copa del
Rey), solo cambiando `cup_code`/`domestic_codes` (seccion 5 del encargo
fase 3: "evita crear arquitecturas completamente independientes").
Reproducible: `python -m backend.app.models.cross_category.validate_afc`.

Limitacion real, no un bug: el modelo TITULAR de AFC (ModelVersion
activo id=253, dixon_coles_plus_logistic_ensemble) no tiene NINGUNA
prediccion historica sobre partidos ya terminados -- solo 304
predicciones, todas de partidos todavia programados (el modelo se
entreno hace ~1 semana y nunca conservo predicciones de partidos ya
jugados). No es posible comparar "exactamente los mismos partidos y
cortes temporales" contra el titular en un backtest historico porque
ese historico sencillamente no existe en nuestra base de datos. Lo que
SI se hace: (1) el mismo backtest walk-forward que a Copa del Rey,
contra las mismas referencias ingenuas, y (2) una comparacion EN VIVO
sobre los partidos de hoy que el titular SI tiene prediccion (ver
`live_comparison_vs_titular`), que no se puede puntuar con Brier porque
esos partidos no se han jugado todavia.
"""

from __future__ import annotations

import datetime as dt

from backend.app.db.database import SessionLocal
from backend.app.db.models.modeling import ModelVersion, Prediction
from backend.app.models.cross_category.rating import cup_home_advantage, global_goal_baseline, home_advantage
from backend.app.models.cross_category.tier_offsets import fit_tier_offsets
from backend.app.models.cross_category.validate import run_fold, tune_cup_dampening

CUP = "afc_champions_league"
DOMESTIC = ("saudi_pro_league", "uae_pro_league", "qatar_stars_league", "japan_j1_league",
            "korea_k_league_1", "china_super_league", "thailand_league_1", "uzbekistan_super_league",
            "iran_persian_gulf_pro_league", "australia_a_league", "vietnam_v_league_1",
            "malaysia_super_league", "jordan_pro_league", "iraq_premier_league")


def live_comparison_vs_titular(db, now):
    """Partidos de HOY en adelante donde el titular SI tiene prediccion
    (no se puede puntuar: todavia no se han jugado) -- solo para ver,
    lado a lado, donde el candidato y el titular discrepan mas."""
    titular = db.query(ModelVersion).filter(
        ModelVersion.dataset_version.like(f"{CUP}:%"), ModelVersion.is_active.is_(True),
    ).order_by(ModelVersion.id.desc()).first()
    if titular is None:
        return []
    titular_preds = db.query(Prediction).filter(
        Prediction.model_version_id == titular.id, Prediction.market.in_(("home_win", "draw", "away_win")),
    ).all()
    by_match = {}
    for p in titular_preds:
        by_match.setdefault(p.match_id, {})[p.market] = p.model_probability

    offsets, offsets_se, n_obs, pairs = fit_tier_offsets(db, CUP, DOMESTIC, now)
    baseline = global_goal_baseline(db, DOMESTIC, now)
    adv = cup_home_advantage(db, CUP, now, baseline) or home_advantage(db, DOMESTIC, now)
    from backend.app.models.cross_category.rating import rate_team
    from backend.app.models.cross_category.predict import predict_match_markets
    from backend.app.db.models.matches import Match

    rows = []
    for match_id, titular_probs in by_match.items():
        if len(titular_probs) < 3:
            continue
        match = db.get(Match, match_id)
        rh = rate_team(db, match.home_team_id, now, baseline)
        ra = rate_team(db, match.away_team_id, now, baseline)
        outs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, 0.2, 0.5)
        by_market = {o.market: o for o in outs}
        if not {"home_win", "draw", "away_win"} <= by_market.keys():
            rows.append({"match": f"{match.home_team.canonical_name} - {match.away_team.canonical_name}",
                         "titular": titular_probs, "candidato": "abstencion (cobertura/categoria insuficiente)"})
            continue
        candidato = {m: round(by_market[m].probability, 3) for m in ("home_win", "draw", "away_win")}
        rows.append({"match": f"{match.home_team.canonical_name} - {match.away_team.canonical_name}",
                     "titular": {k: round(v, 3) for k, v in titular_probs.items()}, "candidato": candidato})
    return rows


def main():
    db = SessionLocal()
    now = dt.datetime(2026, 12, 1, 11, 25)

    tune_cutoff, tune_until = dt.datetime(2024, 7, 1), dt.datetime(2025, 7, 1)
    offsets_tune, se_tune, _, _ = fit_tier_offsets(db, CUP, DOMESTIC, tune_cutoff)
    baseline_tune = global_goal_baseline(db, DOMESTIC, tune_cutoff)
    adv_tune = cup_home_advantage(db, CUP, tune_cutoff, baseline_tune) or home_advantage(db, DOMESTIC, tune_cutoff)
    chosen_team, chosen_tier = tune_cup_dampening(db, CUP, tune_cutoff, tune_until, offsets_tune, se_tune, baseline_tune, adv_tune)
    print(f"dampening elegido en el fold de AJUSTE (temporada 2024/25): equipo={chosen_team} categoria={chosen_tier}")

    report_tune = run_fold(db, CUP, DOMESTIC, tune_cutoff, tune_until,
                            "2024/25 (fold de AJUSTE, con el dampening ya elegido)", chosen_team, chosen_tier)
    print(f"\n=== {report_tune['fold']} ===")
    for k, v in report_tune.items():
        print(f"  {k}: {v}")

    for label, cutoff, until in [
        ("2025/26 (VALIDACION, nunca usado para elegir el dampening)", dt.datetime(2025, 7, 1), dt.datetime(2026, 7, 1)),
        ("2026/27 hasta hoy (VALIDACION FINAL, nunca usado para elegir el dampening)", dt.datetime(2026, 7, 1), now),
    ]:
        report = run_fold(db, CUP, DOMESTIC, cutoff, until, label, chosen_team, chosen_tier)
        print(f"\n=== {report['fold']} ===")
        for k, v in report.items():
            print(f"  {k}: {v}")

    offsets_deploy, se_deploy, n_obs_deploy, pairs_deploy = fit_tier_offsets(db, CUP, DOMESTIC, now)
    print(f"\n=== Parametros de despliegue (todo el historico hasta hoy) ===")
    print(f"  dampening: equipo={chosen_team} categoria={chosen_tier}")
    print(f"  tier_offsets (pais, 0=Arabia Saudi de referencia): {offsets_deploy}")
    print(f"  tier_offsets_se: {se_deploy}")
    print(f"  n_obs_fit: {n_obs_deploy}  pares_de_pais_vistos: {sorted(pairs_deploy)}")

    print(f"\n=== Comparacion EN VIVO vs. titular (partidos todavia por jugar, NO puntuable con Brier) ===")
    for row in live_comparison_vs_titular(db, now):
        print(" ", row)


if __name__ == "__main__":
    main()
