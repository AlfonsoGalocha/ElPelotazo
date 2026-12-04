from datetime import datetime, timedelta

import pytest

from backend.app.services import prematch


NOW = datetime(2026, 12, 4, 12)
KEY = "mixta_80_20:1.20-1.90:all"


def candidate(uid, price, score, *, market="home_win", line=None, last=NOW, probability=.82):
    return {"quote_id": uid, "market": market, "line": line, "selection": "yes", "bookmaker": "Book",
            "price": price, "scores": dict.fromkeys(prematch.WEIGHTS, score),
            "probabilities": dict.fromkeys(prematch.WEIGHTS, probability),
            "origin_at": last.isoformat(), "fetched_at": last.isoformat(), "recorded_at": last.isoformat(),
            "reference": {"houses": 2}, "prediction_at": last.isoformat(), "model_version_id": 1, "prediction_id": 1, "research_quality": {}}


@pytest.fixture
def config():
    return prematch.policy()


def test_window_open_and_close(config):
    kickoff = NOW
    assert prematch.bounds(kickoff, config) == (NOW - timedelta(hours=12), NOW - timedelta(hours=5))


def test_initial_and_best_are_distinct_from_current_and_execution(config):
    initial = prematch.evaluate([candidate(1, 1.45, .68)], {}, NOW, config)
    worse = prematch.evaluate([candidate(2, 1.35, .63)], initial, NOW + timedelta(minutes=5), config)
    better = prematch.evaluate([candidate(3, 1.52, .69)], worse, NOW + timedelta(minutes=10), config)
    assert worse[KEY]["initial"]["price"] == worse[KEY]["best"]["price"] == 1.45
    assert worse[KEY]["preferred"]["price"] == 1.35
    assert better[KEY]["state"] == "improved"
    assert better[KEY]["initial"]["price"] == 1.45
    assert better[KEY]["best"]["price"] == 1.52
    before_close = prematch.evaluate([candidate(4, 1.43, .64)], better, NOW + timedelta(minutes=15), config)
    assert before_close[KEY]["preferred"]["price"] == 1.43
    assert before_close[KEY]["best"]["price"] == 1.52
    assert initial[KEY]["preferred"]["price"] == 1.45


def test_replacement_and_stability(config):
    old = candidate(1, 1.45, .70)
    close = candidate(2, 1.50, .71, market="over_15")
    better = candidate(3, 1.58, .77, market="over_15")
    data = prematch.evaluate([old], {}, NOW, config)
    held = prematch.evaluate([old, close], data, NOW + timedelta(minutes=5), config)
    assert held[KEY]["reason"] == "hysteresis"
    replaced = prematch.evaluate([old, better], held, NOW + timedelta(minutes=10), config)
    assert replaced[KEY]["changes"] == 1
    assert replaced[KEY]["preferred"]["market"] == "over_15"
    backward = prematch.evaluate([candidate(4, 1.48, .79), better], replaced, NOW + timedelta(minutes=15), config)
    assert backward[KEY]["changes"] == 1
    restored = prematch.evaluate([candidate(5, 1.40, .73)], replaced, NOW + timedelta(minutes=15), config)
    assert restored[KEY]["changes"] == 2
    assert restored[KEY]["best"]["price"] == 1.45


def test_deterioration_out_of_range_wrong_line_and_cohorts(config):
    old = candidate(1, 1.45, .70, market="total", line=1.5)
    candidates = [candidate(2, 1.95, .80, market="total", line=1.5),
                  candidate(3, 1.22, .71, market="total", line=2.5, probability=.70),
                  candidate(4, 1.47, .77, market="corners_over", line=7.5)]
    data = prematch.evaluate([old], {}, NOW, config)
    result = prematch.evaluate(candidates, data, NOW + timedelta(minutes=5), config)
    assert len(result) == 8 * 6 * 3
    assert result[KEY]["preferred"]["quote_id"] == 4
    goals = result["mixta_80_20:1.20-1.90:no_corners"]
    assert goals["state"] == "deteriorated"
    assert goals["preferred"] is None
    assert goals["best"]["line"] == 1.5
    assert result["original:1.20-1.34:only_corners"]["preferred"] is None


def test_one_capture_after_provisional_and_no_early_bot_or_capital_movement(db_session, monkeypatch, config):
    from backend.app.db.models.bot_center import BotCenterDecision
    from backend.app.db.models.capital_lab import CapitalLabTicket
    from backend.app.db.models.publication import PrematchEvent, StrategyCapture
    from backend.app.services import bot_center_engine, capital_lab
    from backend.app.services.strategy_consensus import agreements
    from backend.tests.unit.test_bot_center import make_league, make_match, make_static_bot

    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW + timedelta(hours=12))
    deadline = fixture.kickoff_utc - timedelta(hours=5)
    _, _, ledger = make_static_bot(db, league.code, band="1.20-1.90", stake_cents=1000, now=NOW)
    quotes = [candidate(1, 1.52, .68)]

    def preview(_db, cutoff, *, preview_match_ids, **kwargs):
        return {mid: {"candidate_rows": quotes, "predictions": 1, "blocked_markets": [],
                      "reason": "no_eligible_market" if quotes else "no_valid_quotes"} for mid in preview_match_ids}

    monkeypatch.setattr(prematch, "capture_strategy_due", preview)
    assert prematch.run(db, NOW - timedelta(microseconds=1)) == 0
    assert prematch.run(db, NOW) == 0
    db.flush()
    available = prematch.upcoming_provisionals(db, [fixture], "1.20-1.90", None, prematch.WEIGHTS, NOW)
    assert available[fixture.id]["provisional"]
    assert set(available[fixture.id]["decisions"]) == set(prematch.WEIGHTS)
    assert len(agreements(available[fixture.id])[0]) == 8
    assert bot_center_engine.capture_bot_center_due(db, now=NOW) == 0
    assert capital_lab.capture_capital_lab_due(db, now=NOW) == 0
    assert db.query(CapitalLabTicket).count() == 0
    assert ledger.available_cents == 30000

    later = NOW + timedelta(hours=2)
    replacement = candidate(3, 1.58, .77, market="over_1_5", last=later)
    quotes[:] = [candidate(2, 1.40, .65, last=later), replacement]
    assert prematch.run(db, later) == 0
    db.flush()
    assert db.query(StrategyCapture).count() == 0
    available = prematch.upcoming_provisionals(db, [fixture], "1.20-1.90", None, prematch.WEIGHTS, later)
    assert available[fixture.id]["decisions"]["original"]["market"] == "over_1_5"

    quotes[:] = [candidate(4, 1.43, .73, market="over_1_5", last=deadline)]
    assert prematch.run(db, deadline) == 1
    db.flush()
    assert prematch.run(db, deadline + timedelta(minutes=3)) == 0
    assert prematch.upcoming_provisionals(db, [fixture], "1.20-1.90", None, prematch.WEIGHTS, deadline) == {}
    capture = db.get(StrategyCapture, fixture.id)
    decision = capture.payload["decisions"]["original:1.20-1.90"]
    assert decision["price"] == 1.43 and decision["best_observed_quote"]["price"] == 1.58
    assert capture.captured_at == deadline
    assert db.query(PrematchEvent).count() == 3
    assert bot_center_engine.capture_bot_center_due(db, now=deadline) == 1
    assert bot_center_engine.capture_bot_center_due(db, now=deadline + timedelta(minutes=1)) == 0
    ticket = db.query(BotCenterDecision).one()
    assert ticket.odds_price == 1.43 and ticket.strategy_schema_version == config["version"]
    assert ledger.available_cents == 29000
    assert capital_lab.capture_capital_lab_due(db, now=deadline) > 0
    assert all(ticket.price == 1.43 for ticket in db.query(CapitalLabTicket))


def test_late_scheduler_does_not_backfill_and_on_time_abstention_is_immutable(db_session, monkeypatch):
    from backend.app.db.models.publication import StrategyCapture
    from backend.tests.unit.test_bot_center import make_league, make_match
    db = db_session
    league, season = make_league(db)
    missed = make_match(db, league, season, kickoff=NOW + timedelta(hours=4, minutes=30))
    due = make_match(db, league, season, kickoff=NOW + timedelta(hours=5))
    monkeypatch.setattr(prematch, "capture_strategy_due", lambda _db, _now, preview_match_ids, **_: {
        mid: {"candidate_rows": [], "predictions": 1, "blocked_markets": [], "reason": "no_valid_quotes"}
        for mid in preview_match_ids})
    assert prematch.run(db, NOW) == 1
    db.flush()
    assert db.get(StrategyCapture, missed.id) is None
    capture = db.get(StrategyCapture, due.id)
    assert capture.payload["reason"] == "no_valid_quotes"
    assert not any(capture.payload["decisions"].values())
    assert prematch.run(db, NOW + timedelta(minutes=5)) == 0


def test_delayed_scheduler_only_evaluates_data_available_at_deadline(db_session, monkeypatch):
    from backend.app.db.models.publication import StrategyCapture
    from backend.tests.unit.test_bot_center import make_league, make_match
    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW + timedelta(hours=5))

    def preview(_db, cutoff, **_):
        assert cutoff == NOW
        return {fixture.id: {"candidate_rows": [candidate(1, 1.43, .73)],
                             "predictions": 1, "blocked_markets": [], "reason": "no_eligible_market"}}

    monkeypatch.setattr(prematch, "capture_strategy_due", preview)
    actual = NOW + timedelta(minutes=5)
    assert prematch.run(db, actual) == 1
    assert db.get(StrategyCapture, fixture.id).captured_at == actual
