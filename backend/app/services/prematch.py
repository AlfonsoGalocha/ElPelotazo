"""Provisional pre-match observations and the definitive strategy capture."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import product
import json

from sqlalchemy import func, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.app.config.settings import get_settings
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import PrematchEvent, StrategyCapture
from backend.app.normalization.competitions import competition_scope_codes
from backend.app.services.strategy_consensus import market_in_variant
from backend.app.services.strategy_shadow import BANDS, SCHEMA_VERSION, WEIGHTS, capture_strategy_due, choose, in_band

COHORTS = ("all", "no_corners", "only_corners")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def policy(settings=None):
    settings = settings or get_settings()
    values = dict(open_minutes=settings.prematch_open_minutes, close_minutes=settings.prematch_close_minutes,
                  freshness_minutes=settings.prematch_close_fresh_minutes,
                  margin=settings.prematch_switch_margin, cooldown_minutes=settings.prematch_switch_cooldown_minutes,
                  minimum=settings.shadow_min_probability,
                  confirmation_minutes=settings.max_odds_age_minutes or settings.opportunity_max_odds_age_minutes)
    if values["open_minutes"] <= values["close_minutes"]:
        raise ValueError("La apertura prepartido debe ser anterior al cierre")
    if values["freshness_minutes"] >= values["close_minutes"]:
        raise ValueError("El margen del scheduler debe terminar antes del inicio")
    version = sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]
    return {**values, "version": f"prematch-one-{version}"}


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


def evaluate(rows, previous, now, config, *, strategies=WEIGHTS):
    """Select from contemporaneous candidates and keep book and price provenance."""
    timestamp = now.isoformat()
    cohorts = {scope: [row for row in rows if scope == "all" or market_in_variant(row["market"], scope)]
               for scope in COHORTS}
    indices = {row["quote_id"]: index for index, row in enumerate(rows)}
    result = {}
    for strategy, band, scope in product(strategies, BANDS, COHORTS):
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


def _pick(state, rows):
    if not state or not state["preferred"]:
        return None
    return {**rows[state["candidate"]], **state["preferred"], "best_observed_quote": state["best"]}


def _capture_payload(match, config, states, rows, preview):
    picks = {key: _pick(state, rows) for key, state in states.items()}
    legacy = {key.removesuffix(":all"): pick for key, pick in picks.items() if key.endswith(":all")}
    reasons = {key: "selected" if pick else preview["reason"] if preview["reason"] != "captured"
               else "no_eligible_market" for key, pick in picks.items()}
    common = {}
    for row in sorted(rows, key=lambda row: (-row["price"], row["quote_id"])):
        if row["reference"] and in_band(row["price"], "principal"):
            common.setdefault(row["market"], row)
    return {"version": SCHEMA_VERSION, "selection_policy_version": config["version"],
            "scheduled_kickoff": match.kickoff_utc.isoformat(), "bands": BANDS,
            "minimum": config["minimum"], "max_age_minutes": config["confirmation_minutes"],
            "universe": preview["predictions"], "candidate_count": len(rows),
            "reason": "captured" if any(picks.values()) else preview["reason"],
            "blocked_by_quality_gate": preview["blocked_markets"], "common": list(common.values()),
            "decisions": legacy, "cohort_decisions": picks, "cohort_reasons": reasons,
            "decision_reasons": {key.removesuffix(":all"): reason for key, reason in reasons.items()
                                 if key.endswith(":all")}}


def run(db, now=None, *, experimental=False):
    """Update provisional observations and write only timely confirmations to StrategyCapture."""
    config = policy()
    supplied_time = now
    now = now or utcnow()
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres and not db.scalar(text("SELECT pg_try_advisory_xact_lock(42104, 1)")):
        return 0
    open_lead = timedelta(minutes=config["open_minutes"])
    close_lead = timedelta(minutes=config["close_minutes"])
    grace = timedelta(minutes=config["freshness_minutes"])
    matches = db.execute(select(Match.id, Match.kickoff_utc).join(Competition).where(
        Competition.code.in_(competition_scope_codes("experimental" if experimental else "primary")),
        Match.status == "scheduled", Match.kickoff_utc.between(now + close_lead - grace, now + open_lead),
        ~Match.id.in_(select(StrategyCapture.match_id)))).all()
    latest = latest_events(db, [(match.id, match.kickoff_utc) for match in matches], config)
    due = [match for match in matches if (match.id, match.kickoff_utc) not in latest or
           latest[match.id, match.kickoff_utc].observed_at < now]
    if not due:
        return 0
    cutoffs = {match.id: min(now, bounds(match.kickoff_utc, config)[1]) for match in due}
    groups = defaultdict(list)
    for match_id, cutoff in cutoffs.items():
        groups[cutoff].append(match_id)
    previews = {}
    for cutoff, match_ids in groups.items():
        previews.update(capture_strategy_due(db, cutoff, experimental=experimental,
                                            preview_match_ids=match_ids, preview_candidates=True, preview_calibration=True,
                                            restore_at_cutoff=cutoff < now))
    recorded = supplied_time or utcnow()
    count = 0
    for match in due:
        preview = previews.get(match.id)
        if preview is None:
            continue
        _, deadline = bounds(match.kickoff_utc, config)
        if recorded > deadline + grace:
            continue
        previous = latest.get((match.id, match.kickoff_utc))
        rows = preview["candidate_rows"]
        final = now >= deadline
        if not final and previous and not rows and not previous.payload["candidates"]:
            continue
        evaluated_at = cutoffs[match.id]
        states = evaluate(rows, previous.payload["states"] if previous else {}, evaluated_at, config)
        payload = None
        if final:
            payload = _capture_payload(match, config, states, rows, preview)
            insert = pg_insert if postgres else sqlite_insert
            written = db.scalar(insert(StrategyCapture).values(match_id=match.id, captured_at=recorded,
                payload=payload).on_conflict_do_nothing(index_elements=["match_id"]).returning(StrategyCapture.match_id))
            if written is None:
                continue
            count += 1
        shadow = {}
        if inputs := preview.get("calibration_inputs"):
            try:
                from backend.app.calibration_shadow.service import capture

                shadow_match, predictions, corrected = inputs
                with db.begin_nested():
                    shadow = capture(db, shadow_match, evaluated_at, recorded, predictions, corrected, rows,
                                     config, previous.payload.get("calibration_shadow", {}) if previous else {}, payload)
            except Exception:
                import logging

                logging.getLogger(__name__).exception("calibration_shadow.capture_failed match=%s", match.id)
        db.add(PrematchEvent(match_id=match.id, scheduled_kickoff=match.kickoff_utc,
                             version=config["version"], observed_at=recorded, kind="close" if final else "evaluation",
                             payload={"config": config, "states": states, "candidates": rows,
                                      "evaluated_at": evaluated_at.isoformat(), "deadline": deadline.isoformat(),
                                      "reason": preview["reason"], "calibration_shadow": shadow}))
    return count


def cohort_key(market):
    return market if market in COHORTS else "all"


def capture_choice(payload, strategy, band, market=None):
    key = f"{strategy}:{band}"
    if "cohort_decisions" in payload:
        return payload["cohort_decisions"].get(f"{key}:{cohort_key(market)}")
    return payload["decisions"].get(key)


def upcoming_provisionals(db, matches, band, market, strategies, now):
    config = policy()
    scheduled = [match for match in matches if match.status == "scheduled"
                 and bounds(match.kickoff_utc, config)[0] <= now < bounds(match.kickoff_utc, config)[1]]
    events = latest_events(db, [(match.id, match.kickoff_utc) for match in scheduled], config)
    result = {}
    for match in scheduled:
        event = events.get((match.id, match.kickoff_utc))
        if not event or event.kind != "evaluation":
            continue
        picks = {}
        for strategy in strategies:
            state = event.payload["states"].get(f"{strategy}:{band}:{cohort_key(market)}")
            pick = _pick(state, event.payload["candidates"])
            if pick and market_in_variant(pick["market"], None if market == "all" else market):
                age = now - datetime.fromisoformat(pick["fetched_at"])
                if age <= timedelta(minutes=config["confirmation_minutes"]):
                    picks[strategy] = pick
        result[match.id] = dict(decisions=picks, decision_reasons={
            strategy: "selected" if strategy in picks else event.payload["reason"]
            for strategy in strategies
        }, capture=event.observed_at.isoformat() + "Z", provisional=True)
    return result
