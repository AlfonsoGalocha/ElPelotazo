from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from backend.app.db.models.core import Competition, Season, Team
from backend.app.db.models.matches import Match, MatchOdds, MatchOddsHistory
from backend.app.db.models.modeling import ModelVersion, Prediction, PredictionSnapshot
from backend.app.db.models.publication import StrategyCapture
from backend.app.models.calibration.coherent import RESULT, corrected_forecasts, fit_temperature
from backend.app.prediction.opportunities import quote_age
from backend.app.services.strategy_shadow import (
    WEIGHTS, _consensus_filtered, capture_strategy_due, choose, in_band, independent_reference, strategy_report,
)


@pytest.mark.parametrize(("price", "expected"), [
    (1.29, False), (1.30, True), (1.50, True), (1.70, True), (1.71, False),
])
def test_130_to_170_band_includes_both_limits(price, expected):
    assert in_band(price, "1.30-1.70") is expected


def test_coherent_calibration_with_legacy_fallback():
    distribution = dict(zip(RESULT, (1., 0., 0.)))
    distribution.update(double_chance_1x=.9, double_chance_x2=.1, double_chance_12=.9,
                        over_2_5=.6, under_2_5=.4, btts=.7,
                        corners_over_9_5=.6, corners_under_9_5=.4)
    legacy = dict(zip(RESULT, (1., .3, .2)))
    legacy.update(over_2_5=.7, under_2_5=.6, btts=1., corners_over_9_5=.55, corners_under_9_5=.8)
    corrected = corrected_forecasts(distribution, legacy)
    p = {name: pair[0] for name, pair in corrected.items()}
    assert all(0 < probability < 1 for probability in p.values())
    assert sum(p[m] for m in RESULT) == pytest.approx(1)
    assert corrected["double_chance_1x"][1] == "original_derived_1x2"
    assert p["double_chance_1x"] == pytest.approx(p["home_win"] + p["draw"])
    assert p["double_chance_x2"] == pytest.approx(p["draw"] + p["away_win"])
    assert p["double_chance_12"] == pytest.approx(p["home_win"] + p["away_win"])
    assert p["over_2_5"] + p["under_2_5"] == pytest.approx(1)
    assert p["corners_over_9_5"] + p["corners_under_9_5"] == pytest.approx(1)
    assert corrected["btts"] == (.7, "original_fallback")


def test_temperature_requires_temporal_evidence():
    dates = np.arange(120)
    top = dates % 3
    labels = (top + (dates % 4 == 0)) % 3
    p = np.full((len(dates), 3), .01)
    p[dates, top] = .98
    assert fit_temperature(p[:10], labels[:10], dates[:10])[0] is None
    t, report = fit_temperature(p[::-1], labels[::-1], dates[::-1])
    assert t > 1 and report["reason"] == "accepted"
    assert report["validation_start"] == "84"
    rng = np.random.default_rng(42)
    flat = np.full((120, 3), 1/3)
    assert fit_temperature(flat, rng.integers(0, 3, 120), dates)[0] is None


def test_independent_reference_requires_two_complete_contemporaneous_houses():
    now = datetime(2026, 11, 23, 18)
    offer = SimpleNamespace(bookmaker="offer", provider_updated_at=now)
    rows = [SimpleNamespace(bookmaker=house, market="match_result", line=None, selection=side,
                            price=price, history_quote_id=i, provider_updated_at=now)
            for i, (house, side, price) in enumerate(
                (h,s,p) for h in ("offer", "other1", "other2") for s,p in (("home",2),("draw",3),("away",4)))]
    lookup = {"home_win": ("match_result", None, "home")}
    ref = independent_reference(rows, "home_win", lookup, offer)
    assert ref["houses"] == 2 and ref["quote_ids"] == list(range(3, 9))
    assert ref["probability"] == pytest.approx(.5 / (.5 + 1/3 + .25))
    assert independent_reference(rows[:-1], "home_win", lookup, offer) is None
    assert quote_age(SimpleNamespace(bookmaker="", archived_quote=rows[0]), now) is None


def _quote(bookmaker, price, *, market="match_result", line=None, selection="home"):
    return SimpleNamespace(bookmaker=bookmaker, market=market, line=line, selection=selection, price=price)


def test_consensus_filtered_drops_an_isolated_outlier_quote():
    """Pedido real del usuario (Galatasaray, 2026-12-04): Pinnacle seguia
    en 1.47 cuando casi todo el mercado ya estaba en 1.37/1.40 -- esa
    cuota aislada ya no debe quedar como candidata aunque tenga el precio
    mas alto, porque ninguna otra casa la respalda."""
    quotes = [_quote("Pinnacle", 1.47), _quote("BookB", 1.40), _quote("BookC", 1.37)]
    kept = {q.bookmaker for q in _consensus_filtered(quotes)}
    assert kept == {"BookB", "BookC"}


def test_consensus_filtered_keeps_normal_market_spread_between_agreeing_houses():
    quotes = [_quote("Pinnacle", 1.47), _quote("BookB", 1.44)]
    assert {q.bookmaker for q in _consensus_filtered(quotes)} == {"Pinnacle", "BookB"}


def test_consensus_filtered_never_blocks_a_market_with_structurally_a_single_house():
    """Decision explicita del usuario: `home_team_total_goals` siempre
    llega con una unica casa en los datos reales -- exigir consenso ahi
    dejaria ese mercado sin selecciones para siempre, asi que una cuota
    sin nada con que compararla pasa igual que antes."""
    quotes = [_quote("William Hill", 1.9, market="home_team_total_goals", line=1.5, selection="over")]
    assert _consensus_filtered(quotes) == quotes


def test_consensus_filtered_drops_all_when_three_houses_disagree_in_pairs():
    quotes = [_quote("A", 1.30), _quote("B", 1.50), _quote("C", 1.70)]
    assert _consensus_filtered(quotes) == []


def test_chooses_one_with_positive_ev_and_fixed_band():
    base = {"probabilities": {"original": .72}, "scores": {"original": .6}, "price": 1.5, "quote_id": 1}
    better = {**base, "scores": {"original": .7}, "quote_id": 2}
    negative = {**better, "price": 1.36, "scores": {"original": .9}}
    assert choose([base, better, negative], "original", "principal", .65)["quote_id"] == 2
    assert choose([negative], "original", "principal", .65) is None
    assert choose([base], "original", "1.20-1.34", .65) is None


@pytest.mark.parametrize("competition", ["laliga", "champions_league"])
def test_capture_and_settle_without_rewriting_snapshot(db_session, monkeypatch, competition):
    db = db_session
    now = datetime(2026, 11, 23, 18)
    league = Competition(code=competition, name=competition, country="Spain")
    home, away = Team(canonical_name="Home"), Team(canonical_name="Away")
    db.add_all([league, home, away])
    db.flush()
    season = Season(competition_id=league.id, label="2026/27")
    version = ModelVersion(name="legacy", version="x", market_family="goals", features=[],
                           hyperparameters={}, metrics={}, dataset_version="test",
                           training_end=now.date()+timedelta(days=1), created_at=now-timedelta(days=1))
    db.add_all([season, version])
    db.flush()
    match = Match(provider="test", provider_id="test", competition_id=league.id, season_id=season.id,
                  kickoff_utc=now+timedelta(minutes=30), home_team_id=home.id, away_team_id=away.id,
                  matchday=13, status="scheduled")
    db.add(match)
    db.flush()
    for market, probability, side in zip(RESULT, (.80,.13,.07), ("home", "draw", "away")):
        db.add(Prediction(match_id=match.id, market=market, selection=side,
                          model_version_id=version.id, created_at=now-timedelta(minutes=1),
                          model_probability=probability, calibrated_probability=.91,
                          fair_odds=1/probability, confidence=.8, data_quality=.8, explanation={}, features_used={}))
    db.add(Prediction(match_id=match.id, market="home_win", selection="home",
                      model_version_id=version.id, created_at=now+timedelta(minutes=2),
                      model_probability=.99, fair_odds=1.01, confidence=.8, data_quality=.8,
                      explanation={}, features_used={}))
    for house in ("Offer", "Other 1", "Other 2"):
        for side, price in (("home",1.5),("draw",4),("away",8)):
            data = dict(match_id=match.id, bookmaker=house, market="match_result", selection=side,
                        # Price unchanged for 8 h but downloaded 4 min ago: current under the confirmation rule.
                        price=price, snapshot_type="pre_match", provider_updated_at=now-timedelta(hours=8),
                        fetched_at=now-timedelta(minutes=4), recorded_at=now-timedelta(minutes=3))
            archived = MatchOddsHistory(**data)
            db.add(archived)
            db.flush()
            db.add(MatchOdds(**data, history_quote_id=archived.id))
    db.flush()
    from backend.app.services.promotion_service import evaluate_and_promote

    assert evaluate_and_promote(db, league.code, version)["reason"] == "uncertified_training_cutoff"
    if competition == "champions_league":
        from backend.app.services import prediction_service

        db.query(Prediction).filter(Prediction.match_id == match.id).delete()
        rows = [SimpleNamespace(
            match_id=match.id, market=market, model_probability=p, calibrated_probability=p,
            data_quality=.8, confidence=.8, uncertainty_low=.6, uncertainty_high=.9, calibration_source="joint_temperature",
        ) for market, p in zip(RESULT, (.80, .13, .07))]
        monkeypatch.setattr(prediction_service, "score_champions_candidate", lambda *_: (version, rows, {}))
    assert capture_strategy_due(db, now) == 1
    capture = db.get(StrategyCapture, match.id)
    data = capture.payload
    assert data["version"] == "shadow-v2-2"
    assert data["decisions"]["original:principal"]["probability"] == pytest.approx(.8)
    corrected = data["decisions"]["corregida:principal"]
    if competition == "champions_league":
        assert corrected["prediction_source"] == "champions_candidate"
        assert corrected["prediction_id"] is None
        assert corrected["corrected_source"] == "joint_temperature"
        assert db.query(Prediction).filter_by(match_id=match.id).count() == 0
    else:
        assert corrected["corrected_source"] == "original_simplex_fallback"
    assert capture_strategy_due(db, now+timedelta(minutes=5)) == 0
    assert strategy_report(db)["strategies"]["original"]["settled"] == 0
    assert strategy_report(db, cohort="baseline")["fixtures"] == 1
    assert strategy_report(db, cohort="prospective")["fixtures"] == 0
    from backend.app.services import strategy_shadow

    with monkeypatch.context() as boundary:
        boundary.setattr(strategy_shadow, "PROSPECTIVE_CUTOFF", now)
        assert strategy_report(db, cohort="baseline")["fixtures"] == 0
        assert strategy_report(db, cohort="prospective")["fixtures"] == 1
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    report = strategy_report(db)
    assert report["mode"] == "prospective_shadow"
    assert report["strategies"]["original"]["profit_cents"] == 500
    assert report["strategies"]["original"]["roi"] == .5
    assert report["strategies"]["mercado"]["common_quality"]["n"] == 1
    assert report["history"][0]["decisions"]["original"]["outcome"] == "won"
    assert db.get(StrategyCapture, match.id).payload == data


def test_delayed_preview_recovers_replaced_forecast_and_quote(db_session):
    db = db_session
    cutoff = datetime(2026, 12, 13, 10, 45)
    refreshed = cutoff + timedelta(seconds=17)
    league = Competition(code="laliga", name="La Liga", country="Spain")
    home, away = Team(canonical_name="Home"), Team(canonical_name="Away")
    db.add_all([league, home, away])
    db.flush()
    season = Season(competition_id=league.id, label="2026/27")
    version = ModelVersion(name="legacy", version="x", market_family="goals", features=[],
                           hyperparameters={}, metrics={}, dataset_version="test",
                           created_at=cutoff-timedelta(days=1))
    db.add_all([season, version])
    db.flush()
    match = Match(provider="test", provider_id="test", competition_id=league.id, season_id=season.id,
                  kickoff_utc=cutoff+timedelta(hours=5), home_team_id=home.id, away_team_id=away.id,
                  status="scheduled")
    db.add(match)
    db.flush()
    forecast = dict(match_id=match.id, market="over_2_5", selection="over", line=2.5,
                    model_version_id=version.id, fair_odds=1.25, confidence=.8, data_quality=.8,
                    explanation={}, features_used={})
    db.add(PredictionSnapshot(**forecast, original_prediction_id=42, model_probability=.8,
                              created_at=cutoff-timedelta(hours=1), archived_at=refreshed))
    db.add(Prediction(**forecast, model_probability=.9, created_at=refreshed))
    quote = dict(match_id=match.id, bookmaker="Bet365", market="over_under_goals", selection="over",
                 line=2.5, snapshot_type="pre_match")
    old = cutoff - timedelta(minutes=10)
    db.add(MatchOddsHistory(**quote, price=1.48, provider_updated_at=old, fetched_at=old, recorded_at=old))
    new = MatchOddsHistory(**quote, price=1.55, provider_updated_at=refreshed, fetched_at=refreshed,
                           recorded_at=refreshed)
    db.add(new)
    db.flush()
    db.add(MatchOdds(**quote, price=new.price, provider_updated_at=refreshed, fetched_at=refreshed,
                     recorded_at=refreshed, history_quote_id=new.id))
    db.flush()

    options = dict(preview_match_ids=[match.id], preview_candidates=True)
    assert capture_strategy_due(db, cutoff, **options)[match.id]["candidate_rows"] == []
    rows = capture_strategy_due(db, cutoff, restore_at_cutoff=True, **options)[match.id]["candidate_rows"]
    assert len(rows) == 1
    assert (rows[0]["market"], rows[0]["price"], rows[0]["prediction_id"]) == ("over_2_5", 1.48, 42)
    assert rows[0]["probabilities"]["original"] == pytest.approx(.8)


def test_missed_capture_labels_only_what_the_scan_proves():
    from backend.app.services.strategy_operations import FIRST_SHADOW_DEPLOYMENT, missed_reason

    assert missed_reason(FIRST_SHADOW_DEPLOYMENT-timedelta(hours=1), ()) == "before_deployment"
    kickoff = FIRST_SHADOW_DEPLOYMENT+timedelta(days=1)
    assert missed_reason(kickoff, ()) == "no_recorded_scan"
    assert missed_reason(kickoff, [SimpleNamespace(ok=False)]) == "scan_failed"
    assert missed_reason(kickoff, [SimpleNamespace(ok=True)]) == "unknown"


def test_retries_missing_inputs_until_final_part_of_window(db_session):
    now = datetime(2026, 11, 23, 18)
    league = Competition(code="laliga", name="La Liga", country="Spain")
    home, away = Team(canonical_name="Home"), Team(canonical_name="Away")
    db_session.add_all([league, home, away])
    db_session.flush()
    season = Season(competition_id=league.id, label="2026/27")
    db_session.add(season)
    db_session.flush()
    match = Match(provider="test", provider_id="test-no-data", competition_id=league.id, season_id=season.id,
                  kickoff_utc=now+timedelta(minutes=30), home_team_id=home.id, away_team_id=away.id,
                  matchday=13, status="scheduled")
    db_session.add(match)
    db_session.flush()
    assert capture_strategy_due(db_session, now) == 0
    assert capture_strategy_due(db_session, now+timedelta(minutes=20)) == 1
    capture = db_session.get(StrategyCapture, match.id)
    assert capture.payload["reason"] == "no_prediction"
    assert len(capture.payload["decisions"]) == 56
    assert all(value is None for value in capture.payload["decisions"].values())
    assert capture_strategy_due(db_session, now+timedelta(minutes=31)) == 0


@pytest.mark.parametrize("experimental,code", [(False, "laliga"), (True, "primeira_liga")])
@pytest.mark.parametrize("lead_minutes", [300, 15])
def test_fixed_bots_freeze_within_window_with_independent_stakes(db_session, experimental, code, lead_minutes):
    from backend.app.db.models.publication import FixedStrategyCapture

    db = db_session
    now = datetime(2026, 12, 2, 18)
    league = Competition(code=code, name="LaLiga", country="Spain")
    home, away = Team(canonical_name="Home Early"), Team(canonical_name="Away Early")
    db.add_all([league, home, away])
    db.flush()
    season = Season(competition_id=league.id, label="2026/27")
    version = ModelVersion(name="test", version="early", market_family="goals", features=[],
                           hyperparameters={}, metrics={}, dataset_version="test",
                           training_end=now.date()-timedelta(days=1), created_at=now-timedelta(hours=1))
    db.add_all([season, version])
    db.flush()
    fixture = Match(provider="test", provider_id="fixed-bots-early", competition_id=league.id,
                    season_id=season.id, kickoff_utc=now+timedelta(minutes=lead_minutes), home_team_id=home.id,
                    away_team_id=away.id, status="scheduled")
    db.add(fixture)
    db.flush()
    db.add(Prediction(match_id=fixture.id, market="home_win", selection="home", model_version_id=version.id,
                      created_at=now-timedelta(minutes=1), model_probability=.80, calibrated_probability=.70,
                      fair_odds=1.25, confidence=.8, data_quality=.8, explanation={}, features_used={}))
    quote = dict(match_id=fixture.id, bookmaker="Offer", market="match_result", selection="home", price=1.45,
                 snapshot_type="pre_match", provider_updated_at=now-timedelta(minutes=5),
                 fetched_at=now-timedelta(minutes=3), recorded_at=now-timedelta(minutes=2))
    archived = MatchOddsHistory(**quote)
    db.add(archived)
    db.flush()
    db.add(MatchOdds(**quote, history_quote_id=archived.id))
    db.flush()

    assert capture_strategy_due(db, fixture.kickoff_utc-timedelta(hours=5, minutes=1), experimental=experimental, fixed_bots=True) == 0
    assert capture_strategy_due(db, fixture.kickoff_utc-timedelta(minutes=14), experimental=experimental, fixed_bots=True) == 0
    assert capture_strategy_due(db, now, experimental=experimental, fixed_bots=True) == 1
    assert capture_strategy_due(db, now+timedelta(minutes=5), experimental=experimental, fixed_bots=True) == 0
    cut = db.get(FixedStrategyCapture, fixture.id)
    assert fixture.kickoff_utc-cut.captured_at == timedelta(minutes=lead_minutes)
    assert db.get(StrategyCapture, fixture.id) is None
    assert set(cut.payload["decisions"]) == {"original:1.35-1.50", "corregida:1.35-1.50"}
    assert capture_strategy_due(db, now+timedelta(minutes=12), experimental=experimental) == 1
    fixture.status, fixture.home_goals, fixture.away_goals = "finished", 1, 0
    db.flush()
    report = strategy_report(db, "1.35-1.50", scope="all", fixed_bots=True)
    assert report["stake_cents"] == 10000
    assert report["strategies"]["original"]["profit_cents"] == 4500
    assert report["strategies"]["corregida"]["profit_cents"] == 4500
    assert strategy_report(db, scope="all")["strategies"]["original"]["profit_cents"] == 450
    historical = strategy_report(db, "1.35-1.50", stake_cents=10000, scope="all")
    assert historical["strategies"]["original"]["curve"][-1]["profit_cents"] == 4500
    assert strategy_report(db)["stake_cents"] == 1000


def test_period_uses_each_leagues_active_season_and_latest_closed_round(db_session):
    from backend.app.services.strategy_shadow import _strategy_period_filter

    db = db_session
    home, away = Team(canonical_name="Period Home"), Team(canonical_name="Period Away")
    db.add_all([home, away])
    db.flush()
    fixtures = {}
    for code, labels in (("scope_period_split", ("2024/25", "2025/26")),
                         ("scope_period_annual", ("2024", "2025"))):
        league = Competition(code=code, name=code, country="Test")
        db.add(league)
        db.flush()
        older, active = (Season(competition_id=league.id, label=label) for label in labels)
        db.add_all([older, active])
        db.flush()
        for key, season, round_number, kickoff, status in (
            ("older", older, 30, datetime(2024, 12, 1), "finished"),
            ("previous", active, 4, datetime(2025, 9, 1), "finished"),
            ("latest", active, 5, datetime(2025, 9, 7), "finished"),
            ("partial", active, 6, datetime(2025, 9, 8), "finished"),
            ("remaining", active, 6, datetime(2025, 9, 9), "scheduled"),
        ):
            fixture = Match(provider="test", provider_id=f"{code}:{key}", competition_id=league.id,
                            season_id=season.id, matchday=round_number, kickoff_utc=kickoff,
                            home_team_id=home.id, away_team_id=away.id, status=status,
                            home_goals=1 if status == "finished" else None,
                            away_goals=0 if status == "finished" else None)
            db.add(fixture)
            db.flush()
            fixtures[code, key] = fixture.id

    codes = {code for code, _ in fixtures}
    base = db.query(Match.id)
    assert {row.id for row in _strategy_period_filter(db, base, codes, "season")} == {
        mid for (_, key), mid in fixtures.items() if key != "older"
    }
    assert {row.id for row in _strategy_period_filter(db, base, codes, "latest_round")} == {
        mid for (_, key), mid in fixtures.items() if key == "latest"
    }
    assert {row.id for row in _strategy_period_filter(db, base, codes, "round", 6)} == {
        mid for (_, key), mid in fixtures.items() if key in {"partial", "remaining"}
    }


def test_weekend_dates_use_madrid_and_include_monday():
    from datetime import date, timezone

    from backend.app.services.strategy_shadow import _weekend_dates

    madrid, start, end = _weekend_dates(datetime(2026, 12, 1, 8, tzinfo=timezone.utc))
    assert str(madrid) == "Europe/Madrid"
    assert (start, end) == (date(2026, 11, 27), date(2026, 12, 1))


def test_ranking_counts_only_current_run_of_settled_wins(db_session):
    league = Competition(code="laliga", name="La Liga", country="Spain")
    home, away = Team(canonical_name="Home"), Team(canonical_name="Away")
    db_session.add_all([league, home, away])
    db_session.flush()
    season = Season(competition_id=league.id, label="2026/27")
    db_session.add(season)
    db_session.flush()
    start = datetime(2026, 12, 1, 18)
    fixtures = [("finished", 2), ("finished", 1), ("finished", 0), ("finished", 3),
                ("scheduled", None), ("cancelled", None)]
    for index, (status, home_goals) in reversed(list(enumerate(fixtures))):
        kickoff = start + timedelta(days=index)
        match = Match(provider="test", provider_id=f"streak-{index}", competition_id=league.id,
                      season_id=season.id, kickoff_utc=kickoff, home_team_id=home.id,
                      away_team_id=away.id, status=status, home_goals=home_goals, away_goals=0)
        db_session.add(match)
        db_session.flush()
        db_session.add(StrategyCapture(
            match_id=match.id, captured_at=kickoff - timedelta(hours=5),
            payload={"decisions": {"original:principal": {"market": "home_win", "price": 1.6}}},
        ))
    db_session.flush()

    ranking = strategy_report(db_session, dashboard={"view": "ranking", "focus": "original"})
    rows = {row["variant"]: row for row in ranking["ranking"]}
    assert set(rows) == {"all", "no_corners"}
    for row in rows.values():
        assert (row["wins"], row["losses"], row["current_win_streak"]) == (3, 1, 1)

    ranking = strategy_report(db_session, date_to=start.replace(hour=0) + timedelta(days=2),
                              dashboard={"view": "ranking", "focus": "original"})
    assert all(row["current_win_streak"] == 0 for row in ranking["ranking"])


def _results_dashboard(**overrides):
    return {"view": "results", "focus": "original", "search": "", "market": None, "outcome": None,
            "sort": "kickoff", "direction": "desc", "page": 1, "page_size": 25, "kickoff_until": None, **overrides}


def test_capital_method_overlays_only_the_focused_strategy(db_session):
    from backend.tests.unit.test_capital_lab import capture_for, decision, make_league, make_match

    db = db_session
    now = datetime(2026, 12, 2, 18)
    real_now = datetime.now(timezone.utc).replace(tzinfo=None)
    league, season = make_league(db, code="laliga")
    won = make_match(db, league, season, kickoff=now - timedelta(hours=3), status="finished", home_goals=2, away_goals=0)
    lost = make_match(db, league, season, kickoff=now - timedelta(hours=2), status="finished", home_goals=0, away_goals=1)
    future = make_match(db, league, season, kickoff=real_now + timedelta(hours=2), status="scheduled")
    for match in (won, lost):
        db.add(capture_for(match, captured_at=match.kickoff_utc - timedelta(hours=1), decisions={
            "original:principal": decision(probability=.7, price=1.6),
            "corregida:principal": decision(probability=.6, price=1.6)}))
    db.add(capture_for(future, captured_at=real_now - timedelta(hours=1), decisions={
        "original:principal": decision(probability=.7, price=1.6),
        "corregida:principal": decision(probability=.6, price=1.6)}))
    db.flush()

    baseline = strategy_report(db, "principal", scope="all", dashboard=_results_dashboard())
    overlaid = strategy_report(db, "principal", scope="all", dashboard=_results_dashboard(), capital_method="fijo_10")

    # Capital amplio (300 EUR) frente a dos apuestas de 10 EUR: "fijo_10"
    # reproduce EXACTAMENTE la contabilidad plana de siempre.
    assert overlaid["strategies"]["original"] == baseline["strategies"]["original"]
    # Las otras 7 estrategias nunca pasan por el motor de capital.
    assert overlaid["strategies"]["corregida"] == baseline["strategies"]["corregida"]
    assert [row["stake_cents"] for row in overlaid["selection_history"]["rows"]] == [1000, 1000, 1000]

    upcoming = strategy_report(db, "principal", scope="all", dashboard=_results_dashboard(view="upcoming"),
                               capital_method="fijo_10")
    pick = next(row["decisions"]["original"] for row in upcoming["upcoming"] if row["match_id"] == future.id)
    assert pick["capital_stake_cents"] == 1000


def test_retrospective_capital_estimates_upcoming_selection(db_session, monkeypatch):
    from backend.app.services import capital_lab, prematch
    from backend.tests.unit.test_capital_lab import capture_for, decision, make_league, make_match

    db = db_session
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    league, season = make_league(db, code="laliga")
    finished = make_match(db, league, season, kickoff=now - timedelta(days=1), status="finished",
                          home_goals=2, away_goals=0)
    future = make_match(db, league, season, kickoff=now + timedelta(hours=8), status="scheduled")
    pick = decision(probability=.7, price=1.6)
    db.add(capture_for(finished, captured_at=finished.kickoff_utc - timedelta(hours=5),
                       decisions={"original:principal": pick}))
    db.flush()
    monkeypatch.setattr(prematch, "upcoming_provisionals", lambda *args: {
        future.id: {"decisions": {"original": dict(pick)}, "provisional": True},
    })
    replay, analysis = capital_lab.compute_optimal_capitalization(db, strategy="original", diagnostics=False)
    report = strategy_report(db, dashboard=_results_dashboard(), capital_method="optima_retrospectiva")
    estimate = report["upcoming"][0]["decisions"]["original"]
    assert estimate["capital_stake_cents"] == int(replay.available_cents * analysis["fraction"])
    assert estimate["capital_stake_estimated"] is True


@pytest.mark.parametrize("strategy", tuple(WEIGHTS))
def test_capital_uses_no_corners_capture_when_all_markets_has_no_pick(db_session, strategy):
    from backend.tests.unit.test_capital_lab import capture_for, decision, make_league, make_match

    db = db_session
    league, season = make_league(db, code="laliga")
    kickoff = datetime(2026, 12, 2, 20)
    match = make_match(db, league, season, kickoff=kickoff, status="finished", home_goals=0, away_goals=1)
    capture = capture_for(match, captured_at=kickoff - timedelta(hours=5), decisions={})
    capture.payload["cohort_decisions"] = {f"{strategy}:principal:no_corners": decision(probability=.7, price=1.6)}
    db.add(capture)
    db.flush()

    for view in ("results", "export"):
        report = strategy_report(db, market="no_corners", strategy=strategy, capital_method="pct_alta_5",
                                 dashboard=_results_dashboard(view=view, focus=strategy))
        history = report["selection_history"] if view == "results" else report
        row, = history["rows"]
        assert row["stake_cents"] == 1500 and row["profit_cents"] == -1500
        if view == "results":
            assert report["strategies"][strategy]["profit_cents"] == -1500
            assert report["strategies"][strategy]["roi"] == -1


def test_unknown_capital_method_leaves_flat_accounting_untouched(db_session):
    from backend.tests.unit.test_capital_lab import capture_for, decision, make_league, make_match

    db = db_session
    now = datetime(2026, 12, 2, 20)
    league, season = make_league(db, code="laliga")
    won = make_match(db, league, season, kickoff=now - timedelta(hours=1), status="finished", home_goals=2, away_goals=0)
    db.add(capture_for(won, captured_at=now - timedelta(hours=2), decisions={
        "original:principal": decision(probability=.7, price=1.6)}))
    db.flush()
    report = strategy_report(db, "principal", scope="all", dashboard=_results_dashboard(), capital_method="no_existe")
    assert report["strategies"]["original"]["profit_cents"] == 600
