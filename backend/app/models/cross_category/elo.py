"""Elo global simple como arquitectura alternativa de comparacion
(seccion 1 del encargo fase 2: "no presupongas que una arquitectura mas
compleja sera necesariamente mejor"). Se recorre TODO el historico
cronologicamente (todas las competiciones domesticas ya ingeridas +
Copa del Rey) actualizando un unico rating por equipo -- a diferencia
del motor Poisson+tier_offset, aqui la "calidad de los rivales" se
propaga de forma natural (ganar a un rival fuerte sube mas el rating
que ganar a uno debil), sin necesitar un termino de desnivel de
categoria estimado aparte.

Los equipos nuevos arrancan en un rating inicial dependiente de la
categoria de su PRIMERA competicion vista (nunca los 1500 genericos de
libro) -- evita el "cold start de Elo" de tratar a un recien llegado de
Segunda RFEF como si fuera de La Liga hasta que acumule decenas de
partidos.
"""

from __future__ import annotations

import datetime as dt
import math

from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.models.cross_category.rating import COMPETITION_TIER

K_FACTOR = 24.0
INITIAL_BY_TIER = {0: 1600, 1: 1500, 2: 1380, 3: 1280}
DEFAULT_INITIAL = 1500


def _expected_score(rating_a, rating_b):
    return 1 / (1 + 10 ** ((rating_b - rating_a) / 400))


def _mov_multiplier(goal_diff, elo_diff_winner_minus_loser):
    if goal_diff <= 0:
        return 1.0
    return math.log(abs(goal_diff) + 1) * (2.2 / (elo_diff_winner_minus_loser * 0.001 + 2.2))


def compute_global_elo(db: Session, competition_codes: tuple[str, ...], as_of: dt.datetime, home_adv_elo: float = 55.0):
    """Devuelve {team_id: (rating, n_matches)} replay cronologico de
    todos los partidos terminados antes de `as_of` en las competiciones
    dadas."""
    matches = db.query(Match).join(Competition).filter(
        Competition.code.in_(competition_codes), Match.home_goals.isnot(None),
        Match.away_goals.isnot(None), Match.kickoff_utc < as_of,
    ).order_by(Match.kickoff_utc).all()

    ratings: dict[int, float] = {}
    counts: dict[int, int] = {}
    first_tier: dict[int, int] = {}

    def ensure(team_id, competition_code):
        if team_id not in ratings:
            tier = COMPETITION_TIER.get(competition_code)
            first_tier[team_id] = tier
            ratings[team_id] = INITIAL_BY_TIER.get(tier, DEFAULT_INITIAL)
            counts[team_id] = 0

    for m in matches:
        code = m.competition.code
        ensure(m.home_team_id, code)
        ensure(m.away_team_id, code)
        r_home, r_away = ratings[m.home_team_id], ratings[m.away_team_id]
        exp_home = _expected_score(r_home + home_adv_elo, r_away)
        actual_home = 1.0 if m.home_goals > m.away_goals else (0.5 if m.home_goals == m.away_goals else 0.0)
        winner_elo, loser_elo = (r_home, r_away) if actual_home == 1.0 else (r_away, r_home)
        mov = _mov_multiplier(abs(m.home_goals - m.away_goals), winner_elo - loser_elo) if actual_home != 0.5 else 1.0
        delta = K_FACTOR * mov * (actual_home - exp_home)
        ratings[m.home_team_id] = r_home + delta
        ratings[m.away_team_id] = r_away - delta
        counts[m.home_team_id] += 1
        counts[m.away_team_id] += 1

    return {tid: (ratings[tid], counts[tid]) for tid in ratings}


def elo_match_probabilities(rating_home, rating_away, home_adv_elo=55.0, draw_rate=0.25):
    """Convierte una diferencia de Elo en 1X2. El empate se modela como
    una banda fija alrededor del 50/50 esperado (aproximacion estandar,
    no un Davidson-Beaver completo -- suficiente para comparar
    arquitecturas, no para producción)."""
    exp_home = _expected_score(rating_home + home_adv_elo, rating_away)
    p_draw = draw_rate
    p_home = exp_home * (1 - p_draw)
    p_away = (1 - exp_home) * (1 - p_draw)
    return p_home, p_draw, p_away
