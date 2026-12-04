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
            "prediction_at": last.isoformat(), "model_version_id": 1, "prediction_id": 1, "research_quality": {}}


@pytest.fixture
def config():
    return prematch.policy()


def test_window_open_and_close(config):
    kickoff = NOW
    assert prematch.bounds(kickoff, config) == (NOW - timedelta(hours=12), NOW - timedelta(hours=3, minutes=30))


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
    frozen = prematch.freeze(before_close, NOW + timedelta(minutes=15), NOW + timedelta(minutes=20), config, live_ids={4})
    assert frozen[KEY]["execution"]["price"] == 1.43
    assert frozen[KEY]["best"]["price"] == 1.52
    assert initial[KEY]["preferred"]["price"] == 1.45
    assert before_close[KEY].get("execution") is None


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


@pytest.mark.parametrize("offset,delay,ids,origin", [
    (16, 0, {1}, 0), (5, 16, {1}, 0), (5, 0, set(), 0), (5, 0, {1}, -181), (-1, 0, {1}, 0),
])
def test_close_rejects_stale_unverifiable_and_future_observations(config, offset, delay, ids, origin):
    deadline = NOW + timedelta(minutes=10)
    observed = deadline - timedelta(minutes=offset)
    selection = prematch.evaluate([candidate(1, 1.45, .63, last=NOW + timedelta(minutes=origin))], {}, observed, config)
    frozen = prematch.freeze(selection, observed, deadline, config, recorded=deadline + timedelta(minutes=delay), live_ids=ids)
    assert frozen[KEY]["execution"] is None


def test_scheduler_restart_capture_close_report_and_pilot(db_session, monkeypatch, config):
    from backend.app.db.models.bot_center import BotCenterDecision
    from backend.app.db.models.matches import MatchOdds, MatchOddsHistory
    from backend.app.db.models.publication import PrematchEvent
    from backend.app.services import bot_center_engine, prematch_reports
    from backend.tests.unit.test_bot_center import make_league, make_match

    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW + timedelta(hours=12))
    deadline = fixture.kickoff_utc - timedelta(hours=3, minutes=30)
    first, final = NOW, deadline - timedelta(minutes=5)
    display = {}

    def fetch(_db, cutoff, *, experimental, preview_match_ids, **kwargs):
        return {match_id: {"candidate_rows": display[cutoff]} for match_id in preview_match_ids} if not experimental else {}

    def publish(price, observed):
        values = dict(match_id=fixture.id, bookmaker="Book", market="1x2", line=None, selection="home", price=price,
                      snapshot_type="pre_match", recorded_at=observed, provider_updated_at=observed, fetched_at=observed)
        history = MatchOddsHistory(**values)
        db.add(history)
        db.flush()
        db.query(MatchOdds).filter_by(match_id=fixture.id).delete()
        db.add(MatchOdds(**values, history_quote_id=history.id))
        db.flush()
        display[observed] = [candidate(history.id, price, .7, last=observed)]

    def pilot(protocol, activate):
        bot, _, ledger = bot_center_engine.create_bot(
            db, name=protocol, family="static", strategy="mixta_80_20", band="1.20-1.90",
            capital_method="fixed", capital_method_params={"stake_cents": 1000}, initial_capital_cents=30000,
            competition_scope="all", adaptive_policy={"temporal_protocol": protocol, "temporal_version": config["version"]},
            now=activate,
        )
        bot_center_engine.start_bot(db, bot.id, now=activate)
        return bot, ledger

    monkeypatch.setattr(prematch, "capture_strategy_due", fetch)
    early, early_ledger = pilot("early_12h", first - timedelta(minutes=1))
    late, _ = pilot("early_12h", first + timedelta(minutes=1))
    dynamic, dynamic_ledger = pilot("dynamic_12h_3h30", first - timedelta(minutes=1))
    publish(1.52, first)
    assert prematch.run(db, first - timedelta(microseconds=1)) == 0
    assert prematch.run(db, first) == 1
    db.flush()
    assert prematch.run(db, first) == 0
    assert bot_center_engine.capture_bot_center_due(db, now=first + timedelta(seconds=2)) == 1
    assert bot_center_engine.capture_bot_center_due(db, now=first + timedelta(seconds=3)) == 0
    publish(1.43, final)
    assert prematch.run(db, final) == 1
    db.flush()
    assert prematch.run(db, deadline + timedelta(seconds=2)) == 1
    db.flush()
    assert prematch.run(db, deadline + timedelta(seconds=3)) == 0
    assert bot_center_engine.capture_bot_center_due(db, now=deadline + timedelta(seconds=3)) == 1
    assert bot_center_engine.capture_bot_center_due(db, now=deadline + timedelta(seconds=4)) == 0

    assert db.query(PrematchEvent).count() == 3
    assert db.query(BotCenterDecision).filter_by(bot_id=late.id).count() == 0
    decisions = {row.bot_id: row for row in db.query(BotCenterDecision)}
    assert decisions[early.id].odds_price == 1.52
    assert decisions[dynamic.id].odds_price == 1.43
    assert decisions[dynamic.id].strategy_capture_match_id is None
    assert decisions[dynamic.id].prematch_version == config["version"]
    assert early_ledger.available_cents == dynamic_ledger.available_cents == 29000

    fixture.status, fixture.home_goals, fixture.away_goals = "finished", 2, 1
    db.flush()
    assert bot_center_engine.settle_bot_center_due(db, now=fixture.kickoff_utc + timedelta(hours=2)) == 2
    assert bot_center_engine.settle_bot_center_due(db, now=fixture.kickoff_utc + timedelta(hours=2)) == 0
    for protocol, price in (("early_12h", 1.52), ("dynamic_12h_3h30", 1.43), ("historical_best", 1.52)):
        report = prematch_reports.report(db, protocol, "mixta_80_20", "1.20-1.90", "all", None, None, None,
                                        None, "fijo_10", 30000, 1, 25)
        assert report["wins"] == 1
        assert report["price"] == price
        assert report["simulation"]["final_capital_cents"] == 30000 + round(1000 * (price - 1))
        assert report["theoretical"] == (protocol == "historical_best")
    monkeypatch.setattr(prematch_reports, "utcnow", lambda: fixture.kickoff_utc + timedelta(days=1))
    ranked = prematch_reports.ranking(db, "dynamic_12h_3h30", "all", None, None, None, None, 30000)
    assert ranked["mode"] == "independent"
    assert ranked["top"]
    assert all(row["evidence"]["status"] == "retrospective" for row in ranked["top"])
    with pytest.raises(ValueError, match="dos protocolos nuevos"):
        prematch_reports.ranking(db, "historical_best", "all", None, None, None, None, 30000)


def test_theoretical_bot_is_rejected(db_session, config):
    from backend.app.services.bot_center_engine import BotCenterError, create_bot

    with pytest.raises(BotCenterError, match="no ejecutable"):
        create_bot(db_session, name="theoretical", family="static", strategy="original", band="principal",
                   capital_method="fixed", capital_method_params={"stake_cents": 1000}, initial_capital_cents=30000,
                   adaptive_policy={"temporal_protocol": "historical_best", "temporal_version": config["version"]})


def test_rescheduled_window_starts_clean_and_old_epoch_is_retained(db_session, monkeypatch):
    from backend.app.db.models.publication import PrematchEvent
    from backend.tests.unit.test_bot_center import make_league, make_match

    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW + timedelta(hours=8))

    def fetch(_db, cutoff, *, experimental, preview_match_ids, **kwargs):
        return {mid: {"candidate_rows": [candidate(1 if cutoff == NOW else 2, 1.45 if cutoff == NOW else 1.40, .65)]}
                for mid in preview_match_ids} if not experimental else {}

    monkeypatch.setattr(prematch, "capture_strategy_due", fetch)
    prematch.run(db, NOW)
    db.flush()
    fixture.kickoff_utc += timedelta(hours=1)
    db.flush()
    assert prematch.run(db, NOW + timedelta(minutes=5)) == 2
    db.flush()
    assert prematch.run(db, NOW + timedelta(minutes=5)) == 0
    events = db.query(PrematchEvent).order_by(PrematchEvent.scheduled_kickoff, PrematchEvent.observed_at).all()
    assert [event.kind for event in events] == ["evaluation", "cancelled", "evaluation"]
    assert events[0].payload["states"][KEY]["best"]["price"] == 1.45
    assert events[2].payload["states"][KEY]["initial"]["price"] == 1.40


def test_today_comparison_uses_all_eight_dynamic_picks(db_session, monkeypatch, config):
    from backend.app.api.routes.prematch import summary
    from backend.app.db.models.publication import PrematchEvent
    from backend.tests.unit.test_bot_center import make_league, make_match

    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW + timedelta(hours=8))
    quote = candidate(1, 1.45, .70)
    quote["probabilities"]["mercado"] = .50
    states = prematch.evaluate([quote], {}, NOW, config)
    db.add(PrematchEvent(match_id=fixture.id, scheduled_kickoff=fixture.kickoff_utc,
                         version=config["version"], observed_at=NOW, kind="evaluation",
                         payload={"states": states}))
    db.flush()
    monkeypatch.setattr(prematch, "utcnow", lambda: NOW + timedelta(minutes=5))
    response = summary(str(fixture.id), band="1.20-1.90", compare=True, db=db)[fixture.id]
    assert response["open"] == (fixture.kickoff_utc - timedelta(hours=12)).isoformat() + "Z"
    assert set(response["strategies"]) == set(prematch.WEIGHTS)
    assert response["strategies"]["original"]["preferred"]["price"] == 1.45
    assert response["strategies"]["mercado"]["state"] == "no_selection"
