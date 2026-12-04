"""Centro de Bots: metricas reales por bot para la evaluacion de metodos de
capital (Fase 6, Parte 1), usando EXCLUSIVAMENTE selecciones y resultados ya
liquidados. Nunca lee partidos futuros ni decisiones pendientes (seccion 10:
"ausencia de informacion futura") y nunca modifica el calculo de stakes real
ni la Arena -- aqui solo se LEE lo que `bot_center_engine.py`/
`bot_center_arena.py` ya escribieron.

Reutiliza, en vez de reimplementar:
- `adaptive_capital.performance_curve` (aciertos/ROI/drawdown MAXIMO/
  consistencia) -- `drawdown_series` de aqui solo ANADE lo que esa funcion
  no calcula (drawdown ACTUAL, tiempo bajo el agua).
- `bot_center_arena.settled_observations_for_bots` para construir los
  `cai.Observation` que esa curva espera -- nunca se duplica esa consulta
  ni se modifica `bot_center_arena.py`.

"Jornada" (decision real del usuario, 2026-12-04): dia de apuestas en hora
de Madrid con un corte configurable (por defecto las 06:00) sobre el
KICKOFF de cada seleccion, nunca sobre `Match.matchday`/`round_name`
(vacios fuera de las 5 ligas MVP) ni sobre la hora de liquidacion. Un
partido de madrugada (p.ej. Brasil 01:30 Madrid) cuenta en la jornada de la
tarde/noche anterior, no abre una jornada nueva.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from zoneinfo import ZoneInfo

from backend.app.db.models.bot_center import BotCenterDecision, BotSettlement
from backend.app.services import adaptive_capital as cai

MADRID = ZoneInfo("Europe/Madrid")
DEFAULT_CUTOFF_HOURS = 6
# Umbrales propios de este modulo (distintos, a proposito, de los de
# `bot_center_supervisor.py`: ese clasifica edge estadistico: este compara
# metodos de CAPITAL entre si, pedido explicito del usuario).
MIN_SETTLED_FOR_SAMPLE = 100
MIN_JORNADAS_FOR_SAMPLE = 20


def betting_day(kickoff_utc, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Fecha de la jornada de apuestas (hora de Madrid, corte configurable)
    a la que pertenece un partido segun su kickoff."""
    madrid = kickoff_utc.replace(tzinfo=dt.timezone.utc).astimezone(MADRID)
    return (madrid - dt.timedelta(hours=cutoff_hours)).date()


def jornada_blocks(observations, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Agrupa observaciones liquidadas (ya ordenadas cronologicamente) en
    bloques por jornada, conservando el orden real -- unidad de
    remuestreo del bootstrap (Parte 3). Nunca reordena dentro de un bloque:
    conserva la correlacion entre partidos simultaneos y el orden intradia."""
    blocks: dict = defaultdict(list)
    order: list = []
    for row in observations:
        day = betting_day(row.opportunity.kickoff, cutoff_hours)
        if day not in blocks:
            order.append(day)
        blocks[day].append(row)
    return [blocks[day] for day in order]


def effective_sample_size(observations, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """"Observaciones efectivas" (seccion 1 del encargo): partidos y
    jornadas DISTINTOS liquidados, no numero de decisiones de bots -- varias
    decisiones sobre el mismo partido/jornada no son observaciones
    independientes."""
    matches = {row.opportunity.match_id for row in observations}
    jornadas = {betting_day(row.opportunity.kickoff, cutoff_hours) for row in observations}
    return {"settled_selections": len(observations), "distinct_matches": len(matches),
            "distinct_jornadas": len(jornadas)}


def insufficient_sample(observations, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """True si la muestra no alcanza el minimo del encargo (100 liquidadas
    o 20 jornadas) -- usado por el aviso "Muestra insuficiente" (Parte 4)."""
    sample = effective_sample_size(observations, cutoff_hours=cutoff_hours)
    return sample["settled_selections"] < MIN_SETTLED_FOR_SAMPLE or sample["distinct_jornadas"] < MIN_JORNADAS_FOR_SAMPLE


def drawdown_series(observations, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Extiende `adaptive_capital.performance_curve`: ademas del drawdown
    MAXIMO ya existente, anade el drawdown ACTUAL (desde el ultimo pico) y
    el tiempo bajo el agua (apuestas y jornadas desde el ultimo maximo).
    Nunca recalcula aciertos/ROI/consistencia -- siempre delegado."""
    base = cai.performance_curve(observations)
    if not observations:
        return {**base, "current_drawdown_cents": None, "bets_since_peak": None, "jornadas_since_peak": None}
    trace = peak = 0
    peak_index = 0
    peak_day = betting_day(observations[0].opportunity.kickoff, cutoff_hours)
    for index, row in enumerate(observations):
        trace += row.profit
        if trace >= peak:
            peak, peak_index = trace, index
            peak_day = betting_day(row.opportunity.kickoff, cutoff_hours)
    jornadas_since_peak = len({betting_day(row.opportunity.kickoff, cutoff_hours)
                               for row in observations[peak_index + 1:]} - {peak_day})
    return {**base, "current_drawdown_cents": peak - trace,
            "bets_since_peak": len(observations) - 1 - peak_index,
            "jornadas_since_peak": jornadas_since_peak}


def settled_capital_rows(db, bot_id):
    """Decisiones liquidadas (ganadas/perdidas) de un bot con la banca
    disponible+comprometida justo ANTES de cada una y el beneficio real --
    base propia (no reutiliza `bot_center_arena.settled_observations_for_bots`,
    que no carga estas columnas; nunca se modifica ese fichero) para
    exposicion y crecimiento logaritmico, que si necesitan la banca."""
    return (
        db.query(BotCenterDecision.kickoff_utc, BotCenterDecision.capital_available_before_cents,
                 BotCenterDecision.capital_committed_before_cents, BotCenterDecision.stake_cents,
                 BotSettlement.profit_cents, BotSettlement.settled_at)
        .join(BotSettlement, BotSettlement.decision_id == BotCenterDecision.id)
        .filter(BotCenterDecision.bot_id == bot_id, BotSettlement.status.in_(("won", "lost")))
        .order_by(BotSettlement.settled_at, BotCenterDecision.kickoff_utc)
        .all()
    )


def exposure_metrics(rows, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """% de banca (disponible+comprometida, nunca la reserva protegida, que
    por diseno no esta en riesgo) comprometida simultaneamente -- maximo y
    medio -- y la peor jornada por ese mismo %. Omite filas sin banca
    positiva en vez de inventar un valor."""
    fractions, worst_jornada = [], {}
    for kickoff_utc, available_before, committed_before, stake_cents, _profit, _settled_at in rows:
        base = available_before + committed_before
        if base <= 0:
            continue
        fraction = (committed_before + stake_cents) / base
        fractions.append(fraction)
        day = betting_day(kickoff_utc, cutoff_hours)
        worst_jornada[day] = max(worst_jornada.get(day, 0.), fraction)
    if not fractions:
        return {"max_exposure": None, "avg_exposure": None, "worst_jornada_exposure": None}
    return {"max_exposure": max(fractions), "avg_exposure": sum(fractions) / len(fractions),
            "worst_jornada_exposure": max(worst_jornada.values())}


def log_growth(rows, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Crecimiento logaritmico medio por apuesta y por jornada, usando la
    misma banca (disponible+comprometida antes de la apuesta) que
    `exposure_metrics` como base de calculo. El crecimiento diario es la
    suma de los de sus apuestas (se componen sobre la banca del propio bot,
    nunca se reinterpreta); el resultado es la media de esas jornadas."""
    per_bet, per_jornada = [], defaultdict(float)
    for kickoff_utc, available_before, committed_before, _stake, profit_cents, _settled_at in rows:
        base = available_before + committed_before
        if base <= 0:
            continue
        growth = math.log(1 + profit_cents / base)
        per_bet.append(growth)
        per_jornada[betting_day(kickoff_utc, cutoff_hours)] += growth
    return {
        "mean_log_growth_per_bet": sum(per_bet) / len(per_bet) if per_bet else None,
        "mean_log_growth_per_jornada": sum(per_jornada.values()) / len(per_jornada) if per_jornada else None,
    }


def real_metrics(db, bot, ledger, *, cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Agrega las metricas reales de la Parte 1 para un bot: banca,
    beneficio/ROI, crecimiento, drawdown/tiempo bajo el agua, exposicion y
    tamano de muestra -- siempre solo con liquidaciones reales."""
    from backend.app.services.bot_center_arena import settled_observations_for_bots

    observations = settled_observations_for_bots(db, [bot.id]).get(bot.id, [])
    rows = settled_capital_rows(db, bot.id)
    sample = effective_sample_size(observations, cutoff_hours=cutoff_hours)
    # "roi" llega de `drawdown_series` -> `performance_curve` -> `_performance`
    # (beneficio / volumen apostado): es literalmente el "ROI sobre lo
    # apostado" que pide la Parte 1, nunca se redefine aqui aparte -- una
    # clave "roi" propia en este diccionario pisaria silenciosamente a esa
    # por orden de insercion, asi que no se declara una segunda.
    return {
        "bot_id": bot.id,
        "initial_capital_cents": ledger.initial_capital_cents,
        "current_capital_cents": ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents,
        "net_profit_cents": ledger.realized_profit_cents - ledger.realized_loss_cents,
        **log_growth(rows, cutoff_hours=cutoff_hours),
        **drawdown_series(observations, cutoff_hours=cutoff_hours),
        **exposure_metrics(rows, cutoff_hours=cutoff_hours),
        "sample": sample,
        "insufficient_sample": insufficient_sample(observations, cutoff_hours=cutoff_hours),
    }
