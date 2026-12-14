"""Descriptive Bot Center rankings. The route only reads scheduler outputs."""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.services import bot_center_winners as winners, coliseum, strategy_shadow

router = APIRouter(prefix="/bot-center", tags=["bot-center"])


@router.get("/winners")
def report(
    period: Literal["weekend", "week", "last_week", "historical"] | None = None,
    week_start: date | None = None,
    weekend_start: date | None = None,
    source: Literal["observed", "replay"] = "observed",
    sort: Literal["general", "profit", "efficiency", "defensive", "risk", "strategy"] = "general",
    strategy: str | None = None,
    category: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=50),
    group: bool = True,
    min_settlements: int = Query(winners.DEFAULT_MIN_SETTLEMENTS, ge=1),
    insufficient_page: int = Query(1, ge=1),
    no_corners: bool = False,
    weights: str | None = Query(None, max_length=30),
    db: Session = Depends(get_db),
):
    if (strategy and strategy not in strategy_shadow.WEIGHTS) or (category and category not in coliseum.CATEGORIES):
        raise HTTPException(422, "Filtro desconocido")
    if source == "replay" and period not in (None, "historical"):
        raise HTTPException(422, "La reconstrucción se presenta en el histórico")
    today = datetime.now(winners.metrics.MADRID).date()
    for start, weekday in ((week_start, 0), (weekend_start, 4)):
        if start is not None and (start.weekday() != weekday or start > today or start.year < 1900):
            raise HTTPException(422, "Selecciona un lunes para la semana o un viernes para el fin de semana")
    custom = None
    if weights is not None:
        try:
            values = [int(value) for value in weights.split(",")]
            if len(values) != len(winners.COMPONENTS) or min(values) < 0 or sum(values) != 100:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "Indica seis pesos enteros no negativos que sumen 100") from exc
        custom = dict(zip(winners.COMPONENTS, values))
    return winners.report(db, period=period, mode=sort, strategy=strategy, category=category, page=page,
                          size=size, group=group, weights=custom, source=source, no_corners=no_corners,
                          min_settlements=min_settlements, insufficient_page=insufficient_page,
                          week_start=week_start, weekend_start=weekend_start)
