from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import BotArenaSnapshot, SupervisorReport
from backend.app.main import app
from backend.app.services.bot_center_arena import CUMULATIVE_PERIOD_START, refresh_arena_snapshots
from backend.app.services.bot_center_engine import capture_bot_center_due, settle_bot_center_due
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match, make_static_bot


def test_bot_directory_filters_globally_and_clamps_pages(db_session):
    db = db_session
    for i, strategy in enumerate(("original", "mixta_80_20", "corregida")):
        make_static_bot(db, "laliga", strategy=strategy, initial_capital_cents=30_000 + i * 1000)
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        first = client.get("/bot-center/bots?page_size=1&sort_by=capital&order=desc").json()
        assert first["total"] == 3 and first["page"] == 1
        assert first["rows"][0]["config"]["strategy"] == "corregida"
        search = client.get("/bot-center/bots?q=mixta&page=42&capital_family=fixed").json()
        assert search["total"] == 1 and search["page"] == 1
        assert search["rows"][0]["config"]["strategy"] == "mixta_80_20"
        assert client.get("/bot-center/bots?q=%25").json()["total"] == 0
    finally:
        app.dependency_overrides.pop(get_db)


def test_elite_orders_all_matches_and_selects_latest_report(db_session):
    db = db_session
    for i, score in enumerate((5, 9, 7)):
        bot, _, _ = make_static_bot(db, "laliga")
        db.add(SupervisorReport(scope=f"bot:{bot.id}", report_type="state_classification",
            run_at=NOW+timedelta(days=i), created_at=NOW, payload={"state":"elite","z_full":score,"n":500}))
        db.add(SupervisorReport(scope=f"bot:{bot.id}", report_type="state_classification",
            run_at=NOW-timedelta(days=1), created_at=NOW, payload={"state":"experimental","n":10}))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        first = client.get("/bot-center/elite?page_size=1").json()
        second = client.get("/bot-center/elite?page=2&page_size=1").json()
        assert first["total"] == 3 and first["rows"][0]["z_full"] == 9
        assert second["rows"][0]["z_full"] == 7
    finally:
        app.dependency_overrides.pop(get_db)


def test_detail_and_comparator_use_real_settlements(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW+timedelta(hours=2))
    match_b = make_match(db, league, season, kickoff=NOW+timedelta(hours=3))
    for fixture in (match, match_b):
        db.add(capture_for(fixture, captured_at=NOW-timedelta(minutes=1),
                           decisions={"original:1.35-1.50":decision(price=1.5)}))
    db.flush()
    bots = [make_static_bot(db, league.code, stake_cents=1000)[0] for _ in range(2)]
    capture_bot_center_due(db, now=NOW)
    match.status, match.home_goals, match.away_goals = "finished", 3, 0
    db.flush()
    settle_bot_center_due(db,now=NOW+timedelta(hours=4))
    refresh_arena_snapshots(db,now=NOW+timedelta(hours=4))
    db.flush()
    assert db.query(BotArenaSnapshot).filter_by(period_start=CUMULATIVE_PERIOD_START).count() == 2

    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        bot_id = bots[0].id
        detail = client.get(f"/bot-center/bots/{bot_id}/analysis")
        assert detail.status_code == 200
        stats = detail.json()["details"]
        assert stats["wins"] == 1 and stats["pending"] == 1 and stats["peak_exposure"] == 2000
        assert stats["curve"][-1]["equity"] == 30500
        assert client.get(f"/bot-center/bots/{bot_id}/decisions?result=pending").json()["total"] == 1
        comparison = client.get("/bot-center/arena/compare?bot_ids="+",".join(str(b.id) for b in bots))
        assert comparison.status_code == 200
        assert comparison.json()["matched"] and len(comparison.json()["rows"]) == 2
        assert client.get("/bot-center/arena/compare?bot_ids=1,1").status_code == 422
    finally:
        app.dependency_overrides.pop(get_db)
