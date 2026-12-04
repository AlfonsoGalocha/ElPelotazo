"""Ratings de ataque/defensa por equipo (escala log, Poisson), con partial
pooling hacia la media de su propia competicion para el cold start, y un
desnivel de categoria estimado -- nunca asumido -- a partir de los
cruces reales entre categorias disputados en la propia Copa del Rey.

Todo lo que necesita un equipo para tener rating es tener partidos
TERMINADOS en nuestra BD (en cualquier competicion domestica que ya
ingestemos) antes de `as_of` -- 0 partidos = sin rating, nunca se
inventa uno (ver `TeamRating.coverage_tier == "D"`).
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match

# Tier 0 = maximo nivel domestico/continental que ya seguimos. Cada
# escalon representa una division por debajo. Solo se listan las
# competiciones domesticas de club relevantes para Copa del Rey hoy --
# anhadir una liga nueva aqui es seguro (nunca cambia el comportamiento
# de las demas) pero cualquier competicion NO listada cae en TIER_UNKNOWN
# (se trata como cold start de categoria, nunca se asume tier 0).
COMPETITION_TIER = {
    "laliga": 0, "premier_league": 0, "bundesliga": 0, "serie_a": 0, "ligue_1": 0,
    "liga_f": 0, "champions_league": 0,
    "segunda_division": 1, "championship": 1,
    "primera_rfef_g1": 2, "primera_rfef_g2": 2,
    "segunda_rfef_g1": 3, "segunda_rfef_g2": 3, "segunda_rfef_g5": 3,
    # Fase 3 -- tiers 10..23: un PAIS cada uno, para AFC Champions League
    # Elite (fit_tier_offsets/predict_match_markets se reutilizan sin
    # cambios: aqui "tier" es la liga nacional del equipo, no una division
    # dentro del mismo pais -- el desnivel entre paises se estima igual,
    # por regresion sobre los cruces reales ya disputados en la propia
    # AFC Champions League Elite, nunca asumido). Rango separado de 0..3
    # (Copa del Rey) solo por claridad al depurar, nunca se comparan entre si.
    "saudi_pro_league": 10, "uae_pro_league": 11, "qatar_stars_league": 12,
    "japan_j1_league": 13, "korea_k_league_1": 14, "china_super_league": 15,
    "thailand_league_1": 16, "uzbekistan_super_league": 17, "iran_persian_gulf_pro_league": 18,
    "australia_a_league": 19, "vietnam_v_league_1": 20, "malaysia_super_league": 21,
    "jordan_pro_league": 22, "iraq_premier_league": 23,
}
TIER_UNKNOWN = -1
# afc_champions_league ya NO tiene tier propio en COMPETITION_TIER (antes
# tier 0, fase 2): ahora es la "cup" que conecta los 14 paises, igual que
# copa_del_rey conecta las divisiones espanholas -- por eso entra en
# CUP_CODES, para que el propio partido de AFC nunca determine el tier
# (pais) de un equipo ni contamine su rating de ataque/defensa (misma
# razon por la que copa_del_rey ya estaba aqui).
CUP_CODES = frozenset({"copa_del_rey", "afc_champions_league"})
SHRINK_K = 8.0  # partidos-equivalente de "confianza" en la media de la competicion
MIN_MATCHES_FOR_RATING = 3  # por debajo de esto: tier D, abstencion


@dataclass
class TeamRating:
    team_id: int
    n_matches: int
    tier: int
    attack: float          # desviacion log sobre la media global de goles
    defense: float          # idem (mayor = defensa peor)
    attack_se: float
    defense_se: float
    coverage_tier: str      # "A" (>=30 partidos), "B" (10-29), "C" (3-9), "D" (<3, sin rating)
    last_match_at: dt.datetime | None


def _team_competition_history(db: Session, team_id: int, as_of: dt.datetime):
    """Partidos domesticos de liga (nunca de copa) ya terminados antes de as_of."""
    rows = db.query(Match, Competition.code).join(Competition).filter(
        or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        Match.home_goals.isnot(None), Match.away_goals.isnot(None),
        Match.kickoff_utc < as_of, ~Competition.code.in_(CUP_CODES),
    ).order_by(Match.kickoff_utc.desc()).all()
    return rows


def global_goal_baseline(db: Session, competition_codes: tuple[str, ...], as_of: dt.datetime) -> float:
    """Media real de goles/equipo/partido en nuestras ligas domesticas ya ingestadas
    (nunca un numero de libro de texto) -- referencia 'exp(0)' de la escala log."""
    rows = db.query(Match).join(Competition).filter(
        Competition.code.in_(competition_codes), Match.home_goals.isnot(None),
        Match.away_goals.isnot(None), Match.kickoff_utc < as_of,
    ).all()
    goals = [g for m in rows for g in (m.home_goals, m.away_goals)]
    return float(np.mean(goals)) if goals else 1.35  # solo si de verdad no hay ni un partido


def home_advantage(db: Session, competition_codes: tuple[str, ...], as_of: dt.datetime) -> float:
    rows = db.query(Match).join(Competition).filter(
        Competition.code.in_(competition_codes), Match.home_goals.isnot(None),
        Match.away_goals.isnot(None), Match.kickoff_utc < as_of,
    ).all()
    if len(rows) < 30:
        return 0.2  # prior conservador (ventaja domestica tipica en futbol), solo si faltan datos reales
    home_mean = np.mean([m.home_goals for m in rows])
    away_mean = np.mean([m.away_goals for m in rows])
    if away_mean <= 0:
        return 0.2
    return float(np.log(home_mean / away_mean))


def cup_home_advantage(db: Session, cup_code: str, as_of: dt.datetime, baseline_goals: float) -> float:
    """Ventaja de campo propia de la cup, SOLO de cruces de la MISMA
    categoria -- nunca de toda la cup mezclada.

    Hallazgo real (auditoria 2026-12-01): en Copa del Rey el equipo de
    categoria inferior juega en casa en 329 de 333 cruces entre
    categorias (regla del sorteo, no ventaja de campo real) -- medir la
    ventaja de campo sobre TODOS los partidos de la cup mezcla "jugar en
    casa" con "ser el equipo mas debil" y da una ventaja de campo
    NEGATIVA (-0.60 en escala log) que es puramente ese sesgo de
    seleccion. Restringido a los cruces de la MISMA categoria (sin ese
    sesgo), la ventaja de campo real es positiva y de magnitud normal de
    futbol (+0.11, frente al +0.20-0.23 tipico de liga domestica
    mezclada -- los partidos de copa, con menos presion de clasificacion
    para muchos equipos, parecen tener algo menos de ventaja de campo
    que la liga, no mas)."""
    rows = db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.home_goals.isnot(None),
        Match.away_goals.isnot(None), Match.kickoff_utc < as_of,
    ).all()
    same_tier_home, same_tier_away = [], []
    for m in rows:
        rh = rate_team(db, m.home_team_id, m.kickoff_utc, baseline_goals)
        ra = rate_team(db, m.away_team_id, m.kickoff_utc, baseline_goals)
        if rh.tier != TIER_UNKNOWN and rh.tier == ra.tier:
            same_tier_home.append(m.home_goals)
            same_tier_away.append(m.away_goals)
    if len(same_tier_home) < 30:
        return None  # no hay suficientes cruces de la misma categoria sin sesgo -- nunca se inventa
    home_mean, away_mean = np.mean(same_tier_home), np.mean(same_tier_away)
    if away_mean <= 0:
        return None
    return float(np.log(home_mean / away_mean))


def _coverage_tier(n: int) -> str:
    if n >= 30:
        return "A"
    if n >= 10:
        return "B"
    if n >= MIN_MATCHES_FOR_RATING:
        return "C"
    return "D"


def rate_team(db: Session, team_id: int, as_of: dt.datetime, baseline_goals: float) -> TeamRating:
    rows = _team_competition_history(db, team_id, as_of)
    n = len(rows)
    tier = TIER_UNKNOWN
    for m, code in rows:
        t = COMPETITION_TIER.get(code)
        if t is not None:
            tier = t
            break
    if n < MIN_MATCHES_FOR_RATING:
        return TeamRating(team_id, n, tier, 0.0, 0.0, 1.0, 1.0, "D", rows[0][0].kickoff_utc if rows else None)

    gf, ga = [], []
    for m, _ in rows:
        is_home = m.home_team_id == team_id
        gf.append(m.home_goals if is_home else m.away_goals)
        ga.append(m.away_goals if is_home else m.home_goals)
    gf, ga = np.array(gf, dtype=float), np.array(ga, dtype=float)

    # Partial pooling simple (James-Stein / empirical Bayes): cuanta menos
    # evidencia propia, mas se tira de la media de la propia competicion
    # (0 en esta escala log), nunca de una cifra inventada.
    weight = n / (n + SHRINK_K)
    attack_raw = np.log((gf.mean() + 0.5) / (baseline_goals + 0.5))
    defense_raw = np.log((ga.mean() + 0.5) / (baseline_goals + 0.5))
    attack = weight * attack_raw
    defense = weight * defense_raw
    # SE del propio estimador (crece con menos partidos): combina el error
    # de la media muestral de goles (aprox. Poisson, var=media) con el
    # encogimiento -- una aproximacion deliberadamente simple, no una
    # posterior jerarquica completa (ver docs/cross_category_v1.md).
    se = weight * np.sqrt(max(gf.var(ddof=1) if n > 1 else gf.mean(), 0.25) / n) / max(baseline_goals, 0.1)
    se = float(max(se, 0.05))
    return TeamRating(team_id, n, tier, float(attack), float(defense), se, se,
                       _coverage_tier(n), rows[0][0].kickoff_utc)
