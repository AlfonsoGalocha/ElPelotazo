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
from backend.app.services.strategy_shadow import BANDS, STRATEGY_CAPTURE_LEAD, WEIGHTS, capture_strategy_due, strategy_report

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
    previews = {}
    if preview:
        from backend.app.normalization.competitions import EXPERIMENTAL_COMPETITIONS

        for experimental in (False, True):
            pending = [match.id for match in matches if match.id not in cuts and match.status == "scheduled"
                       and now < match.kickoff_utc <= now + STRATEGY_CAPTURE_LEAD
                       and (match.competition.code in EXPERIMENTAL_COMPETITIONS) == experimental]
            if pending:
                previews.update(capture_strategy_due(db, now, experimental=experimental,
                    preview_match_ids=pending[:20], preview_decisions=True))
    rows = []
    for match in matches:
        cut = cuts.get(match.id)
        opens = match.kickoff_utc - STRATEGY_CAPTURE_LEAD
        live = previews.get(match.id)
        decisions = cut["decisions"] if cut else {}
        reasons = cut["decision_reasons"] if cut else {}
        if live:
            for strategy in WEIGHTS:
                key = f"{strategy}:{band}"
                pick = live["decisions"].get(key)
                decisions[strategy] = pick if pick and market_in_variant(pick["market"], market) else None
                reasons[strategy] = live["decision_reasons"].get(key)
        rows.append({"match": MatchOut.model_validate(match), "capture": cut["capture"] if cut else None,
                     "preview_at": now.isoformat() + "Z" if live else None,
                     "window_opens": opens.isoformat() + "Z",
                     "quality_gate_blocked": cut.get("quality_gate_blocked") if cut else None,
                     "capture_state": "captured" if cut else "closed" if match.kickoff_utc <= now or match.status != "scheduled"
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
