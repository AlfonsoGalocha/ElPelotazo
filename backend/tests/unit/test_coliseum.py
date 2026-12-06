from datetime import datetime, timedelta
from types import SimpleNamespace as Record

import pytest

from backend.app.api.routes import coliseum as api
from backend.app.services import coliseum as service

NOW = datetime(2026, 12, 4, 17)
POLICY = {"risk_low": .05, "risk_middle": .10, "risk_high": .20,
          "paths": 5000, "seed": 41, "ruin_badge": .05, "drawdown_badge": .30,
          "champion_ruin": .01, "champion_drawdown": .10}


def config(method="fixed", **params):
    return Record(id=1, initial_capital_cents=10000, capital_method=method,
                  capital_method_params=params or {"stake_cents": 1000}, exposure_rules=None)


def row(i, opened, closed, status="won", stake=1000, price=1.5):
    return (Record(id=i, bot_config_id=1, match_id=i, market="home_win", kickoff_utc=opened+timedelta(minutes=30),
                   decision_at=opened, stake_cents=stake, odds_price=price, probability=.8, capital_config_snapshot=None),
            Record(settled_at=closed, status=status,
                   profit_cents=round(stake*(price-1)) if status=="won" else -stake if status=="lost" else 0),
            "laliga")


def test_actual_exposure_uses_open_positions_and_realized_equity():
    rows = [row(1, NOW, NOW+timedelta(hours=2), "lost", 2000),
            row(2, NOW+timedelta(hours=1), NOW+timedelta(hours=3))]
    real = service.real_metrics(10000, rows)
    assert real["settled"] == 2 and real["observations"] == 2 and real["days"] == 1
    assert real["equity"] == 8500
    assert real["roi"] == -.5
    assert real["life"] == .85 and real["max_dd"] == .2 and real["drawdown"] == .15
    assert real["exposure_max"] == .30
    assert real["exposure_mean"] == pytest.approx((.20+.30+.125)/3)
    assert real["underwater_bets"] == 2 and real["underwater_days"] == 1
    assert real["worst_day"] == -.15


def test_fall_is_first_threshold_crossing():
    rows = [row(1, NOW, NOW+timedelta(hours=1), "lost", 6000),
            row(2, NOW+timedelta(hours=2), NOW+timedelta(hours=3), "won", 1000)]
    assert service.real_metrics(10000, rows)["fallen_at"] == "2026-12-04T18:00:00Z"


@pytest.mark.parametrize(("value","progression","name"), [
    (.049, False, "legionarios"), (.05, False,"gladiadores"), (.10,False,"campeones"),
    (.20,False,"campeones"), (.2001,False,"kamikazes"), (.01,True,"kamikazes"),
])
def test_category_boundaries(value, progression, name):
    assert service.category(value, progression, POLICY) == name


def test_bootstrap_one_jornada_preserves_actual_result_and_stress_is_separate():
    rows = [row(1, NOW, NOW+timedelta(hours=2))]
    baseline, reason = service.bootstrap(config(), rows, POLICY)
    assert reason is None
    assert baseline["expected"] == service.real_metrics(10000, rows)["equity"] == 10500
    assert baseline["growth"] == pytest.approx(.04879016)
    assert baseline == service.bootstrap(config(), rows, POLICY)[0]
    assert set(service._decode(baseline["path"])) == {10500}
    stress, _ = service.bootstrap(config(), rows, {**POLICY, "paths": 10}, stress=100)
    assert stress["expected"] == 9000
    assert rows[0][1].status == "won"


def test_replay_recalculates_percent_after_settlement_and_does_not_create_new_outcomes():
    next_day = NOW+timedelta(days=1)
    rows = [row(1,NOW,NOW+timedelta(hours=1)),
            row(2,next_day,next_day+timedelta(hours=1),"lost",1050)]
    estimate, _ = service.bootstrap(config("percent", fraction=.1), rows, POLICY)
    # Both wins, win then loss, loss then win, both losses. Only observed blocks are reused.
    assert set(service._decode(estimate["path"])) == {11025, 9450, 8100}


def test_mismatched_stakes_and_cross_day_open_positions_are_unavailable():
    rows = [row(1,NOW,NOW+timedelta(hours=1),stake=2000)]
    assert service.bootstrap(config(), rows, POLICY)[0] is None
    crossing = [row(1,NOW,NOW+timedelta(days=1,hours=2)),
                row(2,NOW+timedelta(days=1),NOW+timedelta(days=1,hours=3))]
    assert service.matchdays(crossing) is None


def candidate(i, category="gladiadores", universe="equivalent", exposure=.07, values=(10800,10900), ruin=0, size=120):
    real = service.real_metrics(10000, [])
    return {**real, "id":i, "name":str(i), "category":category,"universe":universe,"progression":False,
            "exposure_mean":exposure,"settled":size,"days":25,
            "estimate":{"expected":sum(values)/len(values),"growth":sum(values)/100000,"ratio":1,
                        "p75":max(values),"ruin":ruin,"drawdown_risk":0,"path":service._encode(values)}}


def test_paired_leader_and_champion_guard_and_seals():
    leader = candidate(1, exposure=.17, category="campeones",values=(10700,11200))
    tied = candidate(2, values=(10900,10900))
    risky = candidate(3, values=(12000,12000), ruin=.05)
    assert service.probability_above(tied, leader) == .5
    assert service.leaders([leader, tied]) == (leader,[tied])
    assert service.champion([leader,tied,risky],POLICY)[0] == tied
    assert service.champion([candidate(5,size=1)],POLICY)[1].startswith(service.NOTICE)
    assert service.badge(risky,{3},{3},POLICY) == "Riesgo de ruina"
    assert service.badge(tied,{2},{2},POLICY) == "Fiable"
    assert service.badge(tied,{2},set(),POLICY) == "En racha"


def test_api_keeps_comparisons_inside_category_except_champion():
    a, b, c = candidate(1), candidate(2), candidate(3,"campeones")
    scope = [a,b,c], [], "equivalent", POLICY, None, "2026-12-04T00:00:00Z", 0
    assert api.duel(scope,1,2)["probability"] == 0
    with pytest.raises(api.HTTPException) as exc:
        api.duel(scope,1,3)
    assert exc.value.status_code == 422
    assert api.arena(scope)["bots"] == 3
    assert api.choice(scope,"gladiadores")["count"] == 2
    assert "path" not in api.champion(scope)["bot"]["estimate"]
    assert service.probability_above(a,candidate(4,universe="other")) is None


def test_materialized_http_report_reuses_cache_and_ignores_pending(db_session, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.db.models.bot_center import BotLedger
    from backend.app.services import bot_center_engine
    from backend.tests.unit.test_bot_center import capture_for, decision, make_league, make_match, make_static_bot

    db = db_session
    league, season = make_league(db)
    fixture = make_match(db, league, season, kickoff=NOW+timedelta(hours=1))
    pending = make_match(db, league, season, kickoff=NOW+timedelta(days=2))
    db.add(capture_for(fixture,captured_at=NOW,decisions={"original:1.35-1.50":decision(price=1.45)}))
    db.add(capture_for(pending,captured_at=NOW,decisions={"original:1.35-1.50":decision(price=1.45)}))
    first, _, _ = make_static_bot(db,league.code,stake_cents=1000)
    second, _, _ = make_static_bot(db,league.code,stake_cents=1000)
    db.flush()
    assert bot_center_engine.capture_bot_center_due(db,now=NOW) == 4
    fixture.status,fixture.home_goals,fixture.away_goals = "finished",2,0
    db.flush()
    assert bot_center_engine.settle_bot_center_due(db,now=NOW+timedelta(hours=3)) == 2

    monkeypatch.setattr(service,"now_utc",lambda: NOW+timedelta(days=1))
    assert service.refresh(db) == 1
    db.flush()
    assert service.refresh(db) == 0
    assert all(ledger.committed_cents == 1000 for ledger in db.query(BotLedger))

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    with TestClient(app) as client:
        base="/bot-center/coliseum"
        query="?strategy=original&band=1.35-1.50"
        arena=client.get(base+query)
        assert arena.status_code == 200 and arena.json()["settled"] == 1
        assert arena.json()["observations"] == 1 and arena.json()["bots"] == 2
        details=client.get(f"{base}/bots/{first.id}")
        assert details.status_code == 200 and details.json()["estimate"]["expected"] == 30450
        assert details.json()["warning"] == service.NOTICE
        duel=client.get(base+"/duel"+query+f"&a={first.id}&b={second.id}")
        assert duel.status_code == 200 and duel.json()["probability"] == 0
        assert "path" not in duel.json()["a"]["estimate"]
