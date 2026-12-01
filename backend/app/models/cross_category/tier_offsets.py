"""Estima el desnivel de fuerza entre categorias (tier 0..3) a partir de
los cruces REALES entre categorias ya disputados en la Copa del Rey --
nunca un numero supuesto. Si una categoria nunca se ha cruzado con otra
en nuestro historico, su desnivel queda sin estimar (None), nunca se
interpola ni se inventa.

Metodologia: para cada eliminatoria de Copa del Rey ya terminada antes
de `as_of`, se usan los ratings de AMBOS equipos calculados con
informacion estrictamente anterior a la fecha de ESE partido (nunca con
datos del resto de la temporada) -- asi el desnivel estimado no se
beneficia de informacion que no habria existido en el momento de jugarse.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.models.cross_category.rating import (
    TIER_UNKNOWN, cup_home_advantage, global_goal_baseline, home_advantage, rate_team,
)

N_TIERS = 4  # 0..3, ver COMPETITION_TIER
REFERENCE_TIER = 0


def _cup_matches(db: Session, cup_code: str, as_of: dt.datetime):
    return db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.home_goals.isnot(None),
        Match.away_goals.isnot(None), Match.kickoff_utc < as_of,
    ).order_by(Match.kickoff_utc).all()


def fit_tier_offsets(db: Session, cup_code: str, domestic_codes: tuple[str, ...], as_of: dt.datetime):
    """Devuelve (offsets, se, n_observaciones, pares_de_tier_vistos).

    offsets[t] = desnivel de calidad (escala log-goles) de la categoria t
    respecto a la categoria 0, estimado por minimos cuadrados sobre los
    residuos de gol observados frente a lo que ya explican los ratings
    propios de cada equipo. offsets[0] == 0.0 siempre (referencia).
    """
    matches = _cup_matches(db, cup_code, as_of)
    baseline = global_goal_baseline(db, domestic_codes, as_of)
    # Ventaja de campo propia de la cup (cruces de la MISMA categoria,
    # ver cup_home_advantage) -- nunca la de liga domestica, que mide
    # algo distinto aqui dado el sesgo de quien hace de local en los
    # cruces entre categorias. Si no hay suficientes cruces de la misma
    # categoria todavia, se cae a la de liga como ultimo recurso (nunca
    # se inventa un valor).
    adv = cup_home_advantage(db, cup_code, as_of, baseline)
    if adv is None:
        adv = home_advantage(db, domestic_codes, as_of)

    rows_X, rows_y, pairs_seen = [], [], set()
    for m in matches:
        rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline)
        ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline)
        if rh.tier == TIER_UNKNOWN or ra.tier == TIER_UNKNOWN:
            continue
        if rh.coverage_tier == "D" or ra.coverage_tier == "D":
            continue
        observed = float(np.log((m.home_goals + 0.5) / (m.away_goals + 0.5)))
        explained = (rh.attack - ra.defense) - (ra.attack - rh.defense) + adv
        residual = observed - explained
        row = np.zeros(N_TIERS)
        row[rh.tier] += 1
        row[ra.tier] -= 1
        rows_X.append(row)
        rows_y.append(residual)
        pairs_seen.add(tuple(sorted((rh.tier, ra.tier))))

    if len(rows_y) < 5:
        return {t: (0.0 if t == REFERENCE_TIER else None) for t in range(N_TIERS)}, {}, len(rows_y), pairs_seen

    X = np.array(rows_X)[:, [t for t in range(N_TIERS) if t != REFERENCE_TIER]]
    y = np.array(rows_y)
    coef, residuals, rank, _ = np.linalg.lstsq(X, y, rcond=None)
    fitted = X @ coef
    resid = y - fitted
    dof = max(len(y) - X.shape[1], 1)
    sigma2 = float((resid @ resid) / dof)
    try:
        cov = sigma2 * np.linalg.inv(X.T @ X)
        se = np.sqrt(np.diag(cov))
    except np.linalg.LinAlgError:
        se = np.full(X.shape[1], float("nan"))

    offsets = {REFERENCE_TIER: 0.0}
    se_out = {}
    idx = 0
    for t in range(N_TIERS):
        if t == REFERENCE_TIER:
            continue
        tiers_with_data = {tier for pair in pairs_seen for tier in pair}
        if t in tiers_with_data:
            offsets[t] = float(coef[idx])
            se_out[t] = float(se[idx])
        else:
            offsets[t] = None
        idx += 1
    return offsets, se_out, len(rows_y), pairs_seen
