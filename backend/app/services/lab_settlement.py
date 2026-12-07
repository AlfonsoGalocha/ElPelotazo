"""Read-only economic settlement for the two laboratories."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal

from sqlalchemy import Text, cast, func
from sqlalchemy.dialects.postgresql import ARRAY

from backend.app.db.models.core import ProviderResponse
from backend.app.normalization.competitions import EXPERIMENTAL_COMPETITIONS, PRIMARY_COMPETITIONS

SettlementMode = Literal["auto", "traditional", "early_payout"]
DETAIL_FIELDS = ("traditional_outcome", "final_score", "economic_outcome", "early_payout_evidence",
                 "promotion_source", "verified_credit_at")
WIN_MARKETS = {"home_win": 1, "away_win": -1}


def scoped_mode(mode: SettlementMode, scope, competition) -> SettlementMode:
    if mode == "early_payout" and scope != "experimental" and competition not in EXPERIMENTAL_COMPETITIONS:
        return "auto"
    return mode


def uses_early_payout(competition, mode: SettlementMode):
    return mode != "traditional" and (
        competition in PRIMARY_COMPETITIONS
        or (mode == "early_payout" and competition in EXPERIMENTAL_COMPETITIONS)
    )


def goal_leads(payload, final_score):
    """Return teams known to have led by two during regulation, or None without a complete feed."""
    fixture = payload.get("fixture") or {}
    status = (fixture.get("status") or {}).get("short")
    if status not in ("FT", "AET", "PEN"):
        return None
    teams = payload.get("teams") or {}
    home, away = ((teams.get(side) or {}).get("id") for side in ("home", "away"))
    events = payload.get("events")
    if home is None or away is None or home == away or not isinstance(events, list):
        return None
    scores = {home: 0, away: 0}
    steps = defaultdict(int)
    # The score must independently reconcile with the frozen sports result.
    fulltime = (payload.get("score") or {}).get("fulltime") or {}
    if (fulltime.get("home"), fulltime.get("away")) != final_score:
        return None
    for event in events:
        if not isinstance(event, dict):
            return None
        if event.get("type") != "Goal" or event.get("detail") == "Missed Penalty":
            continue
        time = event.get("time") or {}
        minute, extra = time.get("elapsed"), time.get("extra")
        if type(minute) is not int or minute < 1 or (extra is not None and (type(extra) is not int or extra < 0)):
            return None
        if status != "FT" and minute > 90:
            continue
        team = (event.get("team") or {}).get("id")
        if event.get("detail") not in ("Normal Goal", "Own Goal", "Penalty") or team not in scores:
            return None
        scores[team] += 1
        steps[minute, extra or 0] += 1 if team == home else -1
    if (scores[home], scores[away]) != final_score:
        return None
    balance = 0
    leads = set()
    for clock in sorted(steps):
        # Opposing goals at the same provider timestamp have no reliable
        # internal order. Only count the lead known at the end of the group.
        balance += steps[clock]
        if abs(balance) >= 2:
            leads.add(1 if balance > 0 else -1)
    return leads


def archived_goal_leads(db, matches):
    fixtures = {
        str(m.provider_id).removeprefix("api-football-"): (m.id, (m.home_goals, m.away_goals))
        for m in matches if m.status == "finished" and m.provider == "api_football"
        and m.home_goals is not None and m.away_goals is not None
    }
    if not fixtures:
        return {}
    leads = {}
    # ID lookups include events and avoid decoding the archive of league-wide feeds.
    fixture_ids = func.coalesce(ProviderResponse.params["ids"].as_string(),
                                ProviderResponse.params["id"].as_string())
    archived = db.query(ProviderResponse.params, ProviderResponse.response).filter(
        ProviderResponse.provider == "api_football", ProviderResponse.path == "/fixtures",
        fixture_ids.is_not(None),
    )
    if db.get_bind().dialect.name == "postgresql":
        archived = archived.filter(func.string_to_array(fixture_ids, "-").op("&&")(cast(list(fixtures), ARRAY(Text))))
    archived = archived.order_by(ProviderResponse.fetched_at.desc(), ProviderResponse.id.desc())
    for params, payload in archived.yield_per(64):
        if fixtures.keys().isdisjoint(str(params.get("ids") or params.get("id")).split("-")):
            continue
        for match in payload.get("response") or []:
            fixture_id = str((match.get("fixture") or {}).get("id"))
            if fixture_id not in fixtures:
                continue
            match_id, score = fixtures[fixture_id]
            if match_id in leads:
                continue
            evidence = goal_leads(match, score)
            if evidence is not None:
                leads[match_id] = evidence
        if len(leads) == len(fixtures):
            break
    return leads


def archived_promotions(db, captures):
    """Load explicitly reviewed bookmaker evidence for the exact archived quote.

    This archive channel is distinct from football feeds and quote ingestion.
    A source reference identifies the supporting terms or payment receipt.
    """
    captures = {capture.match_id: (capture, match) for capture, match in captures}
    if not captures:
        return {}
    promotions = {}
    records = db.query(ProviderResponse.provider, ProviderResponse.params, ProviderResponse.response,
                       ProviderResponse.fetched_at).filter(
        ProviderResponse.operation == "verified_early_payout",
        ProviderResponse.path == "/lab/early-payout",
        ProviderResponse.params["match_id"].as_integer().in_(captures),
    ).order_by(ProviderResponse.fetched_at.desc(), ProviderResponse.id.desc())
    for bookmaker, params, evidence, fetched_at in records:
        match_id = params.get("match_id")
        if type(match_id) is not int or match_id not in captures:
            continue
        capture, match = captures[match_id]
        market, source = params.get("market"), evidence.get("source")
        if (evidence.get("goal_lead") != 2 or market not in WIN_MARKETS
                or params.get("captured_at") != capture.captured_at.isoformat() + "Z"
                or not isinstance(source, str) or not source.strip()):
            continue
        try:
            price = Decimal(str(params["price"]))
        except (InvalidOperation, KeyError):
            continue
        if not price.is_finite() or price <= 1:
            continue
        details = {"promotion_source": source}
        if evidence.get("receipt_reference") and isinstance(evidence.get("credited_at"), str):
            try:
                credited = datetime.fromisoformat(evidence["credited_at"].replace("Z", "+00:00"))
            except ValueError:
                credited = None
            if credited is not None and credited.tzinfo is not None:
                credited = credited.astimezone(timezone.utc).replace(tzinfo=None)
                if match.kickoff_utc < credited <= fetched_at:
                    details["verified_credit_at"] = credited.isoformat() + "Z"
        promotions.setdefault((match_id, market, bookmaker, price), details)
    return promotions


def settlement_details(market, outcome, leads, score, enabled, promotion=None):
    if not enabled or market not in WIN_MARKETS or outcome not in ("won", "lost"):
        return {}
    triggered = leads is not None and WIN_MARKETS[market] in leads
    evidence = "insufficient" if leads is None else "not_triggered"
    if triggered:
        evidence = "verified" if promotion else "hypothetical"
    return {
        "traditional_outcome": outcome,
        "final_score": score,
        "economic_outcome": "won" if triggered else outcome,
        "early_payout_evidence": evidence,
        **((promotion or {}) if triggered else {}),
    }


def economic_outcome(row):
    return row.get("economic_outcome", row.get("outcome"))


def payout_stats(rows):
    counts = dict(eligible=0, verified=0, hypothetical=0, insufficient=0, converted=0, extra_profit_cents=0)
    for row in rows:
        evidence = row.get("early_payout_evidence")
        if not evidence:
            continue
        counts["eligible"] += 1
        if evidence in ("verified", "hypothetical", "insufficient"):
            counts[evidence] += 1
        if row["traditional_outcome"] == "lost" and economic_outcome(row) == "won":
            counts["converted"] += 1
            if (profit := row.get("profit_cents")) is not None:
                counts["extra_profit_cents"] += profit + row["stake_cents"]
    return counts
