"""Validacion temporal del motor entre categorias: ajusta el desnivel de
categoria SOLO con datos anteriores a un corte, predice partidos de Copa
del Rey posteriores a ese corte (nunca vistos en el ajuste) y compara
Brier score / log loss contra referencias ingenuas. Reproducible:
`python -m backend.app.models.cross_category.validate`.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np

from backend.app.db.database import SessionLocal
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.models.cross_category.rating import (
    TIER_UNKNOWN, cup_home_advantage, global_goal_baseline, home_advantage, rate_team,
)
from backend.app.models.cross_category.tier_offsets import fit_tier_offsets
from backend.app.models.cross_category.predict import predict_match_markets
from backend.app.models.cross_category.elo import compute_global_elo, elo_match_probabilities
from backend.app.models.cross_category.hierarchical import as_team_rating, fit_hierarchical_ratings

CUP = "copa_del_rey"
DOMESTIC = ("laliga", "premier_league", "bundesliga", "serie_a", "ligue_1", "liga_f",
            "afc_champions_league", "champions_league", "segunda_division", "championship",
            "primera_rfef_g1", "primera_rfef_g2", "segunda_rfef_g1", "segunda_rfef_g2", "segunda_rfef_g5")


def brier_and_logloss(probs, outcomes):
    """probs: list of (p_home,p_draw,p_away); outcomes: list of 0/1/2 (home/draw/away)."""
    briers, logs = [], []
    for (ph, pd, pa), y in zip(probs, outcomes):
        onehot = [1.0 if y == i else 0.0 for i in range(3)]
        briers.append(sum((p - o) ** 2 for p, o in zip((ph, pd, pa), onehot)))
        p_true = (ph, pd, pa)[y]
        logs.append(-math.log(max(p_true, 1e-9)))
    return float(np.mean(briers)), float(np.mean(logs))


def _score_fold(db, cup_code, cutoff, eval_until, offsets, offsets_se, baseline, adv, cup_dampening, tier_dampening=None):
    eval_matches = db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.home_goals.isnot(None), Match.away_goals.isnot(None),
        Match.kickoff_utc >= cutoff, Match.kickoff_utc < eval_until,
    ).all()
    model_probs, model_y, tier_crossing_flags, coverage_flags = [], [], [], []
    abstained = 0
    for m in eval_matches:
        rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline)
        ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline)
        outs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, cup_dampening, tier_dampening)
        by_market = {o.market: o for o in outs}
        y = 0 if m.home_goals > m.away_goals else (1 if m.home_goals == m.away_goals else 2)
        if not {"home_win", "draw", "away_win"} <= by_market.keys():
            abstained += 1
            continue
        ph, pdraw, pa = by_market["home_win"].probability, by_market["draw"].probability, by_market["away_win"].probability
        tot = ph + pdraw + pa
        model_probs.append((ph / tot, pdraw / tot, pa / tot))
        model_y.append(y)
        tier_crossing_flags.append(rh.tier != ra.tier)
        coverage_flags.append(min(rh.n_matches, ra.n_matches) < 20)
    return model_probs, model_y, tier_crossing_flags, coverage_flags, abstained, len(eval_matches)


def tune_cup_dampening(db, cup_code, cutoff, eval_until, offsets, offsets_se, baseline, adv):
    """Grid 2D sobre el UNICO fold de ajuste (nunca el fold de validacion
    final) -- escoge el par (freno por equipo, freno del desnivel de
    categoria) que minimiza log loss. Separados porque tienen errores
    estandar distintos (ver tier_offsets.py)."""
    grid = (1.0, 0.7, 0.5, 0.35, 0.2, 0.1)
    best = (1.0, 1.0, float("inf"))
    for team_factor in grid:
        for tier_factor in grid:
            probs, y, *_ = _score_fold(db, cup_code, cutoff, eval_until, offsets, offsets_se, baseline, adv,
                                        team_factor, tier_factor)
            if not y:
                continue
            _, logloss = brier_and_logloss(probs, y)
            if logloss < best[2]:
                best = (team_factor, tier_factor, logloss)
    return best[0], best[1]


def _historical_frequency_by_tier_gap(db, cup_code, domestic_codes, cutoff):
    """Referencia ingenua pedida (seccion 5, fase 2): frecuencia real
    historica de resultado (home/draw/away) agrupada SOLO por la
    diferencia de categoria (tier_home - tier_away), sin ningun rating
    de equipo. Nunca usa datos posteriores a `cutoff`."""
    rows = db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.home_goals.isnot(None), Match.away_goals.isnot(None),
        Match.kickoff_utc < cutoff,
    ).all()
    baseline = global_goal_baseline(db, domestic_codes, cutoff)
    buckets = {}
    for m in rows:
        rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline)
        ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline)
        if rh.tier == TIER_UNKNOWN or ra.tier == TIER_UNKNOWN:
            continue
        gap = rh.tier - ra.tier
        y = 0 if m.home_goals > m.away_goals else (1 if m.home_goals == m.away_goals else 2)
        buckets.setdefault(gap, [0, 0, 0])
        buckets[gap][y] += 1
    freqs = {}
    for gap, counts in buckets.items():
        n = sum(counts)
        if n >= 15:  # nunca una frecuencia con menos observaciones de las que ya exigimos para un equipo
            freqs[gap] = tuple(c / n for c in counts)
    return freqs


def _hierarchical_probs_for_matches(db, eval_matches, baseline, adv, cutoff, group_of):
    """Partial pooling de 2 niveles (equipo -> grupo -> global, ver
    hierarchical.py) sobre los MISMOS partidos de evaluacion -- ratings
    recalculados en el corte `cutoff` (nunca con datos del fold de
    evaluacion), reutilizando predict_match_markets para la conversion
    a 1X2 (sin desnivel de grupo propio: el partial pooling ya absorbe
    la diferencia de nivel a traves del grupo, por eso se pasa
    tier_offsets={} aqui -- comparar esto con el modelo con desnivel
    explicito es precisamente el punto)."""
    team_ids = {m.home_team_id for m in eval_matches} | {m.away_team_id for m in eval_matches}
    hier = fit_hierarchical_ratings(db, team_ids, cutoff, baseline, group_of)
    probs = []
    for m in eval_matches:
        hh, ha = hier.get(m.home_team_id), hier.get(m.away_team_id)
        if hh is None or ha is None:
            probs.append(None)
            continue
        group_h, group_a = group_of(m.home_team_id), group_of(m.away_team_id)
        rh = as_team_rating(hh, group_h if group_h is not None else -1)
        ra = as_team_rating(ha, group_a if group_a is not None else -1)
        # offset explicito 0.0 (nunca None) para los dos grupos de ESTE
        # partido: el partial pooling ya absorbe la diferencia de nivel
        # dentro de attack/defense, asi que aqui no hace falta (ni se
        # quiere) un desnivel adicional -- pero predict_match_markets
        # exige un valor no-None para no abstenerse en cruces entre
        # grupos (ver eligible() en predict.py), así que se le da 0.0
        # explicito en vez de un diccionario vacio.
        offsets_for_match = {rh.tier: 0.0, ra.tier: 0.0}
        outs = predict_match_markets(rh, ra, baseline, adv, offsets_for_match, {}, 1.0, 1.0)
        by_market = {o.market: o for o in outs}
        if not {"home_win", "draw", "away_win"} <= by_market.keys():
            probs.append(None)
            continue
        ph, pdraw, pa = by_market["home_win"].probability, by_market["draw"].probability, by_market["away_win"].probability
        tot = ph + pdraw + pa
        probs.append((ph / tot, pdraw / tot, pa / tot))
    return probs


def tier_group_of(db, as_of: dt.datetime, baseline: float):
    """Closure reutilizable como `group_of` para fit_hierarchical_ratings:
    el grupo de un equipo es su tier ya detectado por rate_team (division
    para Copa del Rey, pais para AFC -- el mismo mecanismo, ver
    rating.py::COMPETITION_TIER)."""
    def _group(team_id):
        tier = rate_team(db, team_id, as_of, baseline).tier
        return None if tier == TIER_UNKNOWN else tier
    return _group


def run_fold(db, cup_code: str, domestic_codes: tuple[str, ...], cutoff: dt.datetime, eval_until: dt.datetime,
             label: str, cup_dampening: float = 1.0, tier_dampening: float | None = None, include_hierarchical: bool = True):
    offsets, offsets_se, n_obs, pairs = fit_tier_offsets(db, cup_code, domestic_codes, cutoff)
    baseline = global_goal_baseline(db, domestic_codes, cutoff)
    adv = cup_home_advantage(db, cup_code, cutoff, baseline) or home_advantage(db, domestic_codes, cutoff)
    # El grupo del partial pooling jerarquico es el mismo tier que ya
    # detecta rate_team (division en Copa del Rey, pais en AFC) -- se
    # construye aqui mismo para no obligar a cada competicion a pasarlo.
    group_of = tier_group_of(db, cutoff, baseline) if include_hierarchical else None
    freq_by_gap = _historical_frequency_by_tier_gap(db, cup_code, domestic_codes, cutoff)
    elo_ratings = compute_global_elo(db, (*domestic_codes, cup_code), cutoff)

    eval_matches = db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.home_goals.isnot(None), Match.away_goals.isnot(None),
        Match.kickoff_utc >= cutoff, Match.kickoff_utc < eval_until,
    ).all()
    hier_probs_all = (_hierarchical_probs_for_matches(db, eval_matches, baseline, adv, cutoff, group_of)
                       if group_of is not None else [None] * len(eval_matches))

    model_probs, model_y, naive_probs, home_adv_probs, freq_probs, elo_probs, hier_probs = [], [], [], [], [], [], []
    tier_crossing_flags, coverage_flags, favorite_flags, round_flags = [], [], [], []
    abstained = 0
    for idx_m, m in enumerate(eval_matches):
        rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline)
        ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline)
        outs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, cup_dampening, tier_dampening)
        by_market = {o.market: o for o in outs}
        y = 0 if m.home_goals > m.away_goals else (1 if m.home_goals == m.away_goals else 2)
        if not {"home_win", "draw", "away_win"} <= by_market.keys():
            abstained += 1
            continue
        ph, pdraw, pa = by_market["home_win"].probability, by_market["draw"].probability, by_market["away_win"].probability
        tot = ph + pdraw + pa
        model_probs.append((ph / tot, pdraw / tot, pa / tot))
        model_y.append(y)
        naive_probs.append((1 / 3, 1 / 3, 1 / 3))
        home_adv_probs.append((0.46, 0.27, 0.27))  # media real tipica de futbol domestico, no ajustada por equipo
        gap = rh.tier - ra.tier if rh.tier != TIER_UNKNOWN and ra.tier != TIER_UNKNOWN else None
        freq_probs.append(freq_by_gap.get(gap, (1 / 3, 1 / 3, 1 / 3)))
        r_home, r_away = elo_ratings.get(m.home_team_id), elo_ratings.get(m.away_team_id)
        if r_home and r_away:
            elo_probs.append(elo_match_probabilities(r_home[0], r_away[0]))
        else:
            elo_probs.append((1 / 3, 1 / 3, 1 / 3))
        hier_probs.append(hier_probs_all[idx_m] or (1 / 3, 1 / 3, 1 / 3))
        tier_crossing_flags.append(rh.tier != ra.tier)
        coverage_flags.append(min(rh.n_matches, ra.n_matches) < 20)
        # "Favorito claro" (seccion 3 fase 3): el lado con mayor probabilidad
        # supera 0.60 -- nunca un umbral elegido para que el modelo quede
        # bien, el mismo 0.60 se usa en todos los folds.
        favorite_flags.append(max(ph / tot, pdraw / tot, pa / tot) >= 0.60)
        # Primeras rondas (Dieciseisavos/Round of 64/32) vs. eliminatorias
        # avanzadas -- a partir del propio `round_name` real ingerido, nunca
        # inferido. "of 64"/"of 32" cuentan como primeras rondas.
        round_name = (m.round_name or "").lower()
        round_flags.append("64" in round_name or "32" in round_name)

    report = {"fold": label, "cutoff": cutoff.isoformat(), "eval_until": eval_until.isoformat(),
              "cup_dampening": cup_dampening, "tier_dampening": tier_dampening,
              "tier_offsets": offsets, "tier_offsets_se": offsets_se, "n_obs_fit": n_obs,
              "tier_pairs_seen": sorted(pairs), "eval_matches": len(eval_matches),
              "abstained_no_market": abstained, "scored": len(model_y)}
    if model_y:
        report["brier_model"], report["logloss_model"] = brier_and_logloss(model_probs, model_y)
        report["brier_naive_uniform"], report["logloss_naive_uniform"] = brier_and_logloss(naive_probs, model_y)
        report["brier_naive_home_adv"], report["logloss_naive_home_adv"] = brier_and_logloss(home_adv_probs, model_y)
        report["brier_freq_by_tier_gap"], report["logloss_freq_by_tier_gap"] = brier_and_logloss(freq_probs, model_y)
        report["brier_elo_global"], report["logloss_elo_global"] = brier_and_logloss(elo_probs, model_y)
        if group_of is not None:
            report["brier_hierarchical"], report["logloss_hierarchical"] = brier_and_logloss(hier_probs, model_y)
        cross = [i for i, f in enumerate(tier_crossing_flags) if f]
        same = [i for i, f in enumerate(tier_crossing_flags) if not f]
        cold = [i for i, f in enumerate(coverage_flags) if f]
        for name, idx in (("cruce_de_categoria", cross), ("misma_categoria", same), ("con_equipo_cold_start", cold)):
            if idx:
                bp = [model_probs[i] for i in idx]
                by = [model_y[i] for i in idx]
                b, l = brier_and_logloss(bp, by)
                report[f"brier_{name}"] = b
                report[f"logloss_{name}"] = l
                report[f"n_{name}"] = len(idx)
        favorite = [i for i, f in enumerate(favorite_flags) if f]
        early_round = [i for i, f in enumerate(round_flags) if f]
        late_round = [i for i, f in enumerate(round_flags) if not f]
        for name, idx in (("favorito_claro", favorite), ("primera_ronda", early_round), ("ronda_avanzada", late_round)):
            if idx:
                bp = [model_probs[i] for i in idx]
                by = [model_y[i] for i in idx]
                b, l = brier_and_logloss(bp, by)
                report[f"brier_{name}"], report[f"logloss_{name}"], report[f"n_{name}"] = b, l, len(idx)
        # Mercados de goles/BTTS, en los MISMOS partidos (seccion 3: no
        # solo 1X2) -- probabilidad vs resultado real, sin referencias
        # ingenuas (esas solo se calcularon para el 1X2 de 3 salidas).
        for market, outcome_fn in (
            ("over_2_5", lambda m: (m.home_goals + m.away_goals) > 2.5 if m.home_goals is not None else None),
            ("btts", lambda m: m.home_goals > 0 and m.away_goals > 0 if m.home_goals is not None else None),
        ):
            probs_market, y_market = [], []
            for m in eval_matches:
                rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline)
                ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline)
                outs = predict_match_markets(rh, ra, baseline, adv, offsets, offsets_se, cup_dampening, tier_dampening)
                by = {o.market: o for o in outs}
                if market not in by:
                    continue
                outcome = outcome_fn(m)
                if outcome is None:
                    continue
                probs_market.append(by[market].probability)
                y_market.append(1.0 if outcome else 0.0)
            if probs_market:
                briers = [(p - y) ** 2 for p, y in zip(probs_market, y_market)]
                logs = [-math.log(max(p if y else 1 - p, 1e-9)) for p, y in zip(probs_market, y_market)]
                report[f"brier_{market}"] = float(np.mean(briers))
                report[f"logloss_{market}"] = float(np.mean(logs))
                report[f"n_{market}"] = len(probs_market)
    return report


def main():
    db = SessionLocal()
    now = dt.datetime(2026, 12, 1, 9, 57)

    # Fold de AJUSTE (nunca de validacion final): aqui se elige cup_dampening.
    tune_cutoff, tune_until = dt.datetime(2025, 7, 1), dt.datetime(2026, 7, 1)
    offsets_tune, se_tune, _, _ = fit_tier_offsets(db, CUP, DOMESTIC, tune_cutoff)
    baseline_tune = global_goal_baseline(db, DOMESTIC, tune_cutoff)
    adv_tune = cup_home_advantage(db, CUP, tune_cutoff, baseline_tune) or home_advantage(db, DOMESTIC, tune_cutoff)
    chosen_team, chosen_tier = tune_cup_dampening(db, CUP, tune_cutoff, tune_until, offsets_tune, se_tune, baseline_tune, adv_tune)
    print(f"dampening elegido en el fold de AJUSTE (2025/26): equipo={chosen_team} categoria={chosen_tier}")

    report_tune = run_fold(db, CUP, DOMESTIC, tune_cutoff, tune_until, "2025/26 (fold de AJUSTE, con el dampening ya elegido)",
                           chosen_team, chosen_tier)
    print(f"\n=== {report_tune['fold']} ===")
    for k, v in report_tune.items():
        print(f"  {k}: {v}")

    # Fold de VALIDACION FINAL: nunca se toco al elegir el dampening.
    report_final = run_fold(db, CUP, DOMESTIC, dt.datetime(2026, 7, 1), now,
                             "2026/27 hasta hoy (VALIDACION FINAL, nunca usado para elegir el dampening)",
                             chosen_team, chosen_tier)
    print(f"\n=== {report_final['fold']} ===")
    for k, v in report_final.items():
        print(f"  {k}: {v}")

    # Seccion 3 fase 3: "el fold final de 33 partidos sigue siendo
    # pequenho... multiples evaluaciones walk-forward por temporadas".
    # Cada par de abajo tiene su PROPIO ajuste independiente -- nunca se
    # reutiliza el dampening de 2025/26 para otra temporada, y nunca se
    # usa el MISMO fold para elegir Y para puntuar (seccion 3: "no
    # reutilices repetidamente el mismo fold final para seleccionar
    # modelos").
    for tune_c, tune_u, eval_c, eval_u, season_label in [
        (dt.datetime(2022, 7, 1), dt.datetime(2023, 7, 1), dt.datetime(2023, 7, 1), dt.datetime(2024, 7, 1), "2023/24"),
        (dt.datetime(2023, 7, 1), dt.datetime(2024, 7, 1), dt.datetime(2024, 7, 1), dt.datetime(2025, 7, 1), "2024/25"),
    ]:
        o, se, _, _ = fit_tier_offsets(db, CUP, DOMESTIC, tune_c)
        b = global_goal_baseline(db, DOMESTIC, tune_c)
        a = cup_home_advantage(db, CUP, tune_c, b) or home_advantage(db, DOMESTIC, tune_c)
        t, c = tune_cup_dampening(db, CUP, tune_c, tune_u, o, se, b, a)
        rep = run_fold(db, CUP, DOMESTIC, eval_c, eval_u,
                        f"{season_label} (fold INDEPENDIENTE: ajustado en la temporada anterior, nunca en este)", t, c)
        print(f"\n=== {rep['fold']} (dampening propio: equipo={t} categoria={c}) ===")
        for k, v in rep.items():
            print(f"  {k}: {v}")

    # Parametros reales para desplegar HOY (todo el historico disponible).
    offsets_deploy, se_deploy, n_obs_deploy, pairs_deploy = fit_tier_offsets(db, CUP, DOMESTIC, now)
    print(f"\n=== Parametros de despliegue (ajustados con TODO el historico hasta hoy) ===")
    print(f"  cup_dampening (equipo): {chosen_team}  tier_dampening (categoria): {chosen_tier}")
    print(f"  tier_offsets: {offsets_deploy}")
    print(f"  tier_offsets_se: {se_deploy}")
    print(f"  n_obs_fit: {n_obs_deploy}  tier_pairs_seen: {sorted(pairs_deploy)}")


if __name__ == "__main__":
    main()
