"""Centro de Bots: Arena (Fase 3) -- clasificaciones materializadas.

Principio rector (seccion 9 del encargo): nunca recalcular todo el historico
de un bot en cada peticion HTTP. Este modulo solo se invoca desde un job
periodico (`refresh-bot-arena`, ver `cli.py`); `bot_center.py` (rutas) solo
LEE `BotArenaSnapshot`, nunca recalcula sobre `BotCenterDecision` en caliente.

Reutiliza, en vez de reimplementar:
- `adaptive_capital.Opportunity`/`Observation`/`performance_curve` (recuento
  de aciertos/ROI y la curva de drawdown cronologico, generalizada para
  cualquier bot, no solo los que usan `capital_method="cai"`).
- `adaptive_capital.simulate` (Monte Carlo ya implementado: probabilidad de
  perdida, CVaR, percentiles) -- se le pasa un ticket por decision liquidada
  con `p_adapted` = probabilidad propia de la decision (no una reinterpretada)
  y una `posterior_sigma` por defecto cuando el bot no es CAI (misma formula
  que usa `adaptive_capital._posterior` con evidencia nula).

Nunca lee partidos con `kickoff_utc > now` ni decisiones no liquidadas para
las metricas de riesgo (seccion 10: "ausencia de informacion futura") -- solo
`BotSettlement` ya insertado por `bot_center_engine.settle_bot_center_due`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import statistics
from collections import defaultdict
from functools import lru_cache
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import joinedload, load_only

from backend.app.db.models.bot_center import Bot, BotArenaSnapshot, BotCenterDecision, BotLedger, BotSettlement
from backend.app.db.models.matches import Match
from backend.app.services import adaptive_capital as cai, capital_quality

PERIODS = ("daily", "weekly", "monthly", "cumulative")
CUMULATIVE_PERIOD_START = dt.datetime(1970, 1, 1)
MIN_SETTLED_FOR_SIMULATION = 20
SIMULATION_PATHS = 2000
SIMULATION_SEED = 20261203


def _insert(db):
    return pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _default_sigma(probability):
    """Misma formula que `adaptive_capital._posterior` con evidencia nula
    (`total=0`) -- nunca una constante inventada aparte."""
    p = max(.01, min(.99, probability))
    return math.sqrt(p * (1 - p) / 25)


def _selected_decisions_for_bot(db, bot_id):
    """Todas las decisiones `selected` del bot (liquidadas o no) -- usado
    solo para la huella de seleccion (spec 4, incluye las aun pendientes)."""
    return (
        db.query(BotCenterDecision.match_id, BotCenterDecision.market)
        .filter(BotCenterDecision.bot_id == bot_id, BotCenterDecision.decision == "selected")
        .all()
    )


def _selection_fingerprint(decisions):
    keys = sorted(f"{match_id}:{market}" for match_id, market in decisions)
    if not keys:
        return None
    return hashlib.sha256("|".join(keys).encode()).hexdigest()[:32]


def settled_observations_for_bots(db, bot_ids):
    rows = db.query(BotCenterDecision, BotSettlement, Match).join(
        BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
    ).join(Match, Match.id == BotCenterDecision.match_id).options(
        load_only(BotCenterDecision.id, BotCenterDecision.bot_id, BotCenterDecision.match_id, BotCenterDecision.market,
                  BotCenterDecision.kickoff_utc, BotCenterDecision.probability, BotCenterDecision.odds_price,
                  BotCenterDecision.stake_cents),
        load_only(BotSettlement.decision_id, BotSettlement.settled_at, BotSettlement.status, BotSettlement.profit_cents),
        load_only(Match.id, Match.competition_id), joinedload(Match.competition),
    ).filter(
        BotCenterDecision.bot_id.in_(bot_ids), BotSettlement.status.in_(("won", "lost")),
    ).order_by(BotCenterDecision.bot_id, BotSettlement.settled_at, BotCenterDecision.match_id, BotCenterDecision.id)
    observations = defaultdict(list)
    for decision, settlement, match in rows:
        opportunity = cai.Opportunity(
            decision.match_id, match.competition.code, decision.market, decision.kickoff_utc,
            decision.probability, decision.odds_price,
        )
        observations[decision.bot_id].append(cai.Observation(
            opportunity, settlement.settled_at, settlement.status == "won", decision.stake_cents,
            settlement.profit_cents,
        ))
    return observations


def settled_observations_for_bot(db, bot_id):
    return settled_observations_for_bots(db, [bot_id])[bot_id]


def prospective_quality(observations, opening, final):
    if not observations:
        return None
    days = defaultdict(int)
    madrid = ZoneInfo("Europe/Madrid")
    for row in observations:
        days[row.at.replace(tzinfo=dt.timezone.utc).astimezone(madrid).date()] += row.profit
    _, growth = capital_quality.growth_score(opening, final, days.values())
    parts = dict.fromkeys(capital_quality.COMPONENTS)
    parts["growth"] = growth
    if len(days) >= 2:
        parts["consistency"] = 100 * sum(value > 0 for value in days.values()) / len(days)
    return {**capital_quality.grade(parts, capital_quality.DEFAULT_WEIGHTS), "version": capital_quality.VERSION}


def _period_bucket(at, period):
    if period == "daily":
        return dt.datetime(at.year, at.month, at.day)
    if period == "weekly":
        monday = at - dt.timedelta(days=at.weekday())
        return dt.datetime(monday.year, monday.month, monday.day)
    if period == "monthly":
        return dt.datetime(at.year, at.month, 1)
    return CUMULATIVE_PERIOD_START


def _period_rows(observations):
    """Agregados por periodo (beneficio/ROI/aciertos/muestra) a partir de un
    unico recorrido cronologico -- nunca un numero de riesgo (drawdown,
    estabilidad...) por periodo: esas metricas solo tienen sentido sobre la
    trayectoria completa, se guardan unicamente en `cumulative`."""
    rows: dict[tuple[str, dt.datetime], dict] = {}
    for period in ("daily", "weekly", "monthly"):
        bucket: dict = {}
        running = 0
        # `observations` ya viene ordenado cronologicamente (settled_at) --
        # el running total al cerrar cada cubo es el capital de fin de
        # periodo, nunca el total final de hoy aplicado a periodos pasados.
        for row in observations:
            running += row.profit
            key = _period_bucket(row.at, period)
            agg = bucket.setdefault(key, {"settled_count": 0, "net_profit_cents": 0, "wins": 0, "stake": 0})
            agg["settled_count"] += 1
            agg["net_profit_cents"] += row.profit
            agg["wins"] += int(row.won)
            agg["stake"] += row.stake
            agg["running_profit_cents"] = running
        for key, agg in bucket.items():
            rows[(period, key)] = {
                "settled_count": agg["settled_count"], "net_profit_cents": agg["net_profit_cents"],
                "running_profit_cents": agg["running_profit_cents"],
                "roi": agg["net_profit_cents"] / agg["stake"] if agg["stake"] else None,
                "hit_rate": agg["wins"] / agg["settled_count"] if agg["settled_count"] else None,
            }
    cumulative_profit = sum(row.profit for row in observations)
    return rows, cumulative_profit


@lru_cache(maxsize=256)
def simulated_loss(observations, initial_capital_cents, seed, paths):
    if len(observations) < MIN_SETTLED_FOR_SIMULATION:
        return None
    tickets = [{
        "match_id": row.opportunity.match_id, "league": row.opportunity.league,
        "kickoff": row.opportunity.kickoff.isoformat(), "decision_at": row.at, "settled_at": row.at,
        "status": "won" if row.won else "lost", "stake_cents": row.stake, "price": row.opportunity.price,
        "adaptive": {"p_adapted": row.opportunity.probability, "posterior_sigma": _default_sigma(row.opportunity.probability)},
    } for row in observations]
    result = cai.simulate(tickets, initial_capital_cents, seed, paths, include_stress=False)
    return None if result.get("insufficient_data") else result["probability_of_loss"]


def _simulate_risk(observations, initial_capital_cents):
    loss = simulated_loss(tuple(observations), initial_capital_cents, SIMULATION_SEED, SIMULATION_PATHS)
    if loss is None:
        return None, None
    mean_return = statistics.fmean(row.profit / row.stake for row in observations if row.stake)
    stdev_return = statistics.pstdev(row.profit / row.stake for row in observations if row.stake)
    risk_adjusted = mean_return / stdev_return if stdev_return else None
    return loss, risk_adjusted


def compute_bot_snapshots(db, bot, ledger, *, now=None, decisions=None, observations=None):
    """Filas (sin persistir) para un bot: una por periodo con datos, mas
    siempre la fila `cumulative` (aunque este vacia -- `settled_count=0`
    sigue siendo informacion real, nunca se omite)."""
    now = _now(now)
    if decisions is None:
        decisions = _selected_decisions_for_bot(db, bot.id)
    fingerprint = _selection_fingerprint(decisions)
    if observations is None:
        observations = settled_observations_for_bot(db, bot.id)
    period_aggregates, cumulative_profit = _period_rows(observations)
    curve = cai.performance_curve(observations)
    loss_probability, risk_adjusted = _simulate_risk(tuple(observations), ledger.initial_capital_cents)
    equity_cents = ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents
    # Sin liquidaciones, "estabilidad perfecta" seria un numero inventado --
    # se deja `None` y `settled_count=0` ya transmite la falta de evidencia.
    stability = (1 / (1 + curve["max_drawdown_cents"] / max(1, ledger.initial_capital_cents))
                if curve["n"] else None)
    max_drawdown = curve["max_drawdown_cents"] if curve["n"] else None

    rows = [{
        "period": "cumulative", "period_start": CUMULATIVE_PERIOD_START, "settled_count": curve["n"],
        "net_profit_cents": cumulative_profit, "final_capital_cents": equity_cents, "roi": curve["roi"],
        "hit_rate": curve["accuracy"], "max_drawdown_cents": max_drawdown, "stability": stability,
        "quality": prospective_quality(observations, ledger.initial_capital_cents, equity_cents),
        "risk_adjusted_return": risk_adjusted, "simulated_loss_probability": loss_probability,
        "consistency": curve["consistency"], "selection_fingerprint": fingerprint, "computed_at": now,
    }]
    for (period, period_start), agg in period_aggregates.items():
        rows.append({
            "period": period, "period_start": period_start, "settled_count": agg["settled_count"],
            "net_profit_cents": agg["net_profit_cents"],
            "final_capital_cents": ledger.initial_capital_cents + agg["running_profit_cents"], "roi": agg["roi"],
            "hit_rate": agg["hit_rate"], "max_drawdown_cents": None, "stability": None,
            "risk_adjusted_return": None, "simulated_loss_probability": None, "consistency": None, "quality": None,
            "selection_fingerprint": fingerprint, "computed_at": now,
        })
    return rows


def refresh_arena_snapshots(db, *, bot_ids=None, now=None):
    """Recalcula y hace UPSERT de las filas de la Arena para los bots
    pedidos (o todos) -- nunca lee `Match` con `kickoff_utc > now`, solo
    decisiones ya liquidadas via `BotSettlement`."""
    now = _now(now)
    insert = _insert(db)
    query = db.query(Bot, BotLedger).join(BotLedger, BotLedger.bot_id == Bot.id)
    if bot_ids is not None:
        query = query.filter(Bot.id.in_(bot_ids))
    updated = 0
    bots = query.order_by(Bot.id).all()
    for start in range(0, len(bots), 100):
        batch = bots[start:start + 100]
        ids = [bot.id for bot, _ in batch]
        decisions = defaultdict(list)
        for bot_id, match_id, market in db.query(BotCenterDecision.bot_id, BotCenterDecision.match_id,
                                                 BotCenterDecision.market).filter(
            BotCenterDecision.bot_id.in_(ids), BotCenterDecision.decision == "selected",
        ):
            decisions[bot_id].append((match_id, market))
        observations = settled_observations_for_bots(db, ids)
        payload = [dict(bot_id=bot.id, **row) for bot, ledger in batch for row in compute_bot_snapshots(
            db, bot, ledger, now=now, decisions=decisions[bot.id], observations=observations[bot.id],
        )]
        # Bound statement size for PostgreSQL and SQLite.
        for offset in range(0, len(payload), 200):
            rows = payload[offset:offset + 200]
            statement = insert(BotArenaSnapshot).values(rows)
            db.execute(statement.on_conflict_do_update(
                index_elements=["bot_id", "period", "period_start"],
                set_={key: getattr(statement.excluded, key) for key in rows[0]
                      if key not in ("bot_id", "period", "period_start")},
            ))
        updated += len(payload)
    db.flush()
    return updated
