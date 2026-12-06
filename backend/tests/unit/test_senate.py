from datetime import datetime
from types import SimpleNamespace

from backend.app.services.senate import deliberate


def event(identifier, match, day, status, probability=.7, odds=1.5):
    return SimpleNamespace(
        id=identifier, strategy="original", band="principal", market_scope="all",
        match_id=match, market="home_win", kickoff_utc=datetime(2026, 12, day, 15),
        probability=probability, odds_price=odds, status=status,
    )


def test_deduplicates_bots_and_uses_auditable_sensitivity():
    payload = deliberate([
        event(1, 21, 1, "won", odds=2.2), event(2, 21, 1, "won", odds=2.2),
        event(3, 22, 2, "lost"),
    ])
    assert len(payload["delegations"]) == 8
    assert payload["effective_events"] == 2
    group = payload["delegations"][0]
    evidence = group["evidence"][0]
    assert evidence["sample"] == 2
    assert evidence["decision_ids"] == [1, 3]
    assert evidence["fixed_result_eur"] == 2
    assert evidence["without_best_day_eur"] == -10
    assert [row["kind"] for row in group["interventions"]] == ["defensa", "crítica", "réplica"]


def test_conflicting_replicas_are_omitted():
    payload = deliberate([event(1, 21, 1, "won"), event(2, 21, 1, "lost"), event(3, 22, 2, "won")])
    evidence = payload["delegations"][0]["evidence"][0]
    assert evidence["conflicts_excluded"] == 1
    assert evidence["decision_ids"] == [3]
    assert evidence["without_best_day_eur"] is None


def test_future_settlement_is_excluded_and_revision_is_idempotent(db_session):
    from datetime import timedelta

    from backend.app.services.bot_center_engine import capture_bot_center_due, settle_bot_center_due
    from backend.app.services.senate import evidence_rows, run
    from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match, make_static_bot

    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=2))
    make_static_bot(db, league.code)
    db.add(capture_for(match, captured_at=NOW + timedelta(minutes=5), decisions={
        "original:1.35-1.50": decision(price=1.45),
    }))
    db.flush()
    assert capture_bot_center_due(db, now=NOW + timedelta(minutes=6)) >= 1
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    settled = NOW + timedelta(hours=5)
    settle_bot_center_due(db, now=settled)
    assert list(evidence_rows(db, settled - timedelta(seconds=1))) == []
    assert len(list(evidence_rows(db, settled))) == 1
    empty = run(db, settled - timedelta(seconds=1))
    session = run(db, settled)
    assert empty != session
    assert run(db, settled + timedelta(seconds=1)) == session
