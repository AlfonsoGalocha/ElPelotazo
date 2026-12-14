from datetime import date, datetime, timedelta

from backend.app.db.models.bot_center import BotArenaSnapshot, BotCenterDecision, BotLedger, SupervisorReport
from backend.app.services import bot_center_winners as winners
from backend.app.services.bot_center_arena import refresh_arena_snapshots
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, settle_bot_center_due, start_bot
from backend.tests.unit.test_bot_center import capture_for, decision, make_league, make_match


def test_madrid_football_cycle_crosses_dst_month_and_midnight():
    before = winners.periods(datetime(2026, 3, 30, 21, 59, 59))
    after = winners.periods(datetime(2026, 3, 30, 22))
    assert before["weekend"] == after["weekend"]
    assert after["weekend"] == (datetime(2026, 3, 26, 23), datetime(2026, 3, 30, 22))
    assert before["week"] == (datetime(2026, 3, 29, 22), datetime(2026, 4, 5, 22))
    assert after["week"] == before["week"]
    assert after["last_week"] == (datetime(2026, 3, 22, 23), datetime(2026, 3, 29, 22))
    requested = winners.periods(datetime(2026, 12, 9, 10))
    assert requested["weekend"] == (datetime(2026, 12, 3, 23), datetime(2026, 12, 7, 23))
    assert requested["week"] == (datetime(2026, 12, 6, 23), datetime(2026, 12, 13, 23))
    chosen = winners.periods(datetime(2026, 12, 9, 10), week_start=date(2026, 11, 30),
                             weekend_start=date(2026, 11, 27))
    assert chosen["week"] == requested["last_week"]
    assert chosen["weekend"] == (datetime(2026, 11, 26, 23), datetime(2026, 11, 30, 23))
    weekend = (datetime(2026, 12, 10, 23), datetime(2026, 12, 14, 23))
    for day in (11, 12, 13, 14, 15, 17):
        assert winners.periods(datetime(2026, 12, day, 10))["weekend"] == weekend
    assert winners.periods(datetime(2026, 12, 18, 10))["weekend"][0] == datetime(2026, 12, 17, 23)



def test_periods_use_kickoff_and_cache_follows_new_settlements(db_session, monkeypatch):
    monkeypatch.setattr(winners, "_cached", None)
    policy = winners.coliseum.rules()
    monkeypatch.setattr(winners.coliseum, "rules", lambda: {**policy, "risk_low": .005, "risk_middle": .01, "risk_high": .02})
    db = db_session
    friday = datetime(2026, 12, 4, 10)
    sunday_kickoff = datetime(2026, 12, 6, 21)
    late_result = datetime(2026, 12, 8, 0, 30)
    tuesday_kickoff = datetime(2026, 12, 8, 18)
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
    assert winners.report(db, min_settlements=1, now=late_result-timedelta(seconds=1))["periods"]["weekend"]["winner"] is None
    first.status, first.home_goals, first.away_goals = "finished", 2, 0
    db.flush()
    settle_bot_center_due(db, now=late_result)
    evaluated = late_result + timedelta(seconds=1)
    result = winners.report(db, min_settlements=1, now=evaluated)
    weekend = result["periods"]["weekend"]
    assert weekend["bots"] == 3 and weekend["total"] == 1
    winner = weekend["winner"]
    assert {winner["id"], *(r["id"] for r in winner["equivalent_bots"])} == {a,b,small}
    assert winner["settled"] == winner["wins"] == winner["late_settlements"] == 1
    assert winner["profit_cents"] == 500 and winner["confidence"]=="provisional"
    assert winner["opening_cents"] == winner["closing_cents"]
    assert winner["pending_closing_cents"] == 1000
    assert result["periods"]["week"]["winner"] is None
    assert result["periods"]["week"]["in_progress"]
    assert winners.report(db, min_settlements=1, now=evaluated+timedelta(seconds=1))["update_status"]=="cached"
    selected = winners.report(db, min_settlements=1, now=evaluated, week_start=date(2026, 11, 30))
    assert selected["periods"]["week"]["winner"]["profit_cents"] == 500
    assert not selected["periods"]["week"]["in_progress"]
    assert selected["calendar"]["week"][1]["start"] == "2026-11-30"
    assert winner["late_profit_cents"]==500 and winner["reconciliation_cents"]==0
    previous = winners.report(db, min_settlements=1, period="last_week", now=evaluated)["periods"]["last_week"]
    assert previous["winner"]["profit_cents"]==500
    assert len(weekend["category_leaders"]) >= 2

    second = capture(tuesday_kickoff)
    second.status, second.home_goals, second.away_goals = "finished", 0, 2
    db.flush()
    finish = tuesday_kickoff + timedelta(hours=2)
    settle_bot_center_due(db, now=finish)
    refresh_arena_snapshots(db, now=finish, bot_ids=[a,b,small])
    db.add(SupervisorReport(run_at=finish, scope=f"bot:{a}", report_type="state_classification",
                            payload={"state":"en_observacion","n":2}, created_at=finish))
    db.flush()
    updated = winners.report(db, min_settlements=1, now=finish+timedelta(seconds=1), group=False)
    next_cycle = winners.report(db, min_settlements=1, now=datetime(2026, 12, 15, 0, 1), group=False)
    assert next_cycle["periods"]["week"]["winner"] is None
    week = next_cycle["periods"]["weekend"]
    assert week["winner"] is None
    week = updated["periods"]["week"]
    assert week["winner"]["profit_cents"]==-1000
    assert week["winner"]["carried_open_count"]==1
    assert week["winner"]["carry_profit_cents"]==500
    assert week["winner"]["book_profit_cents"]==-500 and week["winner"]["reconciliation_cents"]==0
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

    monkeypatch.setattr(winners, "_cached_without_corners", None)
    for operation in db.query(BotCenterDecision).filter_by(match_id=first.id, decision="selected"):
        operation.market = "corners_over_8_5"
    db.flush()
    filtered = winners.report(db, min_settlements=1, no_corners=True, now=finish+timedelta(seconds=1))
    assert filtered["periods"]["weekend"]["winner"] is None
    rest = filtered["periods"]["historical"]["winner"]
    assert rest["settled"] == 1 and rest["profit_cents"] == -1000
    assert rest["no_corners"] and rest["estimated_risk"] is None

    gated = winners.report(db, now=finish+timedelta(seconds=1))
    for period in gated["periods"].values():
        assert period["winner"] is None and period["rows"]==[]
        assert period["eligible"]==0 and period["insufficient"]==3
    assert {row["valid_settlements"] for row in gated["periods"]["historical"]["insufficient_rows"]}=={2}


def test_correlated_trades_and_sparse_score():
    first = dict(id=1,name="A",matches=5,_operations=tuple((i,"home",10,"won",i,1.5) for i in range(5)))
    second = dict(id=2,name="B",matches=5,_operations=tuple((i,"home",20,"won",i*2,1.5) for i in range(5)))
    other = {**second,"id":3,"_operations":tuple((i,"away",20,"won",i*2,1.5) for i in range(5))}
    assert winners._similar([first,second,other]) == {1:[{"id":2,"name":"B","correlation":1.0}]}
    row = dict(matches=1,opening_cents=30000,volume_cents=1000,profit_cents=500,components={"growth":100})
    assert winners._score(row,winners.DEFAULT_WEIGHTS) == 50.98


def test_risk_cannot_add_points_to_flat_low_stakes():
    row = dict(matches=100,opening_cents=30_000,volume_cents=5,profit_cents=1,
               components=dict(profit=50,growth=50,efficiency=80,protection=100,robustness=50,consistency=80))
    low, detail = winners.score_breakdown(row,winners.DEFAULT_WEIGHTS)
    assert low == 50 and detail["protection"] == 0
    productive = {**row,"profit_cents":4000,"volume_cents":30_000,
                  "components":{**row["components"],"profit":75,"growth":75,"protection":90}}
    assert winners._score(productive,winners.DEFAULT_WEIGHTS)>low
    extreme = {**productive,"components":{**productive["components"],"protection":0}}
    assert winners._score(extreme,winners.DEFAULT_WEIGHTS)<winners._score(productive,winners.DEFAULT_WEIGHTS)


def test_replay_needs_frozen_references_and_verified_settlement():
    from types import SimpleNamespace
    from backend.app.services import bot_center_winners_replay as replay

    now = datetime(2026,12,9,10)
    r = dict(match_id=1,capture="2026-12-01T10:00:00Z",kickoff="2026-12-01T19:00:00Z")
    p = dict(prediction_id=1,quote_id=1,prediction_at=r["capture"],recorded_at=r["capture"],fetched_at=r["capture"],
             market="home_win",outcome="won")
    assert replay.admissible(r,p,now)
    assert not replay.admissible(r,{**p,"recorded_at":r["kickoff"]},now)
    assert not replay.admissible(r,{**p,"quote_id":None},now)
    inputs = SimpleNamespace(db=None,settlement_evidence=lambda ids:{})
    eligible,clock,n = replay.verified_clock(inputs,[(r,p)],now)
    assert n==0 and clock[1]>now and eligible[0][1]["outcome"]=="pending"
    inputs.settlement_evidence=lambda ids:{(1,"home_win",True):datetime(2026,12,1,21)}
    _,clock,n = replay.verified_clock(inputs,[(r,p)],now)
    assert n==1 and clock[1]==datetime(2026,12,1,21)


def test_minimum_filters_before_scoring_and_is_independent_per_period(monkeypatch):
    now = datetime(2026, 12, 9, 10)

    def sample(identifier, count):
        return dict(id=identifier, name=f"Bot {identifier}", strategy="original", risk_category="legionarios",
                    valid_settlements=count, settled=count, early_week_settled=0, _early_week_matches=set())

    rows = {
        "weekend": [sample(1,9),sample(2,10)],
        "week": [sample(1,3),sample(2,10)],
        "historical": [sample(1,25),sample(2,10)],
    }
    monkeypatch.setattr(winners, "_snapshot", lambda *args,**kwargs: ((now,winners.periods(now),rows,None),False))
    batches = []

    def score(eligible, *args, **kwargs):
        batches.append([r["id"] for r in eligible])
        return [dict(row, score=75, _early_week_matches=None) for row in eligible]

    monkeypatch.setattr(winners, "_ranking", score)
    result = winners.report(None, now=now)["periods"]
    assert batches==[[2],[2],[2],[2],[1,2],[1,2]]
    assert result["week"]["winner"]["id"]==2
    assert result["week"]["insufficient_rows"][0]["valid_settlements"]==3
    assert result["historical"]["eligible"]==2
    assert winners.report(None, now=now, min_settlements=11)["periods"]["week"]["winner"] is None
