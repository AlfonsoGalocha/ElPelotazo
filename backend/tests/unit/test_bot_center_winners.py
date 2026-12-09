from datetime import datetime, timedelta

from backend.app.db.models.bot_center import BotArenaSnapshot, BotLedger, SupervisorReport
from backend.app.services import bot_center_winners as winners
from backend.app.services.bot_center_arena import refresh_arena_snapshots
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, settle_bot_center_due, start_bot
from backend.tests.unit.test_bot_center import capture_for, decision, make_league, make_match


def test_madrid_weekend_uses_dst_and_excludes_current_sunday():
    before = winners.periods(datetime(2026, 3, 29, 21, 59, 59))
    after = winners.periods(datetime(2026, 3, 29, 22))
    assert before["weekend"][1] == datetime(2026, 3, 22, 23)
    assert after["weekend"] == (datetime(2026, 3, 26, 23), datetime(2026, 3, 29, 22))
    assert after["last_week"][0] == datetime(2026, 3, 22, 23)
    assert after["week"][0] == datetime(2026, 3, 29, 22)


def test_periods_use_kickoff_and_cache_follows_new_settlements(db_session, monkeypatch):
    monkeypatch.setattr(winners, "_cached", None)
    policy = winners.coliseum.rules()
    monkeypatch.setattr(winners.coliseum, "rules", lambda: {**policy, "risk_low": .005, "risk_middle": .01, "risk_high": .02})
    db = db_session
    friday = datetime(2026, 12, 4, 10)
    sunday_kickoff = datetime(2026, 12, 6, 21)
    late_result = datetime(2026, 12, 7, 0, 30)
    monday_kickoff = datetime(2026, 12, 7, 18)
    league, season = make_league(db)

    def enroll(name, initial=30_000):
        bot, _, _ = create_bot(db, name=name, family="static", strategy="original", band="1.35-1.50",
                               capital_method="fixed", capital_method_params={"stake_cents":1000},
                               initial_capital_cents=initial, now=friday)
        start_bot(db, bot.id, now=friday)
        return bot.id

    a, b, small = enroll("A"), enroll("B"), enroll("C", 2_000)

    def capture(kickoff):
        match = make_match(db, league, season, kickoff=kickoff)
        at = kickoff-timedelta(hours=1)
        db.add(capture_for(match, captured_at=at, decisions={"original:1.35-1.50":decision(probability=.7,price=1.5)}))
        db.flush()
        capture_bot_center_due(db, now=at)
        return match

    first = capture(sunday_kickoff)
    assert winners.report(db, now=late_result-timedelta(seconds=1))["periods"]["weekend"]["winner"] is None
    first.status, first.home_goals, first.away_goals = "finished", 2, 0
    db.flush()
    settle_bot_center_due(db, now=late_result)
    evaluated = late_result + timedelta(seconds=1)
    result = winners.report(db, now=evaluated)
    weekend = result["periods"]["weekend"]
    assert weekend["bots"] == 3 and weekend["total"] == 1
    winner = weekend["winner"]
    assert {winner["id"], *(r["id"] for r in winner["equivalent_bots"])} == {a,b,small}
    assert winner["settled"] == winner["wins"] == winner["late_settlements"] == 1
    assert winner["profit_cents"] == 500 and winner["confidence"]=="provisional"
    assert winner["opening_cents"] == winner["closing_cents"]
    assert winner["pending_closing_cents"] == 1000
    assert result["periods"]["week"]["winner"] is None
    assert winners.report(db, now=evaluated+timedelta(seconds=1))["update_status"]=="cached"
    previous = winners.report(db, period="last_week", now=evaluated)["periods"]["last_week"]
    assert previous["winner"]["profit_cents"]==500
    assert len(weekend["category_leaders"]) >= 2

    second = capture(monday_kickoff)
    second.status, second.home_goals, second.away_goals = "finished", 0, 2
    db.flush()
    finish = monday_kickoff + timedelta(hours=2)
    settle_bot_center_due(db, now=finish)
    refresh_arena_snapshots(db, now=finish, bot_ids=[a,b,small])
    db.add(SupervisorReport(run_at=finish, scope=f"bot:{a}", report_type="state_classification",
                            payload={"state":"en_observacion","n":2}, created_at=finish))
    db.flush()
    updated = winners.report(db, now=finish+timedelta(seconds=1), group=False)
    week = updated["periods"]["week"]
    assert week["winner"]["profit_cents"]==-1000
    assert week["winner"]["carried_open_count"]==1
    assert week["winner"]["cash_closing_cents"]==week["winner"]["closing_cents"]
    assert any(row["tied"] for row in week["rows"])
    historical = next(row for row in updated["periods"]["historical"]["rows"] if row["id"]==a)
    arena = db.query(BotArenaSnapshot).filter_by(bot_id=a,period="cumulative").one()
    ledger = db.query(BotLedger).filter_by(bot_id=a).one()
    assert historical["profit_cents"] == arena.net_profit_cents == -500
    assert historical["roi"] == arena.roi
    assert historical["closing_cents"] == ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents
    assert historical["supervisor_state"]=="en_observacion"
    assert historical["estimated_risk"] is None


def test_correlated_trades_and_sparse_score():
    first = dict(id=1,name="A",matches=5,_operations=tuple((i,"home",10,"won",i,1.5) for i in range(5)))
    second = dict(id=2,name="B",matches=5,_operations=tuple((i,"home",20,"won",i*2,1.5) for i in range(5)))
    other = {**second,"id":3,"_operations":tuple((i,"away",20,"won",i*2,1.5) for i in range(5))}
    assert winners._similar([first,second,other]) == {1:[{"id":2,"name":"B","correlation":1.0}]}
    row = dict(matches=1,components={"growth":100})
    assert winners._score(row,winners.DEFAULT_WEIGHTS) == 50.98
