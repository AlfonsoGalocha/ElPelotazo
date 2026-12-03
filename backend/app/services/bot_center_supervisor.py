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
from backend.app.services import adaptive_capital as cai, capital_quality
from backend.app.services.bot_center_arena import prospective_quality, settled_observations_for_bot, settled_observations_for_bots, simulated_loss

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
    quality = capital_quality.observation_quality(observations)
    return quality["brier"], quality["brier_baseline"]


def isolated_dependency(observations):
    return capital_quality.observation_quality(observations)["isolated_dependency"]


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
    return simulated_loss(tuple(observations), initial_capital_cents, SIMULATION_SEED, SIMULATION_PATHS)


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


def evaluate_bot(db, bot, config, ledger, *, now=None, observations=None, cohort=None):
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

    if observations is None:
        observations = settled_observations_for_bot(db, bot.id)
    n = len(observations)
    curve = cai.performance_curve(observations)
    z_full = edge_z_score(observations)
    quality = capital_quality.observation_quality(observations)
    brier, brier_baseline = quality["brier"], quality["brier_baseline"]
    isolated = quality["isolated_dependency"]
    deteriorating, deterioration_z = recent_deterioration(observations)
    loss_probability = _simulate_loss_probability(observations, ledger.initial_capital_cents)

    if cohort is None:
        fingerprint = db.query(BotArenaSnapshot.selection_fingerprint).filter_by(bot_id=bot.id, period="cumulative").scalar()
        group_size = correlated_group_size(db, bot.id, fingerprint)
        elite_milestone = db.query(BotMilestoneReport).filter_by(bot_id=bot.id, milestone=MIN_ELITE_N).one_or_none()
    else:
        fingerprints, group_sizes, milestones = cohort
        fingerprint = fingerprints.get(bot.id)
        group_size = group_sizes.get(fingerprint, 0) - int(bool(fingerprint) and bot.status == "active")
        elite_milestone = milestones.get(bot.id)
    adjustment = correlation_adjustment(group_size)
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
        "capital_quality": prospective_quality(observations, ledger.initial_capital_cents,
                                               ledger.initial_capital_cents + sum(row.profit for row in observations)),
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
    from sqlalchemy import func

    from backend.app.db.models.bot_center import BotCenterDecision, BotSettlement

    enough_results = db.query(BotCenterDecision.bot_id).join(
        BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
    ).filter(BotSettlement.status.in_(("won", "lost"))).group_by(BotCenterDecision.bot_id).having(
        func.count() >= min(cai.MILESTONES),
    ).subquery()
    ledgers = db.query(BotLedger).join(enough_results, enough_results.c.bot_id == BotLedger.bot_id).order_by(BotLedger.bot_id).all()
    created = 0
    for start in range(0, len(ledgers), 100):
        batch = ledgers[start:start + 100]
        ids = [ledger.bot_id for ledger in batch]
        already = set(db.query(BotMilestoneReport.bot_id, BotMilestoneReport.milestone).filter(
            BotMilestoneReport.bot_id.in_(ids),
        ).all())
        histories = settled_observations_for_bots(db, ids)
        payload = []
        for ledger in batch:
            observations = histories[ledger.bot_id]
            for milestone in cai.MILESTONES:
                if len(observations) < milestone or (ledger.bot_id, milestone) in already:
                    continue
                subset = observations[:milestone]
                curve = cai.performance_curve(subset)
                loss_probability = _simulate_loss_probability(subset, ledger.initial_capital_cents)
                report = {"milestone": milestone, "n": milestone, **curve, "simulated_loss_probability": loss_probability,
                          "validated": False}
                payload.append(dict(bot_id=ledger.bot_id, milestone=milestone, reached_at=subset[-1].at,
                                    settled_count_at_milestone=milestone, report=report))
        if payload:
            db.execute(insert(BotMilestoneReport).values(payload).on_conflict_do_nothing(
                index_elements=["bot_id", "milestone"],
            ))
            created += len(payload)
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
    from collections import Counter

    fingerprints = dict(db.query(BotArenaSnapshot.bot_id, BotArenaSnapshot.selection_fingerprint).filter_by(
        period="cumulative",
    ))
    group_sizes = Counter(f for f, in db.query(BotArenaSnapshot.selection_fingerprint).join(
        Bot, Bot.id == BotArenaSnapshot.bot_id,
    ).filter(BotArenaSnapshot.period == "cumulative", Bot.status == "active") if f)
    evaluated = 0
    bots = query.order_by(Bot.id).all()
    for start in range(0, len(bots), 100):
        batch = bots[start:start + 100]
        ids = [bot.id for bot, _, _ in batch]
        observations = settled_observations_for_bots(db, ids)
        milestones = {row.bot_id: row for row in db.query(BotMilestoneReport).filter(
            BotMilestoneReport.bot_id.in_(ids), BotMilestoneReport.milestone == MIN_ELITE_N,
        )}
        payloads = []
        for bot, config, ledger in batch:
            _, payload = evaluate_bot(db, bot, config, ledger, now=now, observations=observations[bot.id],
                                      cohort=(fingerprints, group_sizes, milestones))
            payloads.append(dict(run_at=now, scope=f"bot:{bot.id}", report_type="state_classification",
                                 payload=payload, created_at=now))
        db.execute(insert(SupervisorReport), payloads)
        evaluated += len(payloads)
    db.flush()
    return evaluated


def latest_states(db, *, states=None, strategy=None, band=None, capital_method=None, capital_family=None,
                  q=None, sort_by="recent", order="desc", page=1, page_size=25):
    """Page the persisted evaluation in SQL, after global filtering and ordering."""
    from sqlalchemy import func

    from backend.app.services.bot_center_listing import filter_capital_method, paginate, search_bots, with_latest_report

    query = db.query(SupervisorReport, Bot, BotConfig).select_from(Bot).join(
        BotConfig, BotConfig.id == Bot.current_config_id,
    )
    query = with_latest_report(query, db, required=True)
    payload = SupervisorReport.payload
    if states:
        query = query.filter(payload["state"].as_string().in_(states))
    for column, value in ((BotConfig.strategy, strategy), (BotConfig.band, band),
                          (BotConfig.capital_method, capital_family)):
        if value:
            query = query.filter(column == value)
    query = search_bots(filter_capital_method(query, capital_method), q)
    evidence = payload["z_full"].as_float() - func.coalesce(payload["correlation_adjustment"].as_float(), 0.)
    by = {"recent": SupervisorReport.run_at, "evidence": evidence,
          "sample": payload["n"].as_integer(), "name": func.lower(BotConfig.name)}[sort_by]
    data = paginate(query.order_by((by.asc() if order == "asc" else by.desc()).nulls_last(), Bot.id), page, page_size)
    return data["total"], data["rows"]
