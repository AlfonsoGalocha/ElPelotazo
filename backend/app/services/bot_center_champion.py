"""Centro de Bots: Campeon-Aspirante por categoria (Fase 5, seccion 6).

Principio rector: nunca sustituir un campeon por una sola mala/buena
jornada, y nunca elegir campeon exclusivamente por resultados
retrospectivos. Esto se cumple por construccion de dos formas:

1. Este modulo solo LEE el ULTIMO `SupervisorReport` por bot
   (`bot_center_supervisor.latest_states`, nunca reclasifica aqui) -- ese
   estado ya es la salida de una serie temporal con sus propias reglas de
   deterioro/fuera-de-muestra, no un resultado individual.
2. Un aspirante solo puede coronarse si ha sostenido
   `elite`/`candidato_elite` de forma CONTINUADA durante al menos
   `CHALLENGE_MIN_DAYS` (ver `_tier_entry_at`) -- alcanzar el estado hoy
   mismo nunca basta.

`category = f"{strategy}:{band}:{market_scope}"`: bots que responden a la
misma pregunta de prediccion, comparables entre si (spec 4). `ChampionRecord`
es append-only real: UNA fila por categoria en CADA ejecucion, incluso sin
cambios (`status="unchanged"`), para conservar "fechas de evaluacion".
"""

from __future__ import annotations

import datetime as dt

from backend.app.db.models.bot_center import ChampionRecord
from backend.app.services.bot_center_supervisor import latest_states

# Siguiente en la secuencia de locks ya documentada en bot_center_engine.py/
# bot_center_supervisor.py (391780300-305 ya en uso).
CHAMPION_LOCK_ID = 391780306
CHALLENGE_MIN_DAYS = 14   # un aspirante debe sostener elite/candidato_elite AL MENOS este tiempo antes de coronarse.
CHAMPION_MARGIN = 0.5     # un aspirante debe superar al campeon por este margen de evidencia (no por ruido).
CHALLENGER_STATES = ("elite", "candidato_elite")
DEMOTION_STATES = ("en_deterioro", "archivado")


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def category_key(strategy, band, market_scope):
    return f"{strategy}:{band}:{market_scope}"


def _evidence_score(payload):
    """z fuera de muestra si existe, si no z del historico completo,
    penalizado por el mismo ajuste de comparaciones multiples que ya
    calculo el Supervisor -- nunca una metrica nueva aparte."""
    z = payload.get("z_out_of_sample")
    if z is None:
        z = payload.get("z_full")
    if z is None:
        return None
    return z - (payload.get("correlation_adjustment") or 0.0)


def _tier_entry_at(db, bot_id, states):
    """Momento en que el bot entro en su racha ACTUAL dentro de `states`
    (recorrido cronologico completo de su `SupervisorReport`) -- `None` si
    no esta en `states` ahora mismo. Alcanzar el estado hoy mismo da un
    `entry_at` de hoy, que nunca cumple `CHALLENGE_MIN_DAYS`."""
    from backend.app.db.models.bot_center import SupervisorReport

    reports = (
        db.query(SupervisorReport).filter(SupervisorReport.scope == f"bot:{bot_id}",
                                          SupervisorReport.report_type == "state_classification")
        .order_by(SupervisorReport.run_at.asc()).all()
    )
    entry = None
    for report in reports:
        if report.payload.get("state") in states:
            if entry is None:
                entry = report.run_at
        else:
            entry = None
    return entry


def run_champion_evaluation(db, *, now=None):
    now = _now(now)
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": CHAMPION_LOCK_ID})

    _, rows = latest_states(db, page=1, page_size=100_000)
    by_category: dict[str, list] = {}
    for report, bot, config in rows:
        by_category.setdefault(category_key(config.strategy, config.band, config.market_scope), []).append(
            (report, bot, config),
        )

    created = 0
    for category, entries in by_category.items():
        previous = (
            db.query(ChampionRecord).filter_by(category=category)
            .order_by(ChampionRecord.decided_at.desc()).first()
        )
        previous_champion_id = previous.bot_id if previous else None
        window_start = previous.decided_at if previous else min(r.run_at for r, _, _ in entries)

        considered = []
        best_eligible_id, best_score = None, None
        for report, bot, config in entries:
            if bot.id == previous_champion_id:
                continue
            state = report.payload.get("state")
            if state not in CHALLENGER_STATES:
                continue
            score = _evidence_score(report.payload)
            entry_at = _tier_entry_at(db, bot.id, CHALLENGER_STATES)
            sustained_days = (now - entry_at).days if entry_at else 0
            eligible = entry_at is not None and sustained_days >= CHALLENGE_MIN_DAYS and score is not None
            considered.append({
                "bot_id": bot.id, "state": state, "evidence_score": score, "sustained_days": sustained_days,
                "eligible": eligible,
                "reason_not_promoted": None if eligible else (
                    f"solo {sustained_days} dias sosteniendo el estado, exige {CHALLENGE_MIN_DAYS}"
                    if entry_at is not None else "sin racha continuada detectable"
                ),
            })
            if eligible and (best_score is None or score > best_score):
                best_eligible_id, best_score = bot.id, score

        champion_entry = next((e for e in entries if e[1].id == previous_champion_id), None) if previous_champion_id else None
        champion_state = champion_entry[0].payload.get("state") if champion_entry else None
        champion_score = _evidence_score(champion_entry[0].payload) if champion_entry else None

        if previous_champion_id is None:
            if best_eligible_id is not None:
                status, new_champion = "crowned", best_eligible_id
                reason = "sin campeon previo en la categoria; se corona al mejor aspirante con evidencia sostenida"
            else:
                status, new_champion = "unchanged", None
                reason = "sin campeon ni aspirante con evidencia sostenida todavia"
        elif champion_state in DEMOTION_STATES:
            if best_eligible_id is not None:
                status, new_champion = "crowned", best_eligible_id
                reason = f"campeon anterior cayo a '{champion_state}'; sustituido por el mejor aspirante elegible"
            else:
                status, new_champion = "vacated", None
                reason = f"campeon anterior cayo a '{champion_state}'; sin aspirante elegible, categoria vacante"
        elif best_eligible_id is not None and champion_score is not None and best_score > champion_score + CHAMPION_MARGIN:
            status, new_champion = "crowned", best_eligible_id
            reason = (f"aspirante supera al campeon por margen >= {CHAMPION_MARGIN} "
                     f"({best_score:.2f} vs {champion_score:.2f}) sostenido >= {CHALLENGE_MIN_DAYS} dias")
        else:
            status, new_champion = "unchanged", previous_champion_id
            reason = "el campeon actual se mantiene -- ningun aspirante lo supera con evidencia sostenida"

        db.add(ChampionRecord(
            category=category, decided_at=now, bot_id=new_champion, previous_champion_bot_id=previous_champion_id,
            status=status, reason=reason, considered_challengers=considered, evaluation_window_start=window_start,
            evaluation_window_end=now, created_at=now,
        ))
        created += 1
    db.flush()
    return created


def current_champions(db):
    """Ultima fila por categoria -- nunca recalcula, solo lee lo que ya
    escribio `run_champion_evaluation`."""
    from sqlalchemy import func

    latest = (
        db.query(ChampionRecord.category, func.max(ChampionRecord.decided_at).label("decided_at"))
        .group_by(ChampionRecord.category).subquery()
    )
    return (
        db.query(ChampionRecord)
        .join(latest, (latest.c.category == ChampionRecord.category) & (latest.c.decided_at == ChampionRecord.decided_at))
        .order_by(ChampionRecord.category).all()
    )
