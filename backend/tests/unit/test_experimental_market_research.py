import datetime as dt
from types import SimpleNamespace

import pytest

from backend.app.services.experimental_market_research import freeze_research_rows, research_report


def test_experimental_research_grades_models_and_market_on_identical_eligible_quotes():
    cutoff = dt.datetime(2026, 11, 30, 18)
    forecast = SimpleNamespace(market="home_win", model_probability=.6, calibrated_probability=.55)
    priced = [SimpleNamespace(id=i, bookmaker="Pinnacle", snapshot_type="pre_match", market="match_result",
                              line=None, selection=side, price=price, provider_updated_at=cutoff,
                              recorded_at=cutoff, fetched_at=cutoff)
              for i, (side, price) in enumerate((("home", 2.), ("draw", 3.), ("away", 4.)))]
    late = [SimpleNamespace(**{**vars(row), "id": row.id + 10,
                               "recorded_at": cutoff + dt.timedelta(seconds=1)}) for row in priced]
    [frozen] = freeze_research_rows([forecast], priced + late, cutoff)
    reference = frozen["reference"]
    assert reference["quote_ids"] == [0, 1, 2]
    assert reference["overround"] == pytest.approx(1 / 12)
    assert reference["probability"] == pytest.approx(6 / 13)
    assert frozen["probabilities"]["mixta_50_50"] == pytest.approx((.6 + 6 / 13) / 2)
    [unpriced] = freeze_research_rows([forecast], priced[:2], cutoff)
    assert unpriced["reference"] is None
    result = SimpleNamespace(status="finished", home_goals=2, away_goals=0)
    graded = research_report([({"experimental_research": [row]}, result, None) for row in (frozen, unpriced)])
    assert graded["home_win"]["settled"] == 2
    assert graded["home_win"]["paired"] == 1
    assert len(graded["home_win"]["scores"]) == 8
