from backend.app.services.strategy_consensus import agreements, market_in_variant, research_report
from backend.app.services.strategy_dashboard import selection_calibration
from backend.app.services.strategy_shadow import _probability_metrics, economics


def pick(market="over_2_5", **overrides):
    return {"market": market, "line": 2.5, "selection": "over", "probability": .7,
            "price": 1.6, "ev": .12, "kickoff": "2026-12-03T19:00:00Z",
            "match_id": 1, "outcome": "won", **overrides}


def test_groups_events_across_prices_but_separates_lines_sides_and_periods():
    decisions = {"original": pick(), "corregida": pick(price=1.7),
                 "mixta_80_20": pick(line=1.5), "mixta_65_35": pick(period="first_half"),
                 "mixta_50_50": pick(team_id=99), "mixta_35_65": pick(selection="under"),
                 "mixta_20_80": pick(settlement_rule="extra_time"), "mercado": None}
    observed = agreements({"decisions": decisions})
    assert list(observed[0]) == ["original", "corregida"]
    assert sorted(map(len, observed)) == [1, 1, 1, 1, 1, 2]


def test_market_views_filter_frozen_decisions():
    assert not market_in_variant("corners_over_8_5", "no_corners")
    assert market_in_variant("over_2_5", "no_corners")
    assert market_in_variant("corners_under_9_5", "only_corners")
    assert not market_in_variant("over_2_5", "only_corners")
    assert not market_in_variant("corners_under_9_5", "corners_over_8_5")


def test_research_uses_only_prospective_cuts_and_no_votes_as_probabilities():
    archived = {"match_id": 1, "match": "A – B", "capture": "2026-12-02T10:11:00Z",
                "kickoff": "2026-12-03T19:00:00Z", "league": "test",
                "decisions": {"original": pick(), "corregida": pick(),
                              "mercado": None, "mixta_80_20": None},
                "decision_reasons": {"mercado": "no_independent_reference", "mixta_80_20": "no_eligible_market"}}
    prior = {**archived, "capture": "2026-12-01T10:11:00Z"}
    args = ("principal", None, economics, _probability_metrics, selection_calibration, 1000)
    report = research_report([archived, prior], *args)
    assert report["baseline_cuts"] == 1
    assert report["unique_selections"] == 1
    assert report["availability"] == {"abstain": 1, "unavailable": 1}
    group = report["groups"]["1–2"]
    assert group["mean_probability"] == .7
    assert group["accuracy_interval"] is None
    assert group["by_strategy"]["original"]["brier"] > 0
