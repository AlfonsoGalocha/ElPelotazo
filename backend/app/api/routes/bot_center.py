"""Centro de Bots: API sobre `services/bot_center_engine.py`. Espejo de
`/capital-lab` en estilo y manejo de errores -- nunca reinterpreta las 8
estrategias ni las 6 bandas, solo expone el constructor/ciclo de vida/
historico de bots que componen el Laboratorio de Estrategias y el
Laboratorio de Capital."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import Bot, BotCenterDecision, BotConfig, BotLedger, BotMilestoneReport
from backend.app.normalization.competitions import EXPERIMENTAL_COMPETITIONS, PRIMARY_COMPETITIONS
from backend.app.services.bot_center_engine import BotCenterError
from backend.app.services.capital_methods import METHOD_SIZERS
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

router = APIRouter(prefix="/bot-center", tags=["bot-center"])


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
