"""Read-only views of the temporal experiments."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import PrematchEvent
from backend.app.services import prematch, prematch_reports

router = APIRouter(prefix="/prematch", tags=["prematch"])


def combination(strategy, band, cohort):
    if strategy not in prematch.WEIGHTS or band not in prematch.BANDS or cohort not in prematch.COHORTS:
        raise HTTPException(422, "Combinación de estrategia, rango o mercados desconocida")
    return f"{strategy}:{band}:{cohort}"


def stamp(value):
    return value.isoformat() + "Z"


def _selection_summary(match, event, state_key, now, opening, closing, config):
    state = event.payload["states"].get(state_key, {}) if event else {}
    status = ("unavailable" if match.status in ("postponed", "cancelled") else
              state.get("state") if event and event.kind == "close" else
              "pending_open" if now < opening else
              "no_selection" if now > closing + timedelta(minutes=config["freshness_minutes"]) else
              "awaiting_close" if now >= closing else state.get("state", "evaluating"))
    preferred = state.get("preferred") if now < closing or event and event.kind == "close" else None
    if status == "unavailable" or status == "no_selection":
        preferred = None
    elif preferred and now < closing and (
        now - datetime.fromisoformat(preferred["origin_at"]) > timedelta(minutes=config["origin_minutes"])
        or now - datetime.fromisoformat(preferred["fetched_at"]) > timedelta(minutes=config["confirmation_minutes"])
    ):
        status, preferred = "deteriorated", None
    return {"state": status, "preferred": preferred, "best": state.get("best"),
            "execution": state.get("execution"), "changes": state.get("changes", 0)}


@router.get("/summary")
def summary(match_ids: str = Query(max_length=1800), strategy: str = "mixta_80_20",
            band: str = "principal", cohort: str = "all", compare: bool = False, db: Session = Depends(get_db)):
    key = combination(strategy, band, cohort)
    try:
        ids = {int(value) for value in match_ids.split(",")}
    except ValueError as exc:
        raise HTTPException(422, "Identificadores inválidos") from exc
    if len(ids) > 160:
        raise HTTPException(422, "Como máximo 160 partidos")
    config = prematch.policy()
    matches = db.execute(select(Match.id, Match.kickoff_utc, Match.status).where(Match.id.in_(ids))).all()
    latest = prematch.latest_events(db, [(match.id, match.kickoff_utc) for match in matches], config)
    now = prematch.utcnow()
    result = {}
    for match in matches:
        opening, closing = prematch.bounds(match.kickoff_utc, config)
        event = latest.get((match.id, match.kickoff_utc))
        item = _selection_summary(match, event, key, now, opening, closing, config)
        item.update(open=stamp(opening), close=stamp(closing), updated=stamp(event.observed_at) if event else None,
                    has_history=event is not None)
        if compare:
            item["strategies"] = {name: _selection_summary(
                match, event, f"{name}:{band}:{cohort}", now, opening, closing, config)
                for name in prematch.WEIGHTS}
        result[match.id] = item
    return result


@router.get("/matches/{match_id}")
def match_history(match_id: int, strategy: str = "mixta_80_20", band: str = "principal", cohort: str = "all",
                  page: int = Query(1, ge=1, le=10000), size: int = Query(15, ge=1, le=40),
                  db: Session = Depends(get_db)):
    key = combination(strategy, band, cohort)
    match = db.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Partido no encontrado")
    events = db.scalars(select(PrematchEvent).where(PrematchEvent.match_id == match_id)
                        .order_by(PrematchEvent.observed_at.desc(), PrematchEvent.scheduled_kickoff.desc())
                        .offset((page-1)*size).limit(size + 1)).all()
    return {"match": f"{match.home_team.canonical_name} – {match.away_team.canonical_name}",
            "page": page, "more": len(events) > size, "rows": [
                {"at": stamp(event.observed_at), "kickoff": stamp(event.scheduled_kickoff),
                 "kind": event.kind, "version": event.version, "policy": event.payload["config"],
                 "selection": {k: v for k, v in event.payload["states"].get(key, {}).items() if k != "best_history"},
                 "alternatives": [{k: row[k] for k in ("market", "line", "selection", "price", "bookmaker",
                                                       "quote_id", "origin_at", "model_version_id")}
                                  | {"probability": row["probabilities"][strategy], "score": row["scores"][strategy]}
                                  for row in event.payload["candidates"] if strategy in row["probabilities"]
                                  and (cohort == "all" or prematch.market_in_variant(row["market"], cohort))]}
                for event in events[:size]]}


def madrid_midnight(day):
    return datetime.combine(day, time(), ZoneInfo("Europe/Madrid")).astimezone(timezone.utc).replace(tzinfo=None)


@router.get("/report")
def report(protocol: str = "dynamic_12h_3h30", strategy: str = "mixta_80_20", band: str = "principal",
           cohort: str = "all", competition: str | None = None, market: str | None = None,
           start: date | None = None, end: date | None = None, method: str | None = None,
           capital: int = Query(30000, ge=100, le=100000000), page: int = Query(1, ge=1, le=10000),
           size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db)):
    combination(strategy, band, cohort)
    if protocol not in prematch.PROTOCOLS or start and end and start > end:
        raise HTTPException(422, "Protocolo o periodo no válido")
    try:
        return prematch_reports.report(db, protocol, strategy, band, cohort, competition,
                                       madrid_midnight(start) if start else None,
                                       madrid_midnight(end + timedelta(days=1)) if end and end < date.max else None,
                                       market, method, capital, page, size)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/ranking")
def ranking(protocol: str = "dynamic_12h_3h30", cohort: str = "all", competition: str | None = None,
            market: str | None = None, start: date | None = None, end: date | None = None,
            capital: int = Query(30000, ge=100, le=100000000), db: Session = Depends(get_db)):
    if protocol not in ("early_12h", "dynamic_12h_3h30") or cohort not in prematch.COHORTS:
        raise HTTPException(422, "Protocolo o cohorte no clasificable")
    if start and end and start > end:
        raise HTTPException(422, "Periodo no válido")
    args = (protocol, cohort, competition, madrid_midnight(start) if start else None,
            madrid_midnight(end + timedelta(days=1)) if end and end < date.max else None, market, capital)
    if db.get_bind().dialect.name != "postgresql":
        return prematch_reports.ranking(db, *args)
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    revision = db.scalar(text("SELECT pg_current_snapshot()::text"))
    from backend.app.services.capital_ranking import CACHE, quality

    key = ("prematch-ranking", prematch.policy()["version"], quality.VERSION, revision,
           prematch.utcnow().replace(second=0, microsecond=0), args)
    return CACHE.get(key, lambda: prematch_reports.ranking(db, *args))
