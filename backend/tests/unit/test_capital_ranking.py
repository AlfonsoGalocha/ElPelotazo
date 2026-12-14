from datetime import date, datetime, timedelta

import pytest

from backend.app.services import capital_quality as quality, capital_ranking as rank
from backend.tests.unit.test_capital_lab import capture_for, decision, make_league, make_match


def test_weights_and_missing_score_are_ranking_bounds():
    assert rank.weights_from_query(None) == (25, 20, 20, 15, 10, 5, 5)
    with pytest.raises(ValueError):
        rank.weights_from_query("25,20,20,15,10,5,-5")
    assert quality.grade(dict(zip(quality.COMPONENTS, [80, None, 50, 50, 50, None, 100])),
                         quality.DEFAULT_WEIGHTS) == {"lower": 47.5, "upper": 72.5, "coverage": 75}


def test_dates_use_madrid_day_and_rolling_exact_intervals():
    now = datetime(2026, 12, 3, 10)
    lower, upper = rank._window("date", date(2026, 3, 29), None, now)
    assert upper - lower == timedelta(hours=23)
    assert rank._window("last_7_days", None, None, now) == (now - timedelta(days=7), now)


def test_opening_carry_pending_and_period_clock(db_session):
    db = db_session
    league, season = make_league(db)
    # Madrid boundary for Dec 2 is 23:00 UTC on Dec 1.
    before = make_match(db, league, season, kickoff=datetime(2026, 12, 1, 21),
                        status="finished", home_goals=2, away_goals=0)
    carry = make_match(db, league, season, kickoff=datetime(2026, 12, 1, 22, 30),
                       status="finished", home_goals=2, away_goals=0)
    inside = make_match(db, league, season, kickoff=datetime(2026, 12, 2, 20),
                        status="finished", home_goals=2, away_goals=0)
    pending = make_match(db, league, season, kickoff=datetime(2026, 12, 2, 22, 45),
                         status="finished", home_goals=2, away_goals=0)
    for match in [before, carry, inside, pending]:
        db.add(capture_for(match, captured_at=match.kickoff_utc - timedelta(hours=1),
                           decisions={"original:principal": decision(price=1.6)}))
    db.flush()
    filters = dict(period="date", lower=date(2026, 12, 2), detail="original:principal:all:fijo_10",
                   now=datetime(2026, 12, 3, 8))
    # The first ticket settles exactly at opening; count it in-period.
    standalone = rank.ranking(db, **filters, accumulated=False)
    carryover = rank.ranking(db, **filters, accumulated=True)
    solo = standalone["rows"][0]["metrics"]
    full = carryover["rows"][0]["metrics"]
    assert solo["initial_capital_cents"] == full["initial_capital_cents"] == 30000
    assert solo["opportunities"] == full["opportunities"] == 2
    assert solo["net_profit_cents"] == 600
    assert full["net_profit_cents"] == 1800
    assert full["opening_committed_cents"] == 2000 and full["inherited_settled"] == 2
    assert solo["pending"] == full["pending"] == 1
    assert len(carryover["detail"]["tickets"]) == 4


def test_top_evaluates_full_catalog_and_excludes_retrospective_fit(db_session):
    league, season = make_league(db_session)
    kickoff = datetime(2026, 12, 1, 20)
    match = make_match(db_session, league, season, kickoff=kickoff, status="finished", home_goals=2, away_goals=0)
    db_session.add(capture_for(match, captured_at=kickoff - timedelta(hours=2),
                               decisions={"original:principal": decision(price=1.6)}))
    db_session.flush()
    args = dict(period="all", now=datetime(2026, 12, 2, 8))
    report = rank.ranking(db_session, family="kelly", **args)
    assert report["evaluated"] == len(rank.shadow.WEIGHTS) * len(rank.shadow.BANDS) * (len(rank._catalog(db_session)) + 1)
    assert report["top"] and {row["family"] for row in report["rows"]} == {"kelly"}
    assert all(not row["retrospective_fit"] for row in report["top"])
    assert report["top"][0]["confidence"]["sample"] == 1
    assert report["top"][0]["scores"]["efficiency"] is None
    assert report["top"][0]["risk"]["paths"] == rank.PATHS
    assert report["top"] == rank.ranking(db_session, **args)["top"]


def test_matched_uniform_requires_same_peak_and_liquidity():
    rows = [dict(match_id=i, market="home_win", decision_at="2026-12-01T10:00:00Z",
                 settled_at="2026-12-01T13:00:00Z", price=1.8, status=status,
                 stake_cents=stake, profit_cents=profit, inherited=False)
            for i, status, stake, profit in [(1, "won", 600, 480), (2, "lost", 400, -400)]]
    result = rank._control(rows, 1000, 1000, 5000, 0)
    assert result["volume_cents"] == result["peak_exposure_cents"] == 1000
    assert result["uniform_roi"] == -.1
    assert result["delta_roi"] == .18
    assert rank._control(rows, 1000, 999, 5000, 0) is None
    assert rank._control(rows, 1000, 1000, 1000, 250) is None


def test_frozen_optimizer_reuses_only_its_registered_universe(db_session):
    from backend.app.services import capital_lab as lab

    now = datetime(2026, 12, 3, 10)
    frozen, _ = lab.freeze_optimal_capitalization(
        db_session, strategy="original", band="principal", scope="all", market_scope="no_corners", now=now,
    )
    configs = {frozen.name: frozen}
    registered = rank._frozen_universes(db_session, configs, "all", None, "no_corners")
    assert dict(registered) == {("original", "principal"): {frozen.id}}
    assert not rank._frozen_universes(db_session, configs, "all", None, "corners_only")
    assert not rank._frozen_universes(db_session, configs, "primary", None, "no_corners")


def test_compact_ranking_matches_replay_and_applies_filters_before_pagination(db_session, monkeypatch):
    league, season = make_league(db_session)
    kickoff = datetime(2026, 12, 1, 20)
    match = make_match(db_session, league, season, kickoff=kickoff, status="finished", home_goals=2, away_goals=0)
    db_session.add(capture_for(match, captured_at=kickoff - timedelta(hours=2),
                               decisions={"original:principal": decision(price=1.6)}))
    db_session.flush()
    filters = dict(period="all", now=datetime(2026, 12, 2, 8), category="profit")
    full = rank.ranking(db_session, detail="original:principal:all:fijo_10", **filters)["rows"][0]
    def fail_if_called(*args, **kwargs):
        pytest.fail("The compact ranking must not run risk paths.")
    monkeypatch.setattr(rank, "_scenario_risk", fail_if_called)
    result = rank.ranking(db_session, compact=True, method="fijo_10", only_strategy="original",
                          only_band="principal", only_market="all", positive=True, min_settled=1, **filters)
    assert result["total"] == 1
    row = result["rows"][0]
    assert row["metrics"]["net_profit_cents"] == full["metrics"]["net_profit_cents"] == 600
    assert row["sparkline"] == [30000, 30600]
    assert row["confidence"]["sample"] == 1
