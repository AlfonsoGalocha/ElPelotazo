"""Centro de Bots: API sobre `services/bot_center_engine.py`. Espejo de
`/capital-lab` en estilo y manejo de errores -- nunca reinterpreta las 8
estrategias ni las 6 bandas, solo expone el constructor/ciclo de vida/
historico de bots que componen el Laboratorio de Estrategias y el
Laboratorio de Capital."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import (
    Bot, BotArenaSnapshot, BotCenterDecision, BotConfig, BotLedger, BotMilestoneReport, BotSettlement, BotStatusEvent, SupervisorReport,
)
from backend.app.normalization.competitions import EXPERIMENTAL_COMPETITIONS, PRIMARY_COMPETITIONS
from backend.app.services.bot_center_constructor import activate_catalog_bots, catalog_capital_configs, catalog_size, ensure_catalog_bots
from backend.app.services.bot_center_engine import BotCenterError
from backend.app.services.bot_center_listing import filter_capital_method, latest_report_ids, paginate, search_bots, with_latest_report
from backend.app.services.bot_center_supervisor import STATES, latest_states
from backend.app.services.capital_methods import METHOD_SIZERS
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

ELITE_STATES = ("elite", "candidato_elite")

router = APIRouter(prefix="/bot-center", tags=["bot-center"])

ARENA_SORT_FIELDS = (
    "net_profit_cents", "final_capital_cents", "roi", "hit_rate", "settled_count", "max_drawdown_cents",
    "stability", "risk_adjusted_return", "simulated_loss_probability", "consistency", "quality",
)


@router.get("/catalog")
def catalog(db: Session = Depends(get_db)):
    """Alimenta el formulario del Constructor (spec 2) -- nunca inventa
    opciones, siempre las mismas 8 estrategias/6 bandas/5 metodos ya
    existentes en los dos laboratorios."""
    return {
        "strategies": sorted(WEIGHTS), "bands": sorted(BANDS),
        "capital_methods": [m for m in METHOD_SIZERS if m != "optimal_fraction"] + ["cai"],
        "capital_methods_restricted": ["optimal_fraction"],
        "capital_configurations": catalog_capital_configs(db),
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
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    capital_family: str | None = None, market_scope: str | None = None, q: str | None = Query(None, max_length=120),
    ids: str | None = Query(None, max_length=1200), sort_by: Literal["id", "name", "capital", "profit", "status"] = "id",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = db.query(Bot, BotConfig, BotLedger).join(BotConfig, BotConfig.id == Bot.current_config_id) \
        .outerjoin(BotLedger, BotLedger.bot_id == Bot.id)
    equity = BotLedger.available_cents + BotLedger.committed_cents + BotLedger.protected_reserve_cents
    profit = BotLedger.realized_profit_cents - BotLedger.realized_loss_cents
    for column, value in ((Bot.status, status), (BotConfig.family, family),
                          (BotConfig.experimental_group, experimental_group), (BotConfig.strategy, strategy),
                          (BotConfig.band, band),
                          (BotConfig.capital_method, capital_family), (BotConfig.market_scope, market_scope)):
        if value:
            query = query.filter(column == value)
    if ids:
        try:
            query = query.filter(Bot.id.in_([int(value) for value in ids.split(",")]))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Lista de bots inválida") from exc
    query = filter_capital_method(query, capital_method)
    query = search_bots(query, q)
    by = {"id": Bot.id, "name": func.lower(BotConfig.name), "capital": equity, "profit": profit,
          "status": Bot.status}[sort_by]
    data = paginate(query.order_by((by.desc() if order == "desc" else by.asc()).nulls_last(), Bot.id), page, page_size)
    data["rows"] = [_bot_payload(bot, config, ledger) for bot, config, ledger in data["rows"]]
    return data


@router.get("/summary")
def bot_summary(db: Session = Depends(get_db)):
    equity = BotLedger.available_cents + BotLedger.committed_cents + BotLedger.protected_reserve_cents
    profit = BotLedger.realized_profit_cents - BotLedger.realized_loss_cents
    active, paused, total_equity, total_initial, total_profit = db.query(
        func.count(case((Bot.status == "active", 1))), func.count(case((Bot.status == "paused", 1))),
        func.coalesce(func.sum(equity), 0), func.coalesce(func.sum(BotLedger.initial_capital_cents), 0),
        func.coalesce(func.sum(profit), 0),
    ).select_from(Bot).outerjoin(BotLedger, BotLedger.bot_id == Bot.id).one()
    return dict(active=active, paused=paused, equity=total_equity, initial=total_initial, profit=total_profit)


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
        "odds_age_minutes": d.odds_age_minutes, "settled_at": settlement.settled_at.isoformat() + "Z" if settlement else None, "stake_cents": d.stake_cents, "decision": d.decision,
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
@router.get("/decisions")
def all_decisions(
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
    decision: Literal["selected", "abstained"] | None = None, bot_id: int | None = None,
    market: str | None = None, result: Literal["won", "lost", "void", "pending"] | None = None,
    q: str | None = Query(None, max_length=120), order: Literal["asc", "desc"] = "desc",
    sort_by: Literal["kickoff", "stake", "odds", "profit"] = "kickoff", db: Session = Depends(get_db),
):
    query = db.query(BotCenterDecision, BotSettlement).outerjoin(
        BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
    )
    if decision:
        query = query.filter(BotCenterDecision.decision == decision)
    if bot_id is not None:
        query = query.filter(BotCenterDecision.bot_id == bot_id)
    if market:
        query = query.filter(BotCenterDecision.market == market)
    if result == "pending":
        query = query.filter(BotSettlement.decision_id.is_(None), BotCenterDecision.decision == "selected")
    elif result:
        query = query.filter(BotSettlement.status == result)
    if q and q.strip():
        if q.strip().lstrip("#").isdigit():
            query = query.filter(BotCenterDecision.match_id == int(q.strip().lstrip("#")))
        else:
            query = query.filter(BotCenterDecision.market.icontains(q.strip(), autoescape=True))
    by = {"kickoff": BotCenterDecision.kickoff_utc, "stake": BotCenterDecision.stake_cents,
          "odds": BotCenterDecision.odds_price, "profit": BotSettlement.profit_cents}[sort_by]
    data = paginate(query.order_by((by.asc() if order == "asc" else by.desc()).nulls_last(),
                                    BotCenterDecision.id.desc()), page, page_size)
    data["rows"] = [_decision_row(d, s, with_bot_id=True) for d, s in data["rows"]]
    return data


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
    total_catalog = db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(
        BotConfig.experimental_group == "catalog",
    ).count()
    active_catalog = (
        db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(BotConfig.experimental_group == "catalog", Bot.status == "active").count()
    )
    draft_catalog = (
        db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(BotConfig.experimental_group == "catalog", Bot.status == "draft").count()
    )
    return {
        "catalog_size": catalog_size(db), "bots_generated": total_catalog, "active": active_catalog,
        "draft": draft_catalog, "fully_generated": total_catalog >= catalog_size(db),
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

def _arena_row(snapshot: BotArenaSnapshot, bot: Bot, config: BotConfig, report=None):
    wins = round(snapshot.hit_rate * snapshot.settled_count) if snapshot.hit_rate is not None else 0
    return {
        "wins": wins, "losses": snapshot.settled_count - wins, "quality": snapshot.quality,
        "evidence_state": report.payload.get("state") if report and snapshot.settled_count else None,
        "supervisor_score": (report.payload["z_full"] - (report.payload.get("correlation_adjustment") or 0)
                             if report and report.payload.get("z_full") is not None else None),
        "capital_params": config.capital_method_params, "initial_capital_cents": config.initial_capital_cents,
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
    capital_family: str | None = None, q: str | None = Query(None, max_length=120),
    min_settled: int = Query(0, ge=0), sort_by: str = "net_profit_cents",
    order: Literal["asc", "desc"] = "desc", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Nunca inventa un orden sin tamano de muestra: `settled_count` siempre
    viaja en cada fila (spec 3). `sort_by` solo acepta columnas de metrica
    reales, nunca una expresion SQL arbitraria del cliente."""
    if sort_by not in ARENA_SORT_FIELDS:
        raise HTTPException(status_code=422, detail=f"sort_by invalido: {sort_by}")
    # All rows in one classification refer to the same calendar bucket.
    latest = db.query(func.max(BotArenaSnapshot.period_start)).filter(BotArenaSnapshot.period == period).scalar()
    query = db.query(BotArenaSnapshot, Bot, BotConfig).join(Bot, Bot.id == BotArenaSnapshot.bot_id).join(
        BotConfig, BotConfig.id == Bot.current_config_id,
    ).filter(BotArenaSnapshot.period == period, BotArenaSnapshot.period_start == latest)
    if strategy:
        query = query.filter(BotConfig.strategy == strategy)
    if band:
        query = query.filter(BotConfig.band == band)
    query = filter_capital_method(query, capital_method)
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
    if capital_family:
        query = query.filter(BotConfig.capital_method == capital_family)
    query = search_bots(query, q)
    sort_column = (BotArenaSnapshot.quality["lower"].as_float() if sort_by == "quality"
                   else getattr(BotArenaSnapshot, sort_by))
    query = query.order_by(
        (BotArenaSnapshot.settled_count > 0).desc(),
        (sort_column.desc() if order == "desc" else sort_column.asc()).nulls_last(), Bot.id,
    )
    evidence = query.with_entities(BotArenaSnapshot.settled_count).order_by(None).filter(
        BotArenaSnapshot.settled_count > 0,
    ).first() is not None
    data = paginate(query, page, page_size)
    scopes = [f"bot:{bot.id}" for _, bot, _ in data["rows"]]
    reports = {}
    if scopes:
        latest_reports = latest_report_ids(db, scopes)
        reports = {r.scope: r for r in db.query(SupervisorReport).join(latest_reports, latest_reports.c.id == SupervisorReport.id)
                   .filter(latest_reports.c.position == 1)}
    data["rows"] = [_arena_row(snapshot, bot, config, reports.get(f"bot:{bot.id}"))
                    for snapshot, bot, config in data["rows"]]
    data.update(period=period, has_evidence=evidence)
    return data


@router.get("/arena/compare")
def arena_compare(bot_ids: str = Query(..., max_length=80),
                  period: Literal["daily", "weekly", "monthly", "cumulative"] = "cumulative",
                  db: Session = Depends(get_db)):
    from backend.app.services.bot_center_detail import details

    try:
        ids = list(dict.fromkeys(int(part) for part in bot_ids.split(",") if part.strip()))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Indica identificadores de bots válidos") from exc
    if not 2 <= len(ids) <= 4 or any(bot_id <= 0 for bot_id in ids):
        raise HTTPException(status_code=422, detail="Selecciona entre dos y cuatro bots")
    latest = db.query(func.max(BotArenaSnapshot.period_start)).filter(BotArenaSnapshot.period == period).scalar()
    query = db.query(BotArenaSnapshot, Bot, BotConfig, SupervisorReport).join(
        Bot, Bot.id == BotArenaSnapshot.bot_id,
    ).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(
        BotArenaSnapshot.bot_id.in_(ids), BotArenaSnapshot.period == period, BotArenaSnapshot.period_start == latest,
    )
    by_id = {bot.id: (snapshot, bot, config, report)
             for snapshot, bot, config, report in with_latest_report(query, db, required=False, bot_ids=ids)}
    rows = [by_id[i] for i in ids if i in by_id]
    initial = {bot.id: config.initial_capital_cents for _, bot, config, _ in rows}
    opening = ({bot.id: snapshot.final_capital_cents - snapshot.net_profit_cents for snapshot, bot, _, _ in rows}
               if period != "cumulative" else initial)
    ledger_data = details(db, opening, period_starts={i: latest for i in initial} if period != "cumulative" else None,
                          cutoffs={bot.id: snapshot.computed_at for snapshot, bot, _, _ in rows})
    payload = []
    for snapshot, bot, config, report in rows:
        row = _arena_row(snapshot, bot, config, report)
        row["details"] = ledger_data[bot.id]
        row["opening_capital_cents"] = opening[bot.id]
        if period != "cumulative":
            row["max_drawdown_cents"] = row["details"]["drawdown_cents"]
        row["same_prediction_bot_ids"] = [c.bot_id for _, _, c, _ in rows
                                           if c.bot_id != bot.id and (c.strategy, c.band) == (config.strategy, config.band)]
        row["shares_selection_fingerprint_with"] = [
            other.bot_id for other, _, _, _ in rows if other.bot_id != bot.id
            and snapshot.selection_fingerprint and other.selection_fingerprint == snapshot.selection_fingerprint
        ]
        payload.append(row)
    limitations = []
    if len(payload) < len(ids):
        limitations.append("Algún bot carece de datos para el periodo común más reciente.")
    if len(set(initial.values())) > 1:
        limitations.append("Capitales iniciales diferentes.")
    if opening != initial and len(set(opening.values())) > 1:
        limitations.append("Capitales de apertura del periodo diferentes.")
    if len({(c.competition_scope, tuple(c.competition_codes or []), c.market_scope, c.band, c.strategy,
             tuple(c.allowed_markets or []), c.decision_timestamp_offset_minutes) for _, _, c, _ in rows}) > 1:
        limitations.append("Universos de selección o configuraciones predictivas diferentes.")
    if len({str(c.capital_method_params) for _, _, c, _ in rows}) > 1:
        limitations.append("Políticas de capital diferentes.")
    signatures = {r["details"]["settled_fingerprint"] for r in payload}
    if not signatures or None in signatures or len(signatures) != 1:
        limitations.append("Las selecciones financiadas no coinciden o carecen de evidencia.")
    matched = (len(payload) == len(ids) and all(r["settled_count"] > 0 for r in payload)
               and len(set(initial.values())) == 1 and len(set(opening.values())) == 1 and len(signatures) == 1 and None not in signatures
               and len({(r["details"]["volume"], r["details"]["peak_exposure"]) for r in payload}) == 1)
    return {"rows": payload, "limitations": limitations, "matched": matched}


@router.get("/bots/{bot_id}/analysis")
def bot_analysis(bot_id: int, db: Session = Depends(get_db)):
    from backend.app.services.bot_center_detail import arena_position, details

    bot, config = _get_bot_and_config(db, bot_id)
    snapshot = db.query(BotArenaSnapshot).filter_by(bot_id=bot_id, period="cumulative").one_or_none()
    query = db.query(Bot, SupervisorReport).filter(Bot.id == bot_id)
    _, supervisor = with_latest_report(query, db, required=False, bot_ids=[bot_id]).one()
    data = details(db, {bot_id: config.initial_capital_cents})[bot_id]
    data["rank"] = arena_position(db, snapshot)
    return {"details": data, "arena": _arena_row(snapshot, bot, config, supervisor) if snapshot else None,
            "supervisor": _supervisor_row(supervisor, bot, config) if supervisor else None}


@router.get("/bots/{bot_id}/states")
def bot_states(bot_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
               db: Session = Depends(get_db)):
    _get_bot_and_config(db, bot_id)
    query = db.query(BotStatusEvent).filter(BotStatusEvent.bot_id == bot_id).order_by(
        BotStatusEvent.changed_at.desc(), BotStatusEvent.id.desc(),
    )
    data = paginate(query, page, page_size)
    data["rows"] = [{"id": event.id, "state": event.state, "at": event.changed_at.isoformat() + "Z"}
                    for event in data["rows"]]
    return data


@router.get("/bots/{bot_id}/versions")
def bot_versions(bot_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                 db: Session = Depends(get_db)):
    _get_bot_and_config(db, bot_id)
    query = db.query(BotConfig).filter(BotConfig.bot_id == bot_id).order_by(BotConfig.version.desc())
    data = paginate(query, page, page_size)
    data["rows"] = [{"id": c.id, "version": c.version, "name": c.name, "reason": c.change_reason,
                     "created_at": c.created_at.isoformat() + "Z"} for c in data["rows"]]
    return data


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
    capital_family: str | None = None, q: str | None = Query(None, max_length=120),
    sort_by: Literal["recent", "evidence", "name", "sample"] = "recent",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db),
):
    if state and any(s not in STATES for s in state):
        raise HTTPException(status_code=422, detail=f"Estado inválido, usa alguno de {STATES}")
    return _state_page(db, state, strategy, band, capital_method, capital_family, q, sort_by, order, page, page_size)


@router.get("/elite")
def elite(
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    capital_family: str | None = None, q: str | None = Query(None, max_length=120),
    sort_by: Literal["recent", "evidence", "name", "sample"] = "evidence",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db),
):
    return _state_page(db, ELITE_STATES, strategy, band, capital_method, capital_family, q, sort_by, order, page, page_size)


def _state_page(db, states, strategy, band, capital_method, capital_family, q, sort_by, order, page, page_size):
    total, rows = latest_states(
        db, states=states, strategy=strategy, band=band, capital_method=capital_method, capital_family=capital_family,
        q=q, sort_by=sort_by, order=order, page=page, page_size=page_size,
    )
    return {"total": total, "page": min(page, max(1, (total + page_size - 1) // page_size)), "page_size": page_size,
            "rows": [_supervisor_row(report, bot, config) for report, bot, config in rows]}


@router.get("/bots/{bot_id}/supervisor")
def bot_supervisor_history(bot_id: int, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                           db: Session = Depends(get_db)):
    query = db.query(SupervisorReport).filter(SupervisorReport.scope == f"bot:{bot_id}").order_by(
        SupervisorReport.run_at.desc(), SupervisorReport.id.desc(),
    )
    data = paginate(query, page, page_size)
    data["rows"] = [{"run_at": r.run_at.isoformat() + "Z", "report_type": r.report_type, "payload": r.payload}
                    for r in data["rows"]]
    return data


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
def champions(q: str | None = Query(None, max_length=120), order: Literal["asc", "desc"] = "asc",
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db)):
    from backend.app.db.models.bot_center import ChampionRecord

    latest = db.query(
        ChampionRecord.id, func.row_number().over(
            partition_by=ChampionRecord.category,
            order_by=(ChampionRecord.decided_at.desc(), ChampionRecord.id.desc()),
        ).label("position"),
    ).subquery()
    query = db.query(ChampionRecord, BotConfig.name).join(latest, latest.c.id == ChampionRecord.id).filter(
        latest.c.position == 1,
    ).outerjoin(Bot, Bot.id == ChampionRecord.bot_id).outerjoin(BotConfig, BotConfig.id == Bot.current_config_id)
    if q and q.strip():
        query = query.filter(ChampionRecord.category.icontains(q.strip(), autoescape=True))
    by = ChampionRecord.category
    data = paginate(query.order_by(by.asc() if order == "asc" else by.desc()), page, page_size)
    data["rows"] = [{**_champion_row(record), "bot_name": name} for record, name in data["rows"]]
    return data


@router.get("/champions/history")
def champions_history(category: str = Query(...), page: int = Query(1, ge=1),
                      page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db)):
    from backend.app.db.models.bot_center import ChampionRecord

    query = db.query(ChampionRecord).filter(ChampionRecord.category == category)
    data = paginate(query.order_by(ChampionRecord.decided_at.desc(), ChampionRecord.id.desc()), page, page_size)
    data["rows"] = [_champion_row(r) for r in data["rows"]]
    return {**data, "category": category}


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
    status: Literal["proposed", "approved", "rejected", "superseded"] | None = None,
    q: str | None = Query(None, max_length=120), order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db),
):
    from backend.app.db.models.bot_center import EvolutionProposal

    query = db.query(EvolutionProposal)
    if status:
        query = query.filter(EvolutionProposal.status == status)
    query = query.join(Bot, Bot.id == EvolutionProposal.parent_bot_id).join(
        BotConfig, BotConfig.id == Bot.current_config_id,
    )
    query = search_bots(query, q)
    by = EvolutionProposal.proposed_at
    data = paginate(query.order_by(by.asc() if order == "asc" else by.desc(), EvolutionProposal.id), page, page_size)
    data["rows"] = [_evolution_proposal_row(r) for r in data["rows"]]
    return data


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


# ---------------------------------------------------------------------------
# Supervisor, evaluacion de metodos de capital (Fase 6): solo LEEN lo que ya
# escribio `bot_center_capital_bootstrap.run_capital_bootstrap` (job
# nocturno) -- nunca llaman a `rank_capital_methods`/`bootstrap_group` en
# caliente (~4.3s sobre los ~2.000 bots del catalogo de hoy, solo crecera).
# ---------------------------------------------------------------------------

def _latest_capital_query(db, report_type):
    latest = db.query(
        SupervisorReport.id, func.row_number().over(
            partition_by=SupervisorReport.scope,
            order_by=(SupervisorReport.run_at.desc(), SupervisorReport.id.desc()),
        ).label("position"),
    ).filter(SupervisorReport.report_type == report_type).subquery()
    return db.query(SupervisorReport).join(latest, (latest.c.id == SupervisorReport.id) & (latest.c.position == 1))


@router.get("/capital-methods/categories")
def capital_method_categories(
    strategy: str | None = None, band: str | None = None, capital_method: str | None = None,
    db: Session = Depends(get_db),
):
    """Grupos categoria x metodo x tramo de exposicion (Parte 2) con su
    aviso de comparacion multiple (Parte 4) -- agregado en Python sobre el
    ULTIMO `capital_ranking` materializado de cada bot, nunca recalculado
    aqui. Filtros opcionales solo para no abrumar la lista (930 grupos
    reales hoy, solo crecera) -- nunca cambian el calculo, mismos nombres
    que el resto de filtros de `/bot-center`."""
    from backend.app.services.bot_center_capital_bootstrap import is_bootstrap_applicable
    from backend.app.services.bot_center_supervisor import correlation_adjustment

    rows = _latest_capital_query(db, "capital_ranking").filter(SupervisorReport.scope.like("bot:%")).all()
    groups: dict = {}
    for report in rows:
        payload = report.payload
        if ((strategy and not payload["category"].startswith(f"{strategy}:"))
                or (band and f":{band}:" not in payload["category"])
                or (capital_method and payload["capital_method"] != capital_method)):
            continue
        key = (payload["category"], payload["capital_method"], payload["exposure_tier"])
        groups.setdefault(key, {"category": key[0], "capital_method": key[1], "exposure_tier": key[2], "n_bots": 0})
        groups[key]["n_bots"] += 1
    result = []
    for key in sorted(groups, key=lambda k: (k[0], k[1], k[2] or "")):
        group = groups[key]
        result.append({**group, "bootstrap_applicable": is_bootstrap_applicable(key[1]),
                       "correlation_adjustment": correlation_adjustment(group["n_bots"]),
                       "multiple_comparison_warning": group["n_bots"] > 1})
    return {"rows": result}


@router.get("/capital-methods/evaluation")
def capital_method_evaluation(
    category: str = Query(...), capital_method: str = Query(...), exposure_tier: str | None = Query(None),
    db: Session = Depends(get_db),
):
    """Ranking real (Parte 2) + resumen de bootstrap (Parte 3) por bot de
    un grupo categoria x metodo x tramo, con sus avisos (Parte 4). Nunca
    bootstrap si el metodo no es replayable (kelly/cai): esos bots
    aparecen igual, sin la clave `bootstrap`."""
    from backend.app.services.bot_center_capital_bootstrap import is_bootstrap_applicable
    from backend.app.services.bot_center_capital_ranking import insufficient_sample_warning, progression_warning

    candidates = _latest_capital_query(db, "capital_ranking").filter(SupervisorReport.scope.like("bot:%")).all()
    matching = [r for r in candidates if r.payload["category"] == category
               and r.payload["capital_method"] == capital_method and r.payload["exposure_tier"] == exposure_tier]
    if not matching:
        return {"rows": [], "run_at": None}
    bot_ids = [int(report.scope.removeprefix("bot:")) for report in matching]
    bootstrap_by_bot = {}
    if is_bootstrap_applicable(capital_method):
        bootstrap_rows = _latest_capital_query(db, "capital_bootstrap").filter(
            SupervisorReport.scope.in_([f"bot:{bot_id}" for bot_id in bot_ids])).all()
        bootstrap_by_bot = {int(report.scope.removeprefix("bot:")): report.payload for report in bootstrap_rows}
    rows = []
    for report in sorted(matching, key=lambda r: r.payload["rank"]):
        bot_id = int(report.scope.removeprefix("bot:"))
        warnings = [w for w in (insufficient_sample_warning(report.payload), progression_warning(report.payload)) if w]
        rows.append({**report.payload, "bootstrap": bootstrap_by_bot.get(bot_id), "warnings": warnings})
    return {"rows": rows, "run_at": matching[0].run_at.isoformat() + "Z"}


@router.get("/capital-methods/compare")
def capital_method_compare(bot_a: int = Query(...), bot_b: int = Query(...), db: Session = Depends(get_db)):
    """P(A>B) del bootstrap pareado + frase-resumen (Parte 4). 404 si
    alguno de los dos aun no tiene evaluacion materializada; 422 si no
    estan en el mismo grupo (no son comparables, nunca se aproxima)."""
    from backend.app.services.bot_center_capital_bootstrap import comparison_sentence

    report_a = _latest_capital_query(db, "capital_ranking").filter(SupervisorReport.scope == f"bot:{bot_a}").first()
    report_b = _latest_capital_query(db, "capital_ranking").filter(SupervisorReport.scope == f"bot:{bot_b}").first()
    if not report_a or not report_b:
        raise HTTPException(status_code=404, detail="Alguno de los dos bots no tiene evaluación de capital todavía")
    group_a = (report_a.payload["category"], report_a.payload["capital_method"], report_a.payload["exposure_tier"])
    group_b = (report_b.payload["category"], report_b.payload["capital_method"], report_b.payload["exposure_tier"])
    if group_a != group_b:
        raise HTTPException(status_code=422, detail="Los dos bots no están en la misma categoría/método/tramo -- no son comparables")
    pairwise_scope = f"category:{group_a[0]}:{group_a[1]}:{group_a[2]}"
    pairwise_report = _latest_capital_query(db, "capital_bootstrap_pairwise").filter(
        SupervisorReport.scope == pairwise_scope).first()
    p_a_over_b = None
    if pairwise_report:
        pairwise = pairwise_report.payload["pairwise"]
        forward, backward = f"{bot_a}:{bot_b}", f"{bot_b}:{bot_a}"
        if forward in pairwise:
            p_a_over_b = pairwise[forward]["p_a_over_b"]
        elif backward in pairwise and pairwise[backward]["p_a_over_b"] is not None:
            p_a_over_b = 1 - pairwise[backward]["p_a_over_b"]
    real_delta_cents = report_a.payload["net_profit_cents"] - report_b.payload["net_profit_cents"]
    sentence = comparison_sentence(report_a.payload["bot_name"], report_b.payload["bot_name"], real_delta_cents, p_a_over_b)
    return {"bot_a": report_a.payload, "bot_b": report_b.payload, "p_a_over_b": p_a_over_b, "sentence": sentence}
