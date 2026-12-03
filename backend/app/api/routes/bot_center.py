"""Centro de Bots: API sobre `services/bot_center_engine.py`. Espejo de
`/capital-lab` en estilo y manejo de errores -- nunca reinterpreta las 8
estrategias ni las 6 bandas, solo expone el constructor/ciclo de vida/
historico de bots que componen el Laboratorio de Estrategias y el
Laboratorio de Capital."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import (
    Bot, BotArenaSnapshot, BotCenterDecision, BotConfig, BotLedger, BotMilestoneReport,
)
from backend.app.normalization.competitions import EXPERIMENTAL_COMPETITIONS, PRIMARY_COMPETITIONS
from backend.app.services.bot_center_constructor import activate_catalog_bots, catalog_size, ensure_catalog_bots
from backend.app.services.bot_center_engine import BotCenterError
from backend.app.services.bot_center_supervisor import STATES, latest_states
from backend.app.services.capital_methods import METHOD_SIZERS
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

ELITE_STATES = ("elite", "candidato_elite")

router = APIRouter(prefix="/bot-center", tags=["bot-center"])

ARENA_SORT_FIELDS = (
    "net_profit_cents", "final_capital_cents", "roi", "hit_rate", "settled_count", "max_drawdown_cents",
    "stability", "risk_adjusted_return", "simulated_loss_probability", "consistency",
)


@router.get("/catalog")
def catalog():
    """Alimenta el formulario del Constructor (spec 2) -- nunca inventa
    opciones, siempre las mismas 8 estrategias/6 bandas/5 metodos ya
    existentes en los dos laboratorios."""
    return {
        "strategies": sorted(WEIGHTS), "bands": sorted(BANDS),
        "capital_methods": [m for m in METHOD_SIZERS if m != "optimal_fraction"] + ["cai"],
        "capital_methods_restricted": ["optimal_fraction"],
        "competition_scopes": ["main", "experimental", "all", "individual"],
        "primary_competitions": list(PRIMARY_COMPETITIONS), "experimental_competitions": list(EXPERIMENTAL_COMPETITIONS),
        "market_scopes": ["all", "no_corners", "corners_only"],
        "bot_families": ["static", "adaptive", "competitive"],
    }


def _bot_payload(bot: Bot, config: BotConfig, ledger: BotLedger | None = None):
    payload = {
        "id": bot.id, "status": bot.status, "status_changed_at": bot.status_changed_at.isoformat() + "Z",
        "created_at": bot.created_at.isoformat() + "Z",
        "archived_at": bot.archived_at.isoformat() + "Z" if bot.archived_at else None,
        "config": {
            "id": config.id, "version": config.version, "name": config.name, "description": config.description,
            "family": config.family, "strategy": config.strategy, "band": config.band,
            "capital_method": config.capital_method, "capital_method_params": config.capital_method_params,
            "initial_capital_cents": config.initial_capital_cents, "competition_scope": config.competition_scope,
            "competition_codes": config.competition_codes, "market_scope": config.market_scope,
            "allowed_markets": config.allowed_markets,
            "decision_timestamp_offset_minutes": config.decision_timestamp_offset_minutes,
            "exposure_rules": config.exposure_rules, "experimental_group": config.experimental_group,
            "adaptive_policy": config.adaptive_policy, "parent_bot_id": config.parent_bot_id,
            "generation": config.generation, "change_reason": config.change_reason,
            "created_at": config.created_at.isoformat() + "Z",
        },
    }
    if ledger is not None:
        payload["ledger"] = {
            "available_cents": ledger.available_cents, "committed_cents": ledger.committed_cents,
            "protected_reserve_cents": ledger.protected_reserve_cents,
            "realized_profit_cents": ledger.realized_profit_cents, "realized_loss_cents": ledger.realized_loss_cents,
            "peak_equity_cents": ledger.peak_equity_cents, "initial_capital_cents": ledger.initial_capital_cents,
            "equity_cents": ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents,
        }
    return payload


class BotCreateRequest(BaseModel):
    name: str
    description: str | None = None
    family: Literal["static", "adaptive", "competitive"]
    strategy: str
    band: str
    capital_method: str
    capital_method_params: dict
    initial_capital_cents: int = 30_000
    competition_scope: Literal["main", "experimental", "all", "individual"] = "main"
    competition_codes: list[str] | None = None
    market_scope: Literal["all", "no_corners", "corners_only"] = "all"
    allowed_markets: list[str] | None = None
    decision_timestamp_offset_minutes: int = 0
    exposure_rules: dict | None = None
    experimental_group: str | None = None
    adaptive_policy: dict | None = None
    created_by: str | None = None


@router.post("/bots")
def create_bot_route(request: BotCreateRequest, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import create_bot

    try:
        bot, config, ledger = create_bot(db, **request.model_dump())
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _bot_payload(bot, config, ledger)


@router.get("/bots")
def list_bots(
    status: Literal["draft", "active", "paused", "archived"] | None = None,
    family: Literal["static", "adaptive", "competitive"] | None = None,
    experimental_group: str | None = None,
    db: Session = Depends(get_db),
):
    query = db.query(Bot, BotConfig, BotLedger).join(BotConfig, BotConfig.id == Bot.current_config_id) \
        .outerjoin(BotLedger, BotLedger.bot_id == Bot.id)
    if status:
        query = query.filter(Bot.status == status)
    if family:
        query = query.filter(BotConfig.family == family)
    if experimental_group:
        query = query.filter(BotConfig.experimental_group == experimental_group)
    rows = query.order_by(Bot.id).all()
    return [_bot_payload(bot, config, ledger) for bot, config, ledger in rows]


def _get_bot_and_config(db, bot_id):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    config = db.get(BotConfig, bot.current_config_id)
    return bot, config


@router.get("/bots/{bot_id}")
def get_bot(bot_id: int, db: Session = Depends(get_db)):
    bot, config = _get_bot_and_config(db, bot_id)
    ledger = db.query(BotLedger).filter_by(bot_id=bot.id).one_or_none()
    return _bot_payload(bot, config, ledger)


class BotVersionRequest(BaseModel):
    change_reason: str
    created_by: str | None = None
    name: str | None = None
    description: str | None = None
    capital_method: str | None = None
    capital_method_params: dict | None = None
    band: str | None = None
    market_scope: str | None = None
    allowed_markets: list[str] | None = None
    decision_timestamp_offset_minutes: int | None = None
    exposure_rules: dict | None = None
    experimental_group: str | None = None
    adaptive_policy: dict | None = None


@router.post("/bots/{bot_id}/versions")
def create_bot_version_route(bot_id: int, request: BotVersionRequest, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import create_bot_version

    changes = {k: v for k, v in request.model_dump().items() if k not in ("change_reason", "created_by")
              and v is not None}
    try:
        bot, config = create_bot_version(
            db, bot_id, change_reason=request.change_reason, created_by=request.created_by, **changes,
        )
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _bot_payload(bot, config)


class BotDuplicateRequest(BaseModel):
    name: str | None = None
    initial_capital_cents: int | None = None
    carry_lineage: bool = False


@router.post("/bots/{bot_id}/duplicate")
def duplicate_bot_route(bot_id: int, request: BotDuplicateRequest, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import duplicate_bot

    try:
        bot, config, ledger = duplicate_bot(
            db, bot_id, name=request.name, initial_capital_cents=request.initial_capital_cents,
            carry_lineage=request.carry_lineage,
        )
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _bot_payload(bot, config, ledger)


def _apply_transition(db, bot_id, fn):
    try:
        bot = fn(db, bot_id)
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    _, config = _get_bot_and_config(db, bot.id)
    return _bot_payload(bot, config)


@router.post("/bots/{bot_id}/start")
def start_bot_route(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import start_bot

    return _apply_transition(db, bot_id, start_bot)


@router.post("/bots/{bot_id}/pause")
def pause_bot_route(bot_id: int, db: Session = Depends(get_db)):
    """Pausar bloquea NUEVAS decisiones -- liquidar lo ya pendiente sigue
    funcionando igual (ver `bot_center_engine.settle_bot_center_due`)."""
    from backend.app.services.bot_center_engine import pause_bot

    return _apply_transition(db, bot_id, pause_bot)


@router.post("/bots/{bot_id}/resume")
def resume_bot_route(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import resume_bot

    return _apply_transition(db, bot_id, resume_bot)


@router.post("/bots/{bot_id}/archive")
def archive_bot_route(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_engine import archive_bot

    return _apply_transition(db, bot_id, archive_bot)


def _decision_row(d, settlement, *, with_bot_id=False):
    row = {
        "id": d.id, "strategy": d.strategy, "band": d.band,
        "decision_at": d.decision_at.isoformat() + "Z", "kickoff_utc": d.kickoff_utc.isoformat() + "Z",
        "match_id": d.match_id, "market": d.market, "probability": d.probability, "odds_price": d.odds_price,
        "odds_age_minutes": d.odds_age_minutes, "stake_cents": d.stake_cents, "decision": d.decision,
        "reason": d.reason, "alternatives_discarded": d.alternatives_discarded,
        "status": settlement.status if settlement else ("pending" if d.decision == "selected" else None),
        "profit_cents": settlement.profit_cents if settlement else None,
    }
    audit = (d.capital_config_snapshot or {}).get("adaptive")
    if audit:
        row["adaptive"] = audit
        row["settled_at"] = settlement.settled_at.isoformat() + "Z" if settlement else None
    if with_bot_id:
        row["bot_id"] = d.bot_id
    return row


@router.get("/bots/{bot_id}/decisions")
def bot_decisions(
    bot_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
    decision: Literal["selected", "abstained"] | None = None, db: Session = Depends(get_db),
):
    from backend.app.db.models.bot_center import BotSettlement

    query = db.query(BotCenterDecision, BotSettlement).outerjoin(
        BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
    ).filter(BotCenterDecision.bot_id == bot_id)
    if decision:
        query = query.filter(BotCenterDecision.decision == decision)
    total = query.count()
    rows = query.order_by(BotCenterDecision.kickoff_utc.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "rows": [_decision_row(d, s) for d, s in rows]}


@router.get("/decisions")
def all_decisions(
    page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
    decision: Literal["selected", "abstained"] | None = None, bot_id: int | None = None,
    db: Session = Depends(get_db),
):
    """Historico global del Centro de Bots (spec 10, pestaña Histórico):
    todas las decisiones de todos los bots, con trazabilidad completa --
    nunca filas inventadas, solo lo ya persistido por el motor."""
    from backend.app.db.models.bot_center import BotSettlement

    query = db.query(BotCenterDecision, BotSettlement).outerjoin(
        BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
    )
    if decision:
        query = query.filter(BotCenterDecision.decision == decision)
    if bot_id:
        query = query.filter(BotCenterDecision.bot_id == bot_id)
    total = query.count()
    rows = query.order_by(BotCenterDecision.kickoff_utc.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total, "page": page, "page_size": page_size,
        "rows": [_decision_row(d, s, with_bot_id=True) for d, s in rows],
    }


@router.get("/bots/{bot_id}/milestones")
def bot_milestones(bot_id: int, db: Session = Depends(get_db)):
    rows = db.query(BotMilestoneReport).filter(BotMilestoneReport.bot_id == bot_id) \
        .order_by(BotMilestoneReport.milestone).all()
    return [{"milestone": r.milestone, "reached_at": r.reached_at.isoformat() + "Z", "report": r.report}
           for r in rows]


# ---------------------------------------------------------------------------
# Constructor automatico (Fase 3): sincronizar/activar el catalogo. Solo
# invoca `bot_center_constructor.py` -- nunca reimplementa la generacion ni
# la activacion aqui.
# ---------------------------------------------------------------------------

@router.get("/catalog/status")
def catalog_status(db: Session = Depends(get_db)):
    total_catalog = db.query(BotConfig).filter(BotConfig.experimental_group == "catalog").count()
    active_catalog = (
        db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(BotConfig.experimental_group == "catalog", Bot.status == "active").count()
    )
    draft_catalog = (
        db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(BotConfig.experimental_group == "catalog", Bot.status == "draft").count()
    )
    return {
        "catalog_size": catalog_size(), "bots_generated": total_catalog, "active": active_catalog,
        "draft": draft_catalog, "fully_generated": total_catalog >= catalog_size(),
    }


@router.post("/catalog/sync")
def catalog_sync(db: Session = Depends(get_db)):
    """Genera los bots del catalogo que falten -- idempotente, nunca
    duplica ni reinicia uno ya existente (ver `ensure_catalog_bots`)."""
    created = ensure_catalog_bots(db)
    db.commit()
    return {"created": len(created)}


class CatalogActivateRequest(BaseModel):
    bot_ids: list[int] | None = None
    strategy: str | None = None
    band: str | None = None
    capital_method: str | None = None
    market_scope: str | None = None


@router.post("/catalog/activate")
def catalog_activate(request: CatalogActivateRequest, db: Session = Depends(get_db)):
    """Arranca un subconjunto del catalogo (por id o por filtro) -- accion
    explicita y reversible, nunca automatica (ver docstring de
    `activate_catalog_bots`)."""
    activated = activate_catalog_bots(
        db, bot_ids=request.bot_ids, strategy=request.strategy, band=request.band,
        capital_method=request.capital_method, market_scope=request.market_scope,
    )
    db.commit()
    return {"activated": len(activated), "bot_ids": [bot.id for bot in activated]}


# ---------------------------------------------------------------------------
# Arena (Fase 3): solo LEE `BotArenaSnapshot`, nunca recalcula en caliente
# (seccion 9) -- el recalculo vive en `bot_center_arena.refresh_arena_snapshots`,
# invocado por el job `refresh-bot-arena`.
# ---------------------------------------------------------------------------

def _arena_row(snapshot: BotArenaSnapshot, bot: Bot, config: BotConfig):
    return {
        "bot_id": bot.id, "name": config.name, "strategy": config.strategy, "band": config.band,
        "capital_method": config.capital_method, "market_scope": config.market_scope,
        "competition_scope": config.competition_scope, "experimental_group": config.experimental_group,
        "status": bot.status, "period": snapshot.period,
        "period_start": snapshot.period_start.isoformat() + "Z", "settled_count": snapshot.settled_count,
        "net_profit_cents": snapshot.net_profit_cents, "final_capital_cents": snapshot.final_capital_cents,
        "roi": snapshot.roi, "hit_rate": snapshot.hit_rate, "max_drawdown_cents": snapshot.max_drawdown_cents,
        "stability": snapshot.stability, "risk_adjusted_return": snapshot.risk_adjusted_return,
        "simulated_loss_probability": snapshot.simulated_loss_probability, "consistency": snapshot.consistency,
        "selection_fingerprint": snapshot.selection_fingerprint,
        "computed_at": snapshot.computed_at.isoformat() + "Z",
    }


@router.get("/arena")
def arena(
    period: Literal["daily", "weekly", "monthly", "cumulative"] = "cumulative",
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    market_scope: str | None = None, competition_scope: str | None = None,
    experimental_group: str | None = None, status: Literal["draft", "active", "paused", "archived"] | None = None,
    min_settled: int = Query(0, ge=0), sort_by: str = "net_profit_cents",
    order: Literal["asc", "desc"] = "desc", page: int = Query(1, ge=1), page_size: int = Query(25, le=200),
    db: Session = Depends(get_db),
):
    """Nunca inventa un orden sin tamano de muestra: `settled_count` siempre
    viaja en cada fila (spec 3). `sort_by` solo acepta columnas de metrica
    reales, nunca una expresion SQL arbitraria del cliente."""
    if sort_by not in ARENA_SORT_FIELDS:
        raise HTTPException(status_code=422, detail=f"sort_by invalido: {sort_by}")
    # Por bot, la fila mas reciente de ese periodo -- nunca mezcla semanas/
    # meses distintos del mismo bot en el mismo ranking.
    latest = (
        db.query(BotArenaSnapshot.bot_id, func.max(BotArenaSnapshot.period_start).label("period_start"))
        .filter(BotArenaSnapshot.period == period).group_by(BotArenaSnapshot.bot_id).subquery()
    )
    query = (
        db.query(BotArenaSnapshot, Bot, BotConfig)
        .join(latest, (latest.c.bot_id == BotArenaSnapshot.bot_id)
             & (latest.c.period_start == BotArenaSnapshot.period_start))
        .filter(BotArenaSnapshot.period == period)
        .join(Bot, Bot.id == BotArenaSnapshot.bot_id).join(BotConfig, BotConfig.id == Bot.current_config_id)
    )
    if strategy:
        query = query.filter(BotConfig.strategy == strategy)
    if band:
        query = query.filter(BotConfig.band == band)
    if capital_method:
        query = query.filter(BotConfig.capital_method == capital_method)
    if market_scope:
        query = query.filter(BotConfig.market_scope == market_scope)
    if competition_scope:
        query = query.filter(BotConfig.competition_scope == competition_scope)
    if experimental_group:
        query = query.filter(BotConfig.experimental_group == experimental_group)
    if status:
        query = query.filter(Bot.status == status)
    if min_settled:
        query = query.filter(BotArenaSnapshot.settled_count >= min_settled)
    total = query.count()
    sort_column = getattr(BotArenaSnapshot, sort_by)
    query = query.order_by(sort_column.desc() if order == "desc" else sort_column.asc(), Bot.id)
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total, "page": page, "page_size": page_size, "period": period,
        "rows": [_arena_row(snapshot, bot, config) for snapshot, bot, config in rows],
    }


@router.get("/arena/compare")
def arena_compare(bot_ids: str = Query(..., description="IDs separados por coma"), db: Session = Depends(get_db)):
    """Comparacion directa (spec 3) -- marca cuando dos bots comparten
    estrategia+banda (misma prediccion, distinta gestion de capital) en vez
    de tratarlos como experimentos no relacionados (spec 4)."""
    try:
        ids = [int(part) for part in bot_ids.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="bot_ids debe ser una lista de enteros separados por coma") from exc
    rows = (
        db.query(BotArenaSnapshot, Bot, BotConfig)
        .join(Bot, Bot.id == BotArenaSnapshot.bot_id).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(BotArenaSnapshot.bot_id.in_(ids), BotArenaSnapshot.period == "cumulative").all()
    )
    payload = [_arena_row(snapshot, bot, config) for snapshot, bot, config in rows]
    by_key: dict[str, list[int]] = {}
    for row in payload:
        by_key.setdefault(f"{row['strategy']}:{row['band']}", []).append(row["bot_id"])
    for row in payload:
        siblings = by_key[f"{row['strategy']}:{row['band']}"]
        row["same_prediction_bot_ids"] = [bid for bid in siblings if bid != row["bot_id"]]
        row["shares_selection_fingerprint_with"] = [
            other["bot_id"] for other in payload
            if other["bot_id"] != row["bot_id"] and other["selection_fingerprint"] == row["selection_fingerprint"]
            and row["selection_fingerprint"] is not None
        ]
    return {"rows": payload}


# ---------------------------------------------------------------------------
# Supervisor y Elite (Fase 4): solo LEE el ultimo `SupervisorReport` por bot
# (`bot_center_supervisor.latest_states`) -- nunca clasifica en caliente, el
# calculo vive en los jobs `compute-bot-milestones`/`run-bot-supervisor`.
# ---------------------------------------------------------------------------

def _supervisor_row(report, bot: Bot, config: BotConfig):
    payload = report.payload
    return {
        "bot_id": bot.id, "name": config.name, "strategy": config.strategy, "band": config.band,
        "capital_method": config.capital_method, "market_scope": config.market_scope, "status": bot.status,
        "run_at": report.run_at.isoformat() + "Z", **payload,
    }


@router.get("/supervisor")
def supervisor(
    state: list[str] | None = Query(None, description="Filtra por estado(s); repetible"),
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(25, le=200), db: Session = Depends(get_db),
):
    if state and any(s not in STATES for s in state):
        raise HTTPException(status_code=422, detail=f"estado invalido, usa alguno de: {STATES}")
    total, rows = latest_states(
        db, states=state, strategy=strategy, band=band, capital_method=capital_method, page=page, page_size=page_size,
    )
    return {
        "total": total, "page": page, "page_size": page_size,
        "rows": [_supervisor_row(report, bot, config) for report, bot, config in rows],
    }


@router.get("/elite")
def elite(
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(25, le=200), db: Session = Depends(get_db),
):
    """Mismo caso que `/supervisor`, con el estado fijado a elite/candidato
    -- bots destacados por evidencia, nunca solo por beneficio acumulado."""
    total, rows = latest_states(
        db, states=list(ELITE_STATES), strategy=strategy, band=band, capital_method=capital_method,
        page=page, page_size=page_size,
    )
    rows_payload = [_supervisor_row(report, bot, config) for report, bot, config in rows]
    rows_payload.sort(key=lambda row: (row.get("z_full") or 0) - (row.get("correlation_adjustment") or 0), reverse=True)
    return {"total": total, "page": page, "page_size": page_size, "rows": rows_payload}


@router.get("/bots/{bot_id}/supervisor")
def bot_supervisor_history(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.db.models.bot_center import SupervisorReport

    rows = (
        db.query(SupervisorReport).filter(SupervisorReport.scope == f"bot:{bot_id}")
        .order_by(SupervisorReport.run_at.desc()).all()
    )
    return [{"run_at": r.run_at.isoformat() + "Z", "report_type": r.report_type, "payload": r.payload} for r in rows]


# ---------------------------------------------------------------------------
# Campeon-Aspirante y Evolucion (Fase 5): solo LEEN lo que ya escribieron
# `bot_center_champion.run_champion_evaluation`/
# `bot_center_evolution.propose_evolution_variants` -- nunca reclasifican ni
# generan propuestas en caliente.
# ---------------------------------------------------------------------------

def _champion_row(record):
    return {
        "category": record.category, "decided_at": record.decided_at.isoformat() + "Z",
        "bot_id": record.bot_id, "previous_champion_bot_id": record.previous_champion_bot_id,
        "status": record.status, "reason": record.reason, "considered_challengers": record.considered_challengers,
        "evaluation_window_start": record.evaluation_window_start.isoformat() + "Z",
        "evaluation_window_end": record.evaluation_window_end.isoformat() + "Z",
    }


@router.get("/champions")
def champions(db: Session = Depends(get_db)):
    from backend.app.services.bot_center_champion import current_champions

    rows = current_champions(db)
    bot_ids = {r.bot_id for r in rows if r.bot_id is not None}
    names = {
        bot_id: config.name for bot_id, config in
        db.query(Bot.id, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(Bot.id.in_(bot_ids))
    } if bot_ids else {}
    payload = []
    for record in rows:
        row = _champion_row(record)
        row["bot_name"] = names.get(record.bot_id)
        payload.append(row)
    return {"rows": payload}


@router.get("/champions/history")
def champions_history(category: str = Query(...), db: Session = Depends(get_db)):
    from backend.app.db.models.bot_center import ChampionRecord

    rows = (
        db.query(ChampionRecord).filter(ChampionRecord.category == category)
        .order_by(ChampionRecord.decided_at.desc()).all()
    )
    return {"category": category, "rows": [_champion_row(r) for r in rows]}


def _evolution_proposal_row(proposal: "EvolutionProposal"):
    return {
        "id": proposal.id, "parent_bot_id": proposal.parent_bot_id, "proposed_at": proposal.proposed_at.isoformat() + "Z",
        "parameter_diff": proposal.parameter_diff, "justification": proposal.justification,
        "data_snapshot": proposal.data_snapshot, "status": proposal.status,
        "reviewed_at": proposal.reviewed_at.isoformat() + "Z" if proposal.reviewed_at else None,
        "reviewed_by": proposal.reviewed_by, "review_note": proposal.review_note,
        "child_bot_id": proposal.child_bot_id,
    }


@router.get("/evolution/proposals")
def evolution_proposals(
    status: Literal["proposed", "approved", "rejected", "superseded"] | None = None, db: Session = Depends(get_db),
):
    from backend.app.db.models.bot_center import EvolutionProposal

    query = db.query(EvolutionProposal)
    if status:
        query = query.filter(EvolutionProposal.status == status)
    rows = query.order_by(EvolutionProposal.proposed_at.desc()).all()
    return [_evolution_proposal_row(r) for r in rows]


class EvolutionReviewRequest(BaseModel):
    reviewed_by: str
    review_note: str | None = None


@router.post("/evolution/proposals/{proposal_id}/approve")
def approve_evolution_proposal_route(proposal_id: int, request: EvolutionReviewRequest, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_evolution import approve_evolution_proposal

    try:
        child, proposal = approve_evolution_proposal(
            db, proposal_id, reviewed_by=request.reviewed_by, review_note=request.review_note,
        )
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {"child_bot_id": child.id, "proposal": _evolution_proposal_row(proposal)}


@router.post("/evolution/proposals/{proposal_id}/reject")
def reject_evolution_proposal_route(proposal_id: int, request: EvolutionReviewRequest, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_evolution import reject_evolution_proposal

    if not request.review_note:
        raise HTTPException(status_code=422, detail="review_note es obligatorio al rechazar una propuesta")
    try:
        proposal = reject_evolution_proposal(
            db, proposal_id, reviewed_by=request.reviewed_by, review_note=request.review_note,
        )
    except BotCenterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _evolution_proposal_row(proposal)


@router.get("/bots/{bot_id}/lineage")
def bot_lineage_route(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_evolution import bot_lineage

    return {"chain": bot_lineage(db, bot_id)}
