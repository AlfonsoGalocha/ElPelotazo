"""Read-only projections for Hoy and consensus research."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from backend.app.db.database import get_db
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture
from backend.app.normalization.competitions import CONTINENTAL_CHAMPIONS, competition_scope_codes
from backend.app.schemas.match import MatchOut
from backend.app.services.strategy_consensus import MADRID, agreements, market_in_variant
from backend.app.services.strategy_shadow import BANDS, WEIGHTS, strategy_report
from backend.app.services.prematch import bounds, capture_choice, latest_events, policy, upcoming_provisionals

router = APIRouter()
Scope = Literal["primary", "experimental", "all"]


def _check_band(band):
    if band not in BANDS:
        raise HTTPException(422, "Rango experimental desconocido")


@router.get("/strategies/home")
def strategy_home(day: date, band: str = "principal", scope: Scope = "primary", competition: str | None = None,
                  market: str | None = Query(None, max_length=100), preview: bool = False, db: Session = Depends(get_db)):
    _check_band(band)
    start = datetime.combine(day, time.min, tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)
    codes = set(competition_scope_codes(scope))
    if competition:
        codes.intersection_update(CONTINENTAL_CHAMPIONS if competition == "continental_champions" else (competition,))
    matches = db.query(Match).join(Competition).options(joinedload(Match.competition), joinedload(Match.home_team),
        joinedload(Match.away_team)).filter(Competition.code.in_(codes), Match.kickoff_utc >= start,
        Match.kickoff_utc < end).order_by(Match.kickoff_utc, Match.id).all()
    report = strategy_report(db, band, competition, scope=scope, market=market,
        date_from=start.date(), date_to=(end - timedelta(microseconds=1)).date(), dashboard={"view": "home", "focus": "original"})
    cuts = {row["match_id"]: row for row in report["history"]}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    config = policy()
    previews = upcoming_provisionals(db, [match for match in matches if match.id not in cuts], band, market, WEIGHTS, now)
    rows = []
    for match in matches:
        cut = cuts.get(match.id)
        opens, closes = bounds(match.kickoff_utc, config)
        live = previews.get(match.id)
        current = cut or live or {}
        decisions = current.get("decisions", {})
        reasons = current.get("decision_reasons", {})
        rows.append({"match": MatchOut.model_validate(match), "capture": cut["capture"] if cut else None,
                     "preview_at": live["capture"] if live else None,
                     "window_opens": opens.isoformat() + "Z",
                     "quality_gate_blocked": cut.get("quality_gate_blocked") if cut else None,
                     "capture_state": "captured" if cut else "closed" if closes <= now or match.status != "scheduled"
                                      else "outside" if opens > now else "waiting",
                     "decisions": decisions, "reasons": reasons,
                     "agreement": [{"market": next(iter(votes.values()))["market"], "strategies": list(votes)}
                                   for votes in agreements({"decisions": decisions})]})
    return {"day": day, "band": band, "bands": BANDS, "strategies": report["strategies"], "rows": rows}


@router.get("/strategies/today")
def strategy_today(db: Session = Depends(get_db)):
    """One selection per fixture using the historical strategy leaderboard."""
    local_now = datetime.now(MADRID)
    day = local_now.date()
    now = local_now.astimezone(timezone.utc).replace(tzinfo=None)
    start = datetime.combine(day, time.min, tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)
    matches = db.query(Match).join(Competition).options(joinedload(Match.competition), joinedload(Match.home_team),
        joinedload(Match.away_team)).filter(Competition.code.in_(competition_scope_codes("all")),
        Competition.enabled.is_not(False), Match.kickoff_utc >= start, Match.kickoff_utc < end
    ).order_by(Match.kickoff_utc, Match.id).all()
    if not matches:
        return {"day": day, "rows": []}

    cuts = {cut.match_id: cut for cut in db.query(StrategyCapture).filter(
        StrategyCapture.match_id.in_([match.id for match in matches]))}
    config = policy()
    open_epochs = [(match.id, match.kickoff_utc) for match in matches
                   if match.id not in cuts and match.status == "scheduled"
                   and bounds(match.kickoff_utc, config)[0] <= now < bounds(match.kickoff_utc, config)[1]]
    events = latest_events(db, open_epochs, config)
    variants = ("all", "no_corners", "only_corners")
    leaderboard = strategy_report(db, scope="all", kickoff_before=start,
                                  dashboard={"view": "ranking", "focus": "original"})
    records = {(row["strategy"], row["band"], row["variant"]): row for row in leaderboard["ranking"]}
    rows = []
    for match in matches:
        cut = cuts.get(match.id)
        event = events.get((match.id, match.kickoff_utc))
        opens, closes = bounds(match.kickoff_utc, config)
        candidates = []
        if cut or (event and event.kind == "evaluation"):
            for strategy in WEIGHTS:
                for band in BANDS:
                    for variant in variants:
                        if cut:
                            pick = capture_choice(cut.payload, strategy, band, variant)
                        else:
                            state = event.payload["states"].get(f"{strategy}:{band}:{variant}")
                            pick = state["preferred"] if state else None
                            if pick:
                                fetched = datetime.fromisoformat(pick["fetched_at"])
                                if not fetched <= now <= fetched + timedelta(minutes=config["confirmation_minutes"]):
                                    continue
                        if not pick or not market_in_variant(pick["market"], None if variant == "all" else variant):
                            continue
                        record = records.get((strategy, band, variant))
                        candidates.append({
                            "market": pick["market"], "price": pick["price"],
                            "probability": pick["probability"], "strategy": strategy,
                            "band": band, "variant": variant, "history": record,
                        })
        rows.append({
            "match": MatchOut.model_validate(match),
            "pick": max(candidates, key=_today_pick_rank, default=None),
            "confirmed": cut is not None, "window_opens": opens.isoformat() + "Z",
            "state": "closed" if cut or now >= closes or match.status != "scheduled"
                     else "outside" if now < opens else "waiting",
        })
    return {"day": day, "rows": rows}


def _today_pick_rank(pick):
    record = pick["history"]
    if record:
        return True, record["accuracy"], record["profit_cents"], record["settled"]
    return False, pick["probability"], pick["probability"] * pick["price"] - 1, 0


@router.get("/strategies/consensus")
def strategy_consensus(band: str = "principal", scope: Scope = "primary", competition: str | None = None,
                       market: str | None = Query(None, max_length=100), db: Session = Depends(get_db)):
    _check_band(band)
    return strategy_report(db, band, competition, scope=scope, market=market,
                           dashboard={"view": "consensus", "focus": "original"})
