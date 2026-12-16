"""Laboratorio de Capital: API de solo lectura (mas el alta de configuraciones
personalizadas) sobre el motor de `services/capital_lab.py`. Espejo de
`/publications/strategies` en estilo, vocabulario de filtros y manejo de
errores -- nunca reinterpreta las 8 estrategias ni las 6 bandas."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

router = APIRouter(prefix="/capital-lab", tags=["capital-lab"])


@router.get("/methods")
def custom_methods(db: Session = Depends(get_db)):
    from backend.app.services.capital_lab import capital_custom_methods

    return capital_custom_methods(db)


@router.get("/adaptive-selector")
def adaptive_selector_report():
    from backend.app.services.adaptive_selector_job import report

    return report()


@router.get("/ranking/leaders")
def ranking_leaders(
    background: BackgroundTasks,
    period: Literal["weekend", "last_7_days", "all"] = "weekend",
    scope: Literal["primary", "experimental", "all"] = "all",
    competition: str | None = Query(None, max_length=64),
    refresh: int = Query(0, ge=0),
):
    from backend.app.services.capital_leader_cache import leaders

    return leaders(background, period=period, scope=scope, competition=competition, refresh=refresh)


@router.get("/ranking")
def rank_combinations(
    background: BackgroundTasks,
    period: Literal["all", "date", "weekend", "latest_round", "round", "last_7_days", "last_30_days", "season", "custom"] = "weekend",
    date_from: date | None = None,
    round_number: int | None = Query(None, ge=1, le=150),
    date_to: date | None = None,
    scope: Literal["primary", "experimental", "all"] = "all",
    competition: str | None = Query(None, max_length=64),
    market_scope: str = Query("all", max_length=64),
    mode: Literal["independent", "accumulated"] = "independent",
    initial_capital_cents: int = Query(30_000, ge=100, le=100_000_000),
    weights: str | None = Query(None, max_length=40),
    category: Literal["general", "growth", "protection", "efficiency", "consistency", "robustness", "pareto",
                      "profit", "roi", "accuracy", "streak", "drawdown", "equilibrium", "recovery", "predictive", "risk_growth"] = "general",
    family: str | None = Query(None, max_length=32),
    grouped: bool = True,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=50),
    detail: str | None = Query(None, max_length=140),
    # Minimo de liquidadas (seccion 6 del rediseno de "Mejores estrategias"):
    # recorta la tabla mostrada, nunca se relaja solo para rellenarla. Por
    # defecto 0 (sin filtrar) para no cambiar el comportamiento ya existente
    # de quien llama a esta ruta sin pasarlo (Capital Lab); la pestaña
    # "Mejores estrategias" pasa 10 explicitamente.
    min_settled: int = Query(0, ge=0, le=1000),
    # Filtros de estrategia/banda (seccion 6): recortan la tabla ya calculada,
    # nunca restringen lo que `ranking()` evalua.
    strategy: str | None = Query(None, pattern="^(" + "|".join(WEIGHTS) + ")$"),
    band_filter: str | None = Query(None, alias="only_band"),
    compact: bool = False,
    column_sort: Literal["strategy", "scope", "band", "market", "method", "wins", "losses", "funded", "settled",
                         "risk", "drawdown", "profit", "roi", "accuracy", "streak", "equilibrium", "recovery",
                         "predictive", "consistency", "exposure", "large_loss", "risk_growth"] | None = None,
    direction: Literal["asc", "desc"] = "desc",
    refresh: int = Query(0, ge=0),
    research: Literal["global", "predictive"] | None = None,
    research_detail: str | None = Query(None, max_length=140),
    method: str | None = Query(None, max_length=128),
    only_market: Literal["all", "no_corners", "corners_only"] | None = None,
    positive: bool = False,
    drawdown: float | None = Query(None, ge=0, le=1),

    db: Session = Depends(get_db),
):
    from backend.app.services.capital_ranking import ranking, weights_from_query

    try:
        if research:
            from backend.app.services import historical_snapshots as snapshots
            from backend.app.services.capital_ranking import _window
            from datetime import datetime, timezone

            _window(period, date_from, date_to, datetime.now(timezone.utc).replace(tzinfo=None))
            if period == "round" and round_number is None:
                raise ValueError("Indica un número de jornada.")
            params = snapshots.parameters(scope, period, competition, date_from, date_to, round_number)
            return snapshots.report(params, background, category=category, page=page, size=size,
                                    minimum=min_settled, strategy=strategy, band=band_filter, method=method,
                                    market=only_market, positive=positive, drawdown=drawdown, column_sort=column_sort,
                                    direction=direction, predictive=research == "predictive", detail=research_detail,
                                    refresh_token=refresh)
        return ranking(db, period=period, lower=date_from, upper=date_to, scope=scope, competition=competition,
                       market_scope=market_scope, accumulated=mode == "accumulated", capital=initial_capital_cents,
                       weights=weights_from_query(weights), category=category, family=family, grouped=grouped,
                       page=page, size=size, detail=detail, round_number=round_number, min_settled=min_settled,
                       only_strategy=strategy, only_band=band_filter, compact=compact, method=method,
                       only_market=only_market, positive=positive, drawdown=drawdown, refresh=refresh, column_sort=column_sort, direction=direction)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/report")
def report(
    strategy: str = Query("original", pattern="^(" + "|".join(WEIGHTS) + ")$"),
    method: str = "fijo_10",
    band: str = "principal",
    # "all" | "no_corners" | "corners_only" | un codigo de mercado exacto
    # (filtro "mercado especifico", spec 2) -- ver _market_scope_matches.
    market_scope: str = "all",
    bankroll_mode: Literal["cumulative", "per_round"] = "cumulative",
    mode: Literal["historical", "prospective"] = "historical",
    initial_capital_cents: int = Query(30_000, ge=100),
    scope: str = Query("primary", pattern="^(primary|experimental|all)$"),
    competition: str | None = None,
    period: str | None = Query(None, pattern="^(season|latest_round|round|weekend|last_7_days|last_30_days|custom)$"),
    round_number: int | None = Query(None, ge=1, le=150),
    cohort: str = Query("all", pattern="^(all|baseline|prospective)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    view: Literal["simulator", "comparison", "evolution", "risk", "live", "export"] = "simulator",
    compare_by: Literal["method", "strategy"] | None = None,
    seed: int = 7,
    n_paths: int = Query(10_000, ge=100, le=50_000),
    history_search: str = Query("", max_length=120),
    history_status: Literal["won", "lost", "void", "pending", "abstained"] | None = None,
    history_sort: Literal["kickoff", "decision_at", "probability", "price", "stake_cents", "profit_cents"] = "kickoff",
    history_direction: Literal["asc", "desc"] = "desc",
    history_page: int = Query(1, ge=1),
    history_size: int = Query(25),
    # Spec 8: pedir un lote completo por su identificador, al margen de la
    # pagina/orden/filtro de historial activos (ver `capital_lab_history`).
    history_batch: str | None = Query(None, max_length=160),
    compact: bool = False,
    include_curves: bool = False,
    part: Literal["summary"] | None = None,
    db: Session = Depends(get_db),
):
    from backend.app.services.capital_lab import capital_lab_report

    if band not in BANDS:
        raise HTTPException(status_code=422, detail="Rango de cuota desconocido")
    if period == "round" and round_number is None:
        raise HTTPException(status_code=422, detail="Indica un numero de jornada")
    if history_size not in (25, 50, 100):
        raise HTTPException(status_code=422, detail="Tamano de pagina desconocido")
    try:
        payload = capital_lab_report(
            db, view=view, strategy=strategy, method=method, band=band, market_scope=market_scope,
            bankroll_mode=bankroll_mode, mode=mode, initial_capital_cents=initial_capital_cents, scope=scope,
            competition=competition, period=period, round_number=round_number, cohort=cohort, date_from=date_from,
            date_to=date_to, compare_by=compare_by, seed=seed, n_paths=n_paths, history_search=history_search,
            history_status=history_status, history_sort=history_sort, history_direction=history_direction,
            history_page=history_page, history_size=history_size, history_batch=history_batch, compact=compact,
            include_curves=include_curves and view == "comparison" and compare_by == "strategy", part=part,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if view == "export":
        return Response(payload, media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="capital-lab-{strategy}-{method}.csv"'})
    return payload


@router.post("/custom-configs")
def create_custom_config_route(
    method: Literal["fixed", "percent", "reinvestment", "reserve", "kelly"],
    name: str = Query(..., min_length=3, max_length=64),
    params: dict = ...,
    strategy: str = Query(..., pattern="^(" + "|".join(WEIGHTS) + ")$"),
    band: str = "principal",
    market_scope: str = "all",
    bankroll_mode: Literal["cumulative", "per_round"] = "cumulative",
    initial_capital_cents: int = Query(30_000, ge=100),
    db: Session = Depends(get_db),
):
    from backend.app.services.capital_lab import create_custom_config, create_custom_ledger

    if band not in BANDS:
        raise HTTPException(status_code=422, detail="Rango de cuota desconocido")
    config = create_custom_config(db, method=method, name=name, params=params)
    ledger = create_custom_ledger(
        db, config=config, strategy=strategy, band=band, market_scope=market_scope, bankroll_mode=bankroll_mode,
        initial_capital_cents=initial_capital_cents,
    )
    db.commit()
    return {"config_id": config.id, "ledger_id": ledger.id, "created_at": ledger.created_at.isoformat() + "Z"}


@router.post("/optimal-fraction/freeze")
def freeze_optimal_fraction_route(
    strategy: str = Query(..., pattern="^(" + "|".join(WEIGHTS) + ")$"),
    band: str = "principal",
    market_scope: str = "all",
    bankroll_mode: Literal["cumulative", "per_round"] = "cumulative",
    scope: str = Query("primary", pattern="^(primary|experimental|all)$"),
    competition: str | None = None,
    period: str | None = Query(None, pattern="^(season|latest_round|round|weekend|last_7_days|last_30_days|custom)$"),
    round_number: int | None = Query(None, ge=1, le=150),
    cohort: str = Query("all", pattern="^(all|baseline|prospective)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    initial_capital_cents: int = Query(30_000, ge=100),
    db: Session = Depends(get_db),
):
    """Validacion prospectiva virtual (Capitalizacion Matematica Optimizada):
    calcula la fraccion optima AHORA sobre los filtros dados y la congela
    como una configuracion normal, con su propio seguimiento prospectivo."""
    from backend.app.services.capital_lab import freeze_optimal_capitalization

    if band not in BANDS:
        raise HTTPException(status_code=422, detail="Rango de cuota desconocido")
    if period == "round" and round_number is None:
        raise HTTPException(status_code=422, detail="Indica un numero de jornada")
    config, ledger = freeze_optimal_capitalization(
        db, strategy=strategy, band=band, market_scope=market_scope, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
        initial_capital_cents=initial_capital_cents, bankroll_mode=bankroll_mode,
    )
    db.commit()
    return {"config_id": config.id, "ledger_id": ledger.id, "name": config.name,
           "fraction": config.params["fraction"], "created_at": ledger.created_at.isoformat() + "Z"}
