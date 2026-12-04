"""Shared prospective observations. Temporal protocols never rewrite legacy captures."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import product
import json

from sqlalchemy import and_, exists, func, or_, select, text, tuple_

from backend.app.config.settings import get_settings
from backend.app.db.models.matches import Match, MatchOdds
from backend.app.db.models.publication import PrematchEvent
from backend.app.services.strategy_consensus import market_in_variant
from backend.app.services.strategy_shadow import BANDS, WEIGHTS, capture_strategy_due, choose

PROTOCOLS = ("original_5h", "early_12h", "dynamic_12h_3h30", "historical_best")
COHORTS = ("all", "no_corners", "only_corners")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def policy(settings=None):
    settings = settings or get_settings()
    values = dict(open_minutes=settings.prematch_open_minutes, close_minutes=settings.prematch_close_minutes,
                  origin_minutes=settings.prematch_origin_minutes, freshness_minutes=settings.prematch_close_fresh_minutes,
                  margin=settings.prematch_switch_margin, cooldown_minutes=settings.prematch_switch_cooldown_minutes,
                  minimum=settings.shadow_min_probability,
                  confirmation_minutes=settings.max_odds_age_minutes or settings.opportunity_max_odds_age_minutes)
    if values["open_minutes"] <= values["close_minutes"]:
        raise ValueError("La apertura prepartido debe ser anterior al cierre")
    version = sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]
    return {**values, "version": f"prematch-v1-{version}"}


def bounds(kickoff, config):
    return (kickoff - timedelta(minutes=config["open_minutes"]),
            kickoff - timedelta(minutes=config["close_minutes"]))


def opportunity(row):
    return row["market"], row["line"], row["selection"]


def _index(quote, indices):
    return indices.get(quote["quote_id"]) if quote else None


def _reference(quote):
    return {key: quote[key] for key in ("market", "line", "selection", "quote_id", "price", "bookmaker",
                                       "origin_at", "fetched_at", "recorded_at", "probability",
                                       "score", "ev", "model_version_id", "prediction_id", "prediction_at", "research_quality")}


def evaluate(rows, previous, now, config):
    """Select from contemporaneous candidates and keep book and price provenance."""
    timestamp = now.isoformat()
    cohorts = {scope: [row for row in rows if scope == "all" or market_in_variant(row["market"], scope)]
               for scope in COHORTS}
    indices = {row["quote_id"]: index for index, row in enumerate(rows)}
    result = {}
    for strategy, band, scope in product(WEIGHTS, BANDS, COHORTS):
        key = f"{strategy}:{band}:{scope}"
        old = previous.get(key, {})
        eligible = cohorts[scope]
        best = choose(eligible, strategy, band, config["minimum"])
        incumbent = old.get("preferred")
        same = [row for row in eligible if incumbent and opportunity(row) == opportunity(incumbent)]
        current = choose(same, strategy, band, config["minimum"])
        reason = "no_eligible_market"
        if best and not incumbent:
            reason = "first_valid" if not old.get("initial") else "validity_restored"
        elif incumbent and not current:
            reason = "incumbent_invalid_replaced" if best else (
                "market_missing_or_stale" if not same else "price_probability_or_ev_invalid")
        elif current:
            reason = "incumbent_retained"
            if opportunity(best) != opportunity(current):
                improvement = best["score"] - current["score"]
                last_switch = old.get("last_switch")
                cooling = last_switch and now - datetime.fromisoformat(last_switch) < timedelta(
                    minutes=config["cooldown_minutes"])
                margin = config["margin"] * (2 if cooling else 1)
                if improvement > margin:
                    reason = "score_improvement"
                else:
                    best = current
                    reason = "hysteresis"
            else:
                best = current

        previous_preferred = incumbent or old.get("last_preferred")
        changed = best and previous_preferred and opportunity(best) != opportunity(previous_preferred)
        best_history = dict(old.get("best_history", {}))
        track = {identity: (entry["market"], entry["line"], entry["selection"])
                 for identity, entry in best_history.items()}
        if best:
            track[json.dumps(opportunity(best))] = opportunity(best)
        if track:
            by_identity = {value: key for key, value in track.items()}
            for quote in eligible:
                identity = by_identity.get(opportunity(quote))
                if identity is None or strategy not in quote["probabilities"]:
                    continue
                stored = best_history.get(identity)
                if stored is None or quote["price"] > stored["price"]:
                    probability = quote["probabilities"][strategy]
                    candidate = {**quote, "probability": probability, "score": quote["scores"][strategy],
                                 "ev": probability * quote["price"] - 1}
                    best_history[identity] = {**_reference(candidate), "observed_at": timestamp}
        active_identity = opportunity(best or previous_preferred) if best or previous_preferred else None
        observed = best_history.get(json.dumps(active_identity))
        improved = incumbent and best and observed and old.get("best") and observed["price"] > old["best"]["price"]
        state = ("market_replaced" if changed else "improved" if improved else "provisional" if best else
                 "deteriorated" if previous_preferred else "no_selection")
        first = ({**_reference(best), "observed_at": timestamp} if best and not old.get("initial") else old.get("initial"))
        result[key] = {
            "state": state, "reason": reason, "initial": first,
            "preferred": _reference(best) if best else None, "best": observed, "best_history": best_history,
            "last_preferred": _reference(best) if best and not incumbent else (old.get("last_preferred") if best else previous_preferred),
            "candidate": _index(best, indices), "incumbent": _index(current, indices),
            "changes": old.get("changes", 0) + int(bool(changed)),
            "preferred_since": timestamp if best and (not incumbent or changed) else old.get("preferred_since"),
            "last_switch": timestamp if changed else old.get("last_switch"),
        }
    return result


def freeze(states, last_observed, deadline, config, *, recorded=None, live_ids=None):
    result = {}
    fresh = last_observed and timedelta(0) <= deadline - last_observed <= timedelta(minutes=config["freshness_minutes"])
    recorded = recorded or deadline
    fresh = fresh and deadline <= recorded <= deadline + timedelta(minutes=config["freshness_minutes"])
    for key, state in states.items():
        current = state["preferred"]
        valid = fresh and current and (live_ids is None or current["quote_id"] in live_ids) and all(
            timedelta(0) <= deadline - datetime.fromisoformat(current[field]) <= timedelta(minutes=config[limit])
            for field, limit in (("origin_at", "origin_minutes"), ("fetched_at", "confirmation_minutes"))
        )
        execution = {**current, "effective_at": deadline.isoformat(),
                     "observed_at": last_observed.isoformat(), "recorded_at_execution": recorded.isoformat()} if valid else None
        result[key] = {**state, "state": "frozen" if execution else "no_selection",
                       "reason": "closed" if execution else "no_verifiable_quote_at_close",
                       "execution": execution}
    return result


def latest_events(db, epochs, config):
    if not epochs:
        return {}
    recent = (select(PrematchEvent.match_id, PrematchEvent.scheduled_kickoff,
                     func.max(PrematchEvent.observed_at).label("stamp"))
              .where(PrematchEvent.version == config["version"],
                     tuple_(PrematchEvent.match_id, PrematchEvent.scheduled_kickoff).in_(epochs))
              .group_by(PrematchEvent.match_id, PrematchEvent.scheduled_kickoff).subquery())
    events = db.scalars(select(PrematchEvent).join(recent, (PrematchEvent.match_id == recent.c.match_id)
                                & (PrematchEvent.scheduled_kickoff == recent.c.scheduled_kickoff)
                                & (PrematchEvent.observed_at == recent.c.stamp))
                        .where(PrematchEvent.version == config["version"]))
    return {(event.match_id, event.scheduled_kickoff): event for event in events}


def run(db, now=None):
    config = policy()
    production = now is None
    now = now or utcnow()
    if db.get_bind().dialect.name == "postgresql":
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(42104, 1)")):
            return 0
    open_lead = timedelta(minutes=config["open_minutes"])
    close_lead = timedelta(minutes=config["close_minutes"])
    previous_evaluation = exists(select(PrematchEvent.match_id).where(
        PrematchEvent.match_id == Match.id, PrematchEvent.scheduled_kickoff == Match.kickoff_utc,
        PrematchEvent.version == config["version"], PrematchEvent.kind == "evaluation",
    ))
    matches = db.execute(select(Match.id, Match.kickoff_utc, Match.status).where(
        Match.kickoff_utc <= now + open_lead,
        or_(and_(Match.kickoff_utc > now, Match.status == "scheduled"),
            and_(Match.kickoff_utc > now - timedelta(days=2), previous_evaluation)),
    )).all()
    rescheduled = db.execute(select(PrematchEvent.match_id, PrematchEvent.scheduled_kickoff).join(
        Match, Match.id == PrematchEvent.match_id,
    ).where(PrematchEvent.version == config["version"], PrematchEvent.kind == "evaluation",
            PrematchEvent.scheduled_kickoff != Match.kickoff_utc,
            PrematchEvent.scheduled_kickoff >= now - timedelta(days=2)).distinct()).all()
    latest = latest_events(db, [(match.id, match.kickoff_utc) for match in matches] + rescheduled, config)
    ids = []
    eligible = []
    for match in matches:
        previous = latest.get((match.id, match.kickoff_utc))
        if previous and (previous.kind != "evaluation" or previous.observed_at >= now):
            continue
        if match.status != "scheduled" and not previous:
            continue
        if match.status == "scheduled" and now <= match.kickoff_utc - close_lead:
            ids.append(match.id)
        eligible.append((match, previous))
    candidates = {}
    if ids:
        for experimental in (False, True):
            candidates.update(capture_strategy_due(db, now, experimental=experimental,
                preview_match_ids=ids, preview_candidates=True, origin_max_age_minutes=config["origin_minutes"]))
    recorded = utcnow() if production else now
    closing_ids = [match.id for match, previous in eligible if previous and recorded >= match.kickoff_utc - close_lead]
    current_ids = set(db.scalars(select(MatchOdds.history_quote_id).where(
        MatchOdds.match_id.in_(closing_ids), MatchOdds.snapshot_type == "pre_match"))) if closing_ids else set()
    count = 0
    for match, previous in eligible:
        if match.id not in candidates and not previous:
            continue
        deadline = match.kickoff_utc - close_lead
        history = previous.payload["states"] if previous else {}
        rows = candidates.get(match.id, {}).get("candidate_rows", [])
        kind = "evaluation"
        if match.status in ("cancelled", "postponed"):
            states = {}
            rows = []
            kind = "cancelled"
        elif recorded >= deadline:
            kind = "close"
            if recorded == deadline and match.id in candidates:
                history = evaluate(rows, history, now, config)
                states = freeze(history, now, deadline, config)
            else:
                rows = []
                states = freeze(history, previous.observed_at if previous else None, deadline, config, recorded=recorded, live_ids=current_ids)
        else:
            if not rows and previous and not previous.payload["candidates"]:
                continue
            states = evaluate(rows, history, now, config)
        if previous and previous.observed_at >= recorded:
            continue
        db.add(PrematchEvent(match_id=match.id, scheduled_kickoff=match.kickoff_utc,
                             version=config["version"], observed_at=recorded, kind=kind,
                             payload={"config": config, "states": states, "candidates": rows,
                                      "evaluated_at": now.isoformat(), "deadline": deadline.isoformat()}))
        count += 1
    for match_id, kickoff in rescheduled:
        previous = latest[match_id, kickoff]
        if previous.kind != "evaluation" or previous.observed_at >= recorded:
            continue
        db.add(PrematchEvent(match_id=match_id, scheduled_kickoff=kickoff, version=config["version"],
                             observed_at=recorded, kind="cancelled",
                             payload={"config": config, "states": {}, "candidates": [],
                                      "evaluated_at": now.isoformat(),
                                      "deadline": bounds(kickoff, config)[1].isoformat(),
                                      "reason": "kickoff_changed"}))
        count += 1
    return count
