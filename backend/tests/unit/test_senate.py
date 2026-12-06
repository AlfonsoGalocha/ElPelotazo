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


def test_paired_contrast_checks_same_market_and_cut_and_freezes_hypothesis():
    from backend.app.services.senate_research import evaluate_hypothesis

    rows = []
    for day in (1, 2):
        a = event(day * 10, day, day, "won", probability=.8)
        b = event(day * 10 + 1, day, day, "won", probability=.6)
        b.strategy = "corregida"
        rows.extend([a, b])
    unmatched = event(99, 1, 1, "won")
    unmatched.strategy, unmatched.market = "corregida", "btts"
    payload = deliberate([*rows, unmatched])
    (pair,) = payload["comparisons"]
    (hypothesis,) = payload["hypotheses"]
    assert pair["matches"] == 2
    assert pair["brier_delta"] > 0
    assert hypothesis["target"] == "original"
    assert evaluate_hypothesis(hypothesis, pair, {10, 20}) is None
    outcome = evaluate_hypothesis(hypothesis, pair, {10, 11})
    assert outcome["matches"] == 1
    assert outcome["state"] == "pendiente de evidencia prospectiva"
    rows[-1].captured_at = datetime(2026, 12, 2, 13)
    assert deliberate(rows)["comparisons"][0]["matches"] == 1


def test_nomination_requires_comparable_peers_and_independent_risk_filter():
    from backend.app.services.senate_candidates import nominate

    bot = dict(id=1, strategy="original", category="legionarios", universe="a", settled=100, days=20,
               fallen_at=None, method="fixed", report_id=3, net=600, initial=30_000, roi=.2,
               max_dd=.1, progression=False, estimate=dict(sample=100, days=20, growth=.2, ruin=.02, drawdown_risk=.03))
    peer = {**bot, "id": 2, "method": "percent", "net": 400, "estimate": dict(bot["estimate"], growth=.3)}
    assert nominate([bot, {**peer, "universe": "b"}], "example") == []
    (candidate,) = nominate([bot, peer], "example")
    assert candidate["bot_id"] == 1
    assert candidate["controls"]["supervisor"] == 2
    assert candidate["controls"]["senate_with_risk_filter"] is None


def test_debate_investigates_competitions_and_policy_after_critique():
    from backend.app.services.senate_debate import debate

    evidence = []
    for day, competition in ((1, "laliga"), (2, "bundesliga")):
        for index in range(3):
            match = day * 10 + index
            original = event(match * 10, match, day, "won", probability=.8 if day == 1 else .68)
            corrected = event(match * 10 + 1, match, day, "won", probability=.6 if day == 1 else .72)
            corrected.strategy = "corregida"
            for row in (original, corrected):
                row.competition = competition
                row.policy = f"version-{day}"
            evidence.extend((original, corrected))
    payload = deliberate(evidence)
    (thread,) = debate(payload["comparisons"], {"original": [{"bot_id": 1}], "corregida": [{"bot_id": 2}]})
    assert [entry["phase"] for entry in thread["interventions"]] == [3, 3, 4, 5]
    assert thread["opposite_competitions"] == ["bundesliga"]
    assert {row["segment"] for row in thread["policies"]} == {"version-1", "version-2"}
    assert thread["status"] == "crítica respaldada"


def test_reputation_shrinks_old_results_and_keeps_inconclusive_neutral():
    from datetime import timedelta

    from backend.app.services.senate import reputation

    start = datetime(2026, 1, 1)
    prior = [{"id": 1, "cutoff": start, "payload": {"hypotheses": [
        {"id": "test", "author_bot_id": 42}, {"id": "other", "author_bot_id": 43},
    ]}}]
    evidence = [
        {"session_id": 1, "hypothesis": "test", "state": "respaldada provisionalmente", "checkpoint": 100, "matches": 100},
        {"session_id": 1, "hypothesis": "other", "state": "inconclusa", "checkpoint": 100, "matches": 100},
    ]
    first = reputation(prior, evidence, start)
    later = reputation(prior, evidence, start + timedelta(days=180))
    assert first[0]["weighted_positive"] == 1
    assert later[0]["weighted_positive"] == .5
    assert later[0]["score"] < first[0]["score"]
    assert later[1]["score"] == 0
