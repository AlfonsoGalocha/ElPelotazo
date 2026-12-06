import datetime as dt

import pytest

from backend.app.api.routes.matches import list_matches
from backend.app.api.routes.predictions import _base_signal_query
from backend.app.db.models.core import Season, Team
from backend.app.db.models.matches import Match, MatchOddsHistory
from backend.app.db.models.modeling import ModelVersion, Prediction
from backend.app.db.models.publication import BotManualTicket, BotTrialCut, StrategyCapture
from backend.app.normalization.competitions import PRIMARY_COMPETITIONS, resolve_competition_id
from backend.app.services import bot_bankroll
from backend.app.services.promotion_service import evaluate_and_promote
from backend.app.services.strategy_shadow import WEIGHTS, capture_strategy_due, strategy_report
from backend.app.services.today_preview import build_today_previews


@pytest.mark.parametrize("competition_code", ["championship", "primeira_liga", "brasileirao_serie_a"])
def test_experimental_fixture_is_visible_only_in_its_scope_and_never_in_official_decisions(db_session, competition_code):
    db = db_session
    now = dt.datetime.utcnow()
    assert len(PRIMARY_COMPETITIONS) == 8
    competition_id = resolve_competition_id(db, competition_code)
    teams = [Team(canonical_name=f"Research isolation {side}") for side in ("home", "away")]
    season = Season(competition_id=competition_id, label="2099/00")
    version = ModelVersion(name="research", version="r1", market_family="goals", features=[],
                           hyperparameters={}, metrics={}, dataset_version=f"{competition_code}:1_matches", is_active=False,
                           created_at=now - dt.timedelta(days=1))
    db.add_all([*teams, season, version])
    db.flush()
    match = Match(provider="test", provider_id="experimental-isolation", competition_id=competition_id,
                  season_id=season.id, kickoff_utc=now + dt.timedelta(hours=5), home_team_id=teams[0].id,
                  away_team_id=teams[1].id, status="scheduled")
    db.add(match)
    db.flush()
    db.add(Prediction(match_id=match.id, market="over_2_5", line=2.5, selection="over",
                      model_version_id=version.id, created_at=now - dt.timedelta(minutes=1), model_probability=.7, calibrated_probability=.68,
                      fair_odds=1/.7, confidence=.8, data_quality=.8, explanation={}, features_used={}))
    quote = MatchOddsHistory(match_id=match.id, market="over_under_goals", line=2.5, selection="over",
                             bookmaker="test", price=1.7, snapshot_type="pre_match", recorded_at=now,
                             fetched_at=now, provider_updated_at=now)
    db.add(quote)
    db.flush()

    def listing(scope):
        return list_matches(db=db, competition_scope=scope, date_from=None, date_to=None, search=None, status=None, limit=999)

    assert match in listing("experimental") and match in listing("all")
    assert match not in listing("primary")
    assert _base_signal_query(db, None, True, scope="all_upcoming", competition_code=competition_code).count() == 0
    assert match not in db.query(Match).join(Match.competition).filter(bot_bankroll.trial_competitions()).all()
    with pytest.raises(ValueError, match="competiciones principales"):
        bot_bankroll.record_manual_ticket(db, quote.id, 100)
    assert not evaluate_and_promote(db, competition_code, version)["promoted"]
    preview = build_today_previews(db, [match], now)[match.id]
    assert preview["experimental_forecast"] == {"market": "over_2_5", "probability": .68}
    assert preview["opportunity"] is None

    from backend.app.services.strategy_operations import operations_report

    upcoming = operations_report(db, now, scope="experimental")["upcoming"][0]
    assert upcoming["reason"] == "pending_analysis"
    assert upcoming["window_opens"] == now.isoformat() + "Z"
    assert capture_strategy_due(db, now - dt.timedelta(seconds=1), experimental=True) == 0
    preview = capture_strategy_due(db, now, experimental=True, preview_match_ids=[match.id])[match.id]
    assert preview["predictions"] == 1 and len(preview["decision_reasons"]) == 56
    assert db.get(StrategyCapture, match.id) is None
    assert capture_strategy_due(db, now) == 0
    assert capture_strategy_due(db, now, experimental=True) == 0
    now = match.kickoff_utc - dt.timedelta(minutes=10)
    assert capture_strategy_due(db, now, experimental=True) == 1
    saved = db.get(StrategyCapture, match.id)
    assert saved.captured_at < match.kickoff_utc
    assert saved.payload["reason"] == "no_valid_quotes"
    assert len(saved.payload["decisions"]) == len(WEIGHTS) * len(saved.payload["bands"])
    assert "bot_observation" in saved.payload
    assert capture_strategy_due(db, now, experimental=True) == 0
    assert strategy_report(db)["fixtures"] == 0
    assert strategy_report(db, scope="experimental")["fixtures"] == 1
    assert db.query(BotTrialCut).count() == 0 and db.query(BotManualTicket).count() == 0
