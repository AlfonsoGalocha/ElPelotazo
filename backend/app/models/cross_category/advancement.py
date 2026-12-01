"""Mercado "quien pasa de ronda" (fase 3, seccion 4) -- SEPARADO del
resultado a 90 minutos, nunca mezclado con los mercados 1X2 existentes.

Verificado contra la API real (2026-12-01): `score.fulltime` de un
partido AET/PEN es casi siempre el resultado a 90 minutos (el agregado
final suma `score.extratime`, que son los goles de la propia prorroga,
nunca un acumulado); la tanda de penaltis viene en `score.penalty`
cuando se jugo. No se inventa quien pasa de ronda cuando falta
cualquiera de estos datos -- `advancing_side` devuelve `None` en ese caso.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match


def advancing_side(match: Match) -> str | None:
    """'home' | 'away' | None (datos insuficientes, nunca se inventa)."""
    if match.home_goals is None or match.away_goals is None:
        return None
    if match.home_goals != match.away_goals:
        return "home" if match.home_goals > match.away_goals else "away"
    # 90 minutos empatados: hace falta resolver por prorroga y/o penaltis.
    agg_home, agg_away = match.home_goals, match.away_goals
    if match.extra_time_home_goals is not None and match.extra_time_away_goals is not None:
        agg_home += match.extra_time_home_goals
        agg_away += match.extra_time_away_goals
        if agg_home != agg_away:
            return "home" if agg_home > agg_away else "away"
    if match.penalty_home_score is not None and match.penalty_away_score is not None:
        if match.penalty_home_score != match.penalty_away_score:
            return "home" if match.penalty_home_score > match.penalty_away_score else "away"
    return None  # sigue empatado con los datos que tenemos -- nunca se inventa un ganador


def historical_tiebreak_home_rate(db: Session, cup_code: str, as_of: dt.datetime, min_sample: int = 15):
    """Frecuencia real (nunca asumida) de que el equipo LOCAL gane el
    desempate (prorroga y/o penaltis) en esta cup -- `None` si hay menos
    de `min_sample` desempates ya resueltos, para no inventar una tasa
    con poca evidencia (se cae a 0.5 en el llamador, el prior neutro
    estandar para penaltis)."""
    rows = db.query(Match).join(Competition).filter(
        Competition.code == cup_code, Match.kickoff_utc < as_of,
        Match.home_goals.isnot(None), Match.away_goals.isnot(None), Match.home_goals == Match.away_goals,
    ).all()
    resolved = [(m, advancing_side(m)) for m in rows]
    resolved = [(m, side) for m, side in resolved if side is not None]
    if len(resolved) < min_sample:
        return None, len(resolved)
    home_wins = sum(side == "home" for _, side in resolved)
    return home_wins / len(resolved), len(resolved)


def predict_advancement(p_home_90: float, p_draw_90: float, p_away_90: float, tiebreak_home_rate: float | None):
    """P(el local pasa de ronda) = P(gana a 90') + P(empate a 90') *
    P(gana el desempate) -- nunca mezclado con el mercado 1X2 (ese sigue
    siendo p_home_90/p_draw_90/p_away_90 sin tocar)."""
    rate = tiebreak_home_rate if tiebreak_home_rate is not None else 0.5
    p_home_advances = p_home_90 + p_draw_90 * rate
    p_away_advances = p_away_90 + p_draw_90 * (1 - rate)
    return {"home": p_home_advances, "away": p_away_advances, "tiebreak_home_rate_used": rate}
