"""Read-only Arena and Supervisor projections over the materialized Coliseum."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import Bot, BotConfig
from backend.app.services import coliseum as svc
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

router = APIRouter(prefix="/bot-center/coliseum", tags=["coliseum"])
Category = Literal["legionarios", "gladiadores", "campeones", "kamikazes"]


def filters(strategy: str = "mixta_80_20", band: str = "principal", market: str = "all",
            universe: str | None = None, jornada: str | None = None, stress: int = Query(0, ge=0, le=100),
            db: Session = Depends(get_db)):
    if strategy not in WEIGHTS or band not in BANDS or market not in ("all", "no_corners", "corners_only"):
        raise HTTPException(422, "Combinación desconocida")
    snapshot = svc.latest(db, stress, (strategy, band, market))
    if not snapshot:
        return [], [], universe, {}, jornada, None, 0
    data = snapshot.payload
    rows, groups, current = svc.competition(data, strategy, band, market, universe)
    return rows, groups, current, data["policy"], jornada, snapshot.run_at.isoformat() + "Z", data.get("available_stress", 0)


Scope = Annotated[tuple, Depends(filters)]


@router.get("")
def arena(scope: Scope):
    rows, groups, universe, policy, jornada, at, configured_stress = scope
    days = sorted({day for row in rows for day in row["daily"]}, reverse=True)
    jornada = jornada or (days[0] if days else None)
    categories = {}
    for name in svc.CATEGORIES:
        group, ranked, _, _ = svc.category_rows(rows, name, policy)
        categories[name] = {"count": len(group), "top": [svc.public(row, jornada) for row in ranked[:6]]}
    # The inventory is shared. Count observations once rather than per bot.
    return {"at": at, "universe": universe, "groups": groups, "jornada": jornada, "days": days,
            "policy": policy, "available_stress": configured_stress, "bots": len(rows), "standing": sum(not r["fallen_at"] for r in rows),
            "fallen": [svc.public(row, jornada) for row in rows if row["fallen_at"]][:25],
            "fallen_count": sum(bool(r["fallen_at"]) for r in rows),
            "settled": rows[0]["settled"] if rows else 0, "observations": rows[0]["observations"] if rows else 0,
            "categories": categories}


@router.get("/ranking")
def ranking(scope: Scope, category: Category, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=100),
            sort: Literal["net", "equity", "roi", "life", "max_dd", "exposure_mean", "expected"] = "net"):
    rows, _, _, policy, jornada, _, _ = scope
    _, ranked, _, _ = svc.category_rows(rows, category, policy)

    def order(row):
        value = row[sort] if sort != "expected" else (row["estimate"] or {}).get("expected")
        return (value is None, (value or 0) * (1 if sort in ("max_dd", "exposure_mean") else -1), row["id"])
    ranked = sorted(ranked, key=order)
    return {"total": len(ranked), "rows": [svc.public(r, jornada) for r in ranked[(page-1)*size:page*size]]}


@router.get("/fallen")
def fallen(scope: Scope, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=100)):
    rows, _, _, _, jornada, _, _ = scope
    items = sorted((row for row in rows if row["fallen_at"]), key=lambda r: (r["fallen_at"], r["id"]), reverse=True)
    return {"total": len(items), "rows": [svc.public(r, jornada) for r in items[(page-1)*size:page*size]]}


@router.get("/choice")
def choice(scope: Scope, category: Category):
    rows, _, _, policy, jornada, at, _ = scope
    group, ranked, leader, ties = svc.category_rows(rows, category, policy)
    return {"at": at, "leader": svc.public(leader, jornada), "tied": [svc.public(row, jornada) for row in ties[:5]],
            "more_tied": max(0, len(ties)-5), "count": len(group),
            "duel_defaults": [row["id"] for row in ranked[:2]]}


@router.get("/champion")
def champion(scope: Scope):
    rows, _, _, policy, jornada, at, _ = scope
    best, reason = svc.champion([row for row in rows if not row["fallen_at"]], policy)
    return {"at": at, "bot": svc.public(best, jornada), "reason": reason,
            "provisional": best is not None and svc.insufficient(best)}


@router.get("/bots/{bot_id}")
def detail(bot_id: int, jornada: str | None = None, stress: int = Query(0, ge=0, le=100),
           db: Session = Depends(get_db)):
    config = (db.query(BotConfig).join(Bot, Bot.current_config_id == BotConfig.id)
              .filter(Bot.id == bot_id).one_or_none())
    snapshot = svc.latest(db, stress, (config.strategy, config.band, config.market_scope)) if config else None
    if not snapshot:
        raise HTTPException(404, "El bot todavía no tiene un informe del Coliseo")
    data = snapshot.payload
    selected = next((row for row in data["rows"] if row["id"] == bot_id), None)
    if selected is None:
        raise HTTPException(404, "El bot todavía no tiene un informe del Coliseo")
    rows = [row for row in data["rows"] if row["universe"] == selected["universe"]]
    _, ranked, _, _ = svc.category_rows(rows, selected["category"], data["policy"])
    return svc.public(next((row for row in ranked if row["id"] == bot_id), selected), jornada)


@router.get("/duel")
def duel(scope: Scope, a: int, b: int):
    rows, _, _, _, jornada, _, _ = scope
    indexed = {row["id"]: row for row in rows}
    left, right = indexed.get(a), indexed.get(b)
    if not left or not right or a == b or left["category"] != right["category"]:
        raise HTTPException(422, "Elige dos bots distintos de la misma categoría y grupo")
    score = svc.probability_above(left, right)
    return {"a": svc.public(left, jornada), "b": svc.public(right, jornada), "probability": score,
            "warning": "Diferencia no concluyente" if score is not None and .25 <= score <= .75 else None}
