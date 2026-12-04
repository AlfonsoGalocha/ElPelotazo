"""Read-only projections for Hoy and consensus research."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from backend.app.db.database import get_db
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.normalization.competitions import CONTINENTAL_CHAMPIONS, competition_scope_codes
from backend.app.schemas.match import MatchOut
from backend.app.services.strategy_consensus import MADRID, agreements, market_in_variant
from backend.app.services.strategy_shadow import BANDS, WEIGHTS, strategy_report
from backend.app.services.prematch import bounds, policy, upcoming_provisionals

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


@router.get("/strategies/consensus")
def strategy_consensus(band: str = "principal", scope: Scope = "primary", competition: str | None = None,
                       market: str | None = Query(None, max_length=100), db: Session = Depends(get_db)):
    _check_band(band)
    return strategy_report(db, band, competition, scope=scope, market=market,
                           dashboard={"view": "consensus", "focus": "original"})
