"""Centro de Bots: Supervisor estadistico, hitos y clasificacion (Fase 4).

Principio rector (spec 5 del encargo): nunca elegir un bot solo por el
beneficio acumulado. Este modulo solo LEE decisiones ya liquidadas
(`bot_center_arena.settled_observations_for_bot`, nunca recalcula esa
query) y clasifica cada bot en uno de 7 estados con umbrales DOCUMENTADOS
(nunca magicos) que respetan las reglas de la skill
`sports-prediction-research` del proyecto:
- Nunca declarar superioridad sin validacion fuera de muestra (el estado
  `elite` exige evidencia tambien en las liquidaciones POSTERIORES al hito
  de 500, no solo en el historico completo con el que ya se sabia que
  pintaba bien).
- Nunca evaluar solo por ROI/accuracy -- se mide tambien calibracion
  (Brier score contra su propio acierto medio como referencia ingenua).
- Documentar siempre el tamano de muestra (`n` viaja en todo informe).
- No confundir correlacion con causalidad: con cientos de bots evaluados a
  la vez, muchos "significativos" lo seran por azar puro -- el umbral de
  significancia sube con `correlated_group_size` (bots activos con la
  MISMA huella de seleccion que este, ya calculada por la Arena).

`BotMilestoneReport` es append-only por hito (nunca se recalcula uno ya
escrito, `validated` siempre `False`); `SupervisorReport` es una serie
temporal append-only (cada ejecucion es una fila nueva, nunca un UPDATE).
"""

from __future__ import annotations

import datetime as dt
import math
import statistics

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.app.db.models.bot_center import (
    Bot, BotArenaSnapshot, BotConfig, BotLedger, BotMilestoneReport, SupervisorReport,
)
from backend.app.services import adaptive_capital as cai
from backend.app.services.bot_center_arena import settled_observations_for_bot

STATES = (
    "experimental", "en_observacion", "prometedor", "candidato_elite", "elite", "en_deterioro", "archivado",
)

# Umbrales heuristicos, documentados aqui (nunca un numero concreto de
# partidos "garantiza" rentabilidad futura, spec 5) -- ajustables sin tocar
# la logica si la evidencia empirica pide recalibrarlos.
MIN_OBSERVATION_N = 50
MIN_PROMISING_N = 100
MIN_CANDIDATE_N = 300
MIN_ELITE_N = 500
Z_PROMISING = 1.0       # debilmente sugestivo, nunca "significativo".
Z_CANDIDATE = 1.645     # ~95% a una cola.
Z_ELITE = 2.33          # ~99% a una cola, EXIGIDO tambien fuera de muestra.
MAX_ELITE_DRAWDOWN_RATIO = 0.5
ISOLATED_DEPENDENCY_FRACTION = 0.5  # una sola liquidacion no puede explicar >50% del beneficio neto.
DETERIORATION_Z = 1.645
SIMULATION_PATHS = 2000
SIMULATION_SEED = 20261204
MILESTONE_LOCK_ID = 391780304
SUPERVISOR_LOCK_ID = 391780305


def _insert(db):
    return pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _returns(observations):
    return [row.profit / row.stake for row in observations if row.stake]


def edge_z_score(observations):
    """z de una cola para "el retorno medio por apuesta es > 0". `None` sin
    evidencia suficiente -- nunca una significancia inventada."""
    returns = _returns(observations)
    n = len(returns)
    if n < 2:
        return None
    stdev = statistics.pstdev(returns)
    if stdev == 0:
        return None
    return statistics.fmean(returns) / (stdev / math.sqrt(n))


def calibration(observations):
    """Brier score del bot vs. un baseline ingenuo (su propio acierto medio
    constante) -- nunca evaluar solo por ROI/accuracy (regla de la skill)."""
    if not observations:
        return None, None
    outcomes = [1.0 if row.won else 0.0 for row in observations]
    probabilities = [row.opportunity.probability for row in observations]
    brier = statistics.fmean((p - o) ** 2 for p, o in zip(probabilities, outcomes))
    hit_rate = statistics.fmean(outcomes)
    brier_baseline = statistics.fmean((hit_rate - o) ** 2 for o in outcomes)
    return brier, brier_baseline


def isolated_dependency(observations):
    """Spec 5 "dependencia de resultados aislados": una sola liquidacion
    nunca puede sostener, ella sola, mas de la mitad del beneficio neto."""
    if not observations:
        return False
    net_profit = sum(row.profit for row in observations)
    if net_profit <= 0:
        return False
    return max(row.profit for row in observations) > ISOLATED_DEPENDENCY_FRACTION * net_profit


def recent_deterioration(observations):
    """Generaliza la senal ya usada en `adaptive_capital.allocate`
    (`deterioration`/`historical_drawdown`): compara el retorno medio
    reciente contra el historico previo con el mismo tipo de z-score que
    `edge_z_score`, nunca un numero fijo de partidos "malos" arbitrario."""
    n = len(observations)
    if n < MIN_OBSERVATION_N:
        return False, None
    recent_n = max(20, n // 5)
    recent, historical = observations[-recent_n:], observations[:-recent_n]
    recent_returns, historical_returns = _returns(recent), _returns(historical)
    if len(recent_returns) < 5 or len(historical_returns) < 10:
        return False, None
    historical_sd = statistics.pstdev(historical_returns)
    if historical_sd == 0:
        return False, None
    z = (statistics.fmean(historical_returns) - statistics.fmean(recent_returns)) \
        / (historical_sd / math.sqrt(len(recent_returns)))
    return z > DETERIORATION_Z, z


def correlation_adjustment(group_size):
    """Correccion heuristica por comparaciones multiples (spec 4/5) --
    NUNCA un control riguroso de FDR, solo exige mas evidencia cuanto mas
    bots activos miran exactamente las mismas apuestas."""
    return math.sqrt(2 * math.log(group_size)) if group_size and group_size > 1 else 0.0


def correlated_group_size(db, bot_id, fingerprint):
    """Lee la huella ya calculada por la Arena (`BotArenaSnapshot`,
    Fase 3) -- nunca recalcula el conjunto de selecciones aqui. `0` si la
    Arena aun no tiene snapshot `cumulative` para este bot (nunca penaliza
    por falta de dato)."""
    if not fingerprint:
        return 0
    return (
        db.query(BotArenaSnapshot.bot_id).join(Bot, Bot.id == BotArenaSnapshot.bot_id)
        .filter(BotArenaSnapshot.period == "cumulative", BotArenaSnapshot.selection_fingerprint == fingerprint,
               BotArenaSnapshot.bot_id != bot_id, Bot.status == "active")
        .count()
    )


def _simulate_loss_probability(observations, initial_capital_cents):
    """Monte Carlo acotado (mismo motor que `adaptive_capital.simulate`,
    duplicando SOLO el adaptador de ticket que ya usa
    `bot_center_arena._simulate_risk` -- lo mantengo local en vez de
    extraerlo a `adaptive_capital.py` porque esa fila esta siendo editada en
    paralelo por otra sesion en este momento; ver nota de concurrencia del
    plan de la Fase 4)."""
    if len(observations) < 20:
        return None
    tickets = [{
        "match_id": row.opportunity.match_id, "league": row.opportunity.league,
        "kickoff": row.opportunity.kickoff.isoformat(), "decision_at": row.at, "settled_at": row.at,
        "status": "won" if row.won else "lost", "stake_cents": row.stake, "price": row.opportunity.price,
        "adaptive": {"p_adapted": row.opportunity.probability,
                     "posterior_sigma": math.sqrt(max(.01, min(.99, row.opportunity.probability))
                                                   * (1 - max(.01, min(.99, row.opportunity.probability))) / 25)},
    } for row in observations]
    result = cai.simulate(tickets, initial_capital_cents, SIMULATION_SEED, SIMULATION_PATHS)
    return None if result.get("insufficient_data") else result["probability_of_loss"]


def _classify(*, n, z_full, z_out_of_sample, gates_ok, drawdown_ratio, adjustment):
    if n < MIN_OBSERVATION_N:
        return "experimental"
    if n < MIN_PROMISING_N or z_full is None or z_full <= Z_PROMISING:
        return "en_observacion"
    if n < MIN_CANDIDATE_N or z_full <= Z_CANDIDATE + adjustment or not gates_ok:
        return "prometedor"
    meets_elite = (
        n >= MIN_ELITE_N and z_full > Z_ELITE + adjustment and z_out_of_sample is not None
        and z_out_of_sample > Z_ELITE + adjustment and gates_ok
        and (drawdown_ratio is None or drawdown_ratio <= MAX_ELITE_DRAWDOWN_RATIO)
    )
    return "elite" if meets_elite else "candidato_elite"


def evaluate_bot(db, bot, config, ledger, *, now=None):
    """Devuelve `(state, payload)`. `archivado` y `en_deterioro` tienen
    prioridad sobre el arbol de evidencia -- un bot `elite` puede caer a
    `en_deterioro`, nunca al reves automaticamente."""
    now = _now(now)
    if bot.status == "archived":
        return "archivado", {
            "state": "archivado", "n": None,
            "reason": "bot archivado -- conserva su historial, ya no emite decisiones nuevas",
            "evaluated_at": now.isoformat(),
        }

    observations = settled_observations_for_bot(db, bot.id)
    n = len(observations)
    curve = cai.performance_curve(observations)
    z_full = edge_z_score(observations)
    brier, brier_baseline = calibration(observations)
    isolated = isolated_dependency(observations)
    deteriorating, deterioration_z = recent_deterioration(observations)
    loss_probability = _simulate_loss_probability(observations, ledger.initial_capital_cents)

    fingerprint = (
        db.query(BotArenaSnapshot.selection_fingerprint)
        .filter_by(bot_id=bot.id, period="cumulative").scalar()
    )
    group_size = correlated_group_size(db, bot.id, fingerprint)
    adjustment = correlation_adjustment(group_size)

    # El hito de referencia fuera de muestra es el mismo `MIN_ELITE_N`
    # (nunca un numero separado) -- asi "evidencia suficiente para elite"
    # y "donde empieza el fuera de muestra" son siempre la misma barrera.
    elite_milestone = db.query(BotMilestoneReport).filter_by(bot_id=bot.id, milestone=MIN_ELITE_N).one_or_none()
    z_out_of_sample = None
    if elite_milestone is not None:
        post_milestone = [row for row in observations if row.at > elite_milestone.reached_at]
        z_out_of_sample = edge_z_score(post_milestone)

    gates_ok = not isolated and (brier is None or brier_baseline is None or brier <= brier_baseline)
    drawdown_ratio = curve["max_drawdown_cents"] / max(1, config.initial_capital_cents) if n else None

    if deteriorating:
        state = "en_deterioro"
    else:
        state = _classify(
            n=n, z_full=z_full, z_out_of_sample=z_out_of_sample, gates_ok=gates_ok,
            drawdown_ratio=drawdown_ratio, adjustment=adjustment,
        )

    payload = {
        "state": state, "n": n, "z_full": z_full, "z_out_of_sample": z_out_of_sample,
        "z_required_candidate": Z_CANDIDATE + adjustment, "z_required_elite": Z_ELITE + adjustment,
        "brier": brier, "brier_baseline": brier_baseline, "isolated_dependency": isolated,
        "correlated_group_size": group_size, "correlation_adjustment": adjustment,
        "max_drawdown_cents": curve["max_drawdown_cents"] if n else None, "drawdown_ratio": drawdown_ratio,
        "roi": curve["roi"], "hit_rate": curve["accuracy"], "consistency": curve["consistency"],
        "deteriorating": deteriorating, "deterioration_z": deterioration_z,
        "simulated_loss_probability": loss_probability, "evaluated_at": now.isoformat(),
    }
    return state, payload


def compute_due_milestones(db, now=None):
    """Congela un informe por bot+hito la PRIMERA vez que lo alcanza --
    sobre el primer `milestone` de observaciones cronologicas exactamente
    (nunca sobre el historico completo), `validated` siempre `False`.
    Idempotente: `on_conflict_do_nothing` sobre `uq_bot_milestone_once_per_bot`."""
    now = _now(now)
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": MILESTONE_LOCK_ID})
    insert = _insert(db)
    already = {(bid, m) for bid, m in db.query(BotMilestoneReport.bot_id, BotMilestoneReport.milestone)}
    created = 0
    for bot, ledger in db.query(Bot, BotLedger).join(BotLedger, BotLedger.bot_id == Bot.id).all():
        observations = settled_observations_for_bot(db, bot.id)
        n = len(observations)
        for milestone in cai.MILESTONES:
            if n < milestone or (bot.id, milestone) in already:
                continue
            subset = observations[:milestone]
            curve = cai.performance_curve(subset)
            loss_probability = _simulate_loss_probability(subset, ledger.initial_capital_cents)
            report = {
                "milestone": milestone, "n": milestone, **curve, "simulated_loss_probability": loss_probability,
                "validated": False,
            }
            db.execute(insert(BotMilestoneReport).values(
                bot_id=bot.id, milestone=milestone, reached_at=subset[-1].at,
                settled_count_at_milestone=milestone, report=report,
            ).on_conflict_do_nothing(index_elements=["bot_id", "milestone"]))
            already.add((bot.id, milestone))
            created += 1
    db.flush()
    return created


def run_supervisor(db, *, bot_ids=None, now=None):
    """Clasifica bots y escribe una fila NUEVA de `SupervisorReport` por
    bot (serie temporal append-only -- cada ejecucion es una observacion
    trazable, nunca se sobrescribe la anterior)."""
    now = _now(now)
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": SUPERVISOR_LOCK_ID})
    insert = _insert(db)
    query = db.query(Bot, BotConfig, BotLedger).join(BotConfig, BotConfig.id == Bot.current_config_id) \
        .join(BotLedger, BotLedger.bot_id == Bot.id)
    if bot_ids is not None:
        query = query.filter(Bot.id.in_(bot_ids))
    evaluated = 0
    for bot, config, ledger in query.all():
        state, payload = evaluate_bot(db, bot, config, ledger, now=now)
        db.execute(insert(SupervisorReport).values(
            run_at=now, scope=f"bot:{bot.id}", report_type="state_classification", payload=payload, created_at=now,
        ))
        evaluated += 1
    db.flush()
    return evaluated


def latest_states(db, *, states=None, strategy=None, band=None, capital_method=None, page=1, page_size=25):
    """El ULTIMO `SupervisorReport` por bot (subquery `max(run_at)` agrupado
    por `scope`, mismo patron que usa `/bot-center/arena` para "ultimo
    periodo por bot") -- nunca recalcula, solo lee lo que ya escribio
    `run_supervisor`. El filtro por estado se aplica en Python (nunca sobre
    JSON crudo en SQL: la sintaxis de acceso a JSON difiere entre
    PostgreSQL y SQLite, y este proyecto corre pruebas sobre ambos)."""
    from sqlalchemy import func

    latest = (
        db.query(SupervisorReport.scope, func.max(SupervisorReport.run_at).label("run_at"))
        .filter(SupervisorReport.report_type == "state_classification", SupervisorReport.scope.like("bot:%"))
        .group_by(SupervisorReport.scope).subquery()
    )
    reports = (
        db.query(SupervisorReport)
        .join(latest, (latest.c.scope == SupervisorReport.scope) & (latest.c.run_at == SupervisorReport.run_at))
        .filter(SupervisorReport.report_type == "state_classification").all()
    )
    by_bot_id = {int(report.scope.split(":", 1)[1]): report for report in reports}
    if not by_bot_id:
        return 0, []
    bots_query = db.query(Bot, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id) \
        .filter(Bot.id.in_(by_bot_id))
    if strategy:
        bots_query = bots_query.filter(BotConfig.strategy == strategy)
    if band:
        bots_query = bots_query.filter(BotConfig.band == band)
    if capital_method:
        bots_query = bots_query.filter(BotConfig.capital_method == capital_method)
    rows = []
    for bot, config in bots_query.all():
        report = by_bot_id[bot.id]
        if states and report.payload.get("state") not in states:
            continue
        rows.append((report, bot, config))
    rows.sort(key=lambda item: item[0].run_at, reverse=True)
    total = len(rows)
    start = (page - 1) * page_size
    return total, rows[start:start + page_size]
