import pytest

from backend.app.services import historical_equilibrium as eq


def test_sporting_and_economic_evidence_do_not_mix():
    fixture = {"kickoff": "2026-12-01T04:00:00Z"}
    result = eq.prediction_metrics([
        (fixture, dict(outcome="lost", economic_outcome="won", price=2, probability=.8, reference={"probability": .5})),
        (fixture, dict(outcome="won", price=2, probability=.8)),
        (fixture, dict(outcome="pending", price=2, probability=.5)),
    ])
    assert result["sample"] == 2 and result["wins"] == 1
    assert result["economic_wins"] == 2
    assert result["brier"] == pytest.approx(.34)
    assert result["calibration_gap"] == pytest.approx(.3)
    assert result["market_brier_gain"] == pytest.approx(-.39)


def test_open_exposure_uses_time_and_equity_and_recovers():
    checkpoints = [
        dict(at="2026-12-01T04:00:00Z", equity_cents=10000, committed_cents=3000),
        dict(at="2026-12-01T08:00:00Z", equity_cents=9000, committed_cents=1000),
        dict(at="2026-12-01T12:00:00Z", equity_cents=10000, committed_cents=0),
    ]
    got = eq._path(checkpoints, 10000, "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z")
    assert got["peak_exposure_pct"] == .3
    assert got["mean_exposure_pct"] == pytest.approx((.3+1/9)/6)
    assert got["longest_recovered_days"] == pytest.approx(8/24)
    assert got["open_drawdown_days"] is None


def test_cluster_bootstrap_excludes_absent_evidence_and_preserves_joint_profit_and_stake():
    assert eq._bootstrap([(100, 1000, 3)] * 4, 30000) == {}
    result = eq._bootstrap([(100, 1000, 3)] * 5, 30000)
    assert result["roi_interval"] == [.1, .1]
    assert result["large_loss_risk"] == 0


def _row(id, profit, drawdown, n=100):
    return dict(id=id, method="fixed", eligible=True,
                metrics=dict(initial_capital_cents=30000, max_drawdown_pct=drawdown, net_profit_cents=profit, roi=.10),
                historical=dict(initial_return=profit/30000, positive_days=.6, positive_weeks=.6, days=8,
                                sample=n, effective_days=8, peak_exposure_pct=.15, large_loss_risk=.05,
                                fixed_roi=.06, matched_control=None, leave_out={"best_three_days": 0}))


def test_penalizes_risk_even_when_profit_is_higher_and_shrinks_small_samples():
    rows = [_row("low_risk", 15000, 25/300), _row("high_risk", 25000, 160/300),
            _row("lucky_small", 2000, 0, 2)]
    eq.score_rows(rows)
    safe, risky, small = [row["historical"] for row in rows]
    assert safe["score"] > risky["score"]
    assert abs(small["dimensions"]["return_risk"]-50) < abs(risky["dimensions"]["return_risk"]-50)
    assert safe["coverage"] == 90
    assert "prediction" not in safe["dimensions"]
    assert eq.sensitivity(rows)["minimum_top10_overlap"] == 2


def test_pareto_compares_all_four_metrics_without_breaking_economic_ties():
    first = _row("first", 12000, .10)
    same = _row("same", 12000, .10)
    worse = _row("worse", 10000, .20)
    eq.score_rows([first, same, worse])
    assert [r["historical"]["pareto"] for r in (first, same, worse)] == [True, True, False]


def test_redundant_dimensions_are_adjusted_only_with_enough_common_evidence():
    rows = [_row(str(index), 5000 + index*100, .15) for index in range(40)]
    for index, row in enumerate(rows):
        row["historical"]["large_loss_risk"] = .9 - index/50
    eq.score_rows(rows)
    assert all("robustness" in row["historical"]["adjusted_dimensions"] for row in rows)
    # A perfectly correlated auxiliary dimension adds no independent signal.
    assert len({round(row["historical"]["dimensions"]["robustness"], 9) for row in rows}) == 1
