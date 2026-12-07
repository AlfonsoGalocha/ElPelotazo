from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.services import adaptive_capital as cai, capital_lab as lab, capital_math
from backend.app.services.capital_methods import LedgerState, request_stake


def test_single_outcome_optima_use_actual_boundaries():
    assert capital_math.optimize_fraction([(1.5, "lost")]).fraction == 0
    assert capital_math.optimize_fraction([(1.5, "won")]).fraction == capital_math.UPPER_BOUND
    assert capital_math.optimize_fraction([(1.5, "lost")], include_boundaries=False).fraction > 0


def test_decimal_replay_does_not_drop_a_cent_from_exact_product():
    state = LedgerState(100, 0, 0, 0, 0, 100)
    pick = {"probability": .8, "price": 1.5}
    assert request_stake("percent", {"fraction": .29}, state, pick, exact_decimal=True).stake_cents == 29


def test_exact_duplicate_residual_is_removed_but_roi_penalty_stays():
    now = datetime(2026, 12, 1)
    state = LedgerState(30000, 0, 0, 0, 0, 30000)
    candidate = cai.Opportunity(1, "laliga", "home_win", now, .80, 1.5)
    history = [cai.Observation(candidate, now - timedelta(days=1), False, 100, -100)]
    params = {"engine_version": 2, "policy": "riesgo"}
    _, before = cai.allocate(params, state, [candidate], history, [], now)
    _, after = cai.allocate(params, state, [candidate], history, [], now, historical_revision=True)
    assert before[1]["risk_drag"] - after[1]["risk_drag"] == pytest.approx(.8 / 21)
    assert after[1]["risk_drag"] > 0
    assert before[1]["uncertainty_drag"] == after[1]["uncertainty_drag"]


def test_unfunded_candidate_cannot_create_correlation_exposure_in_replay():
    now = datetime(2026, 12, 1)
    state = LedgerState(30000, 0, 0, 0, 0, 30000)
    good = cai.Opportunity(1, "laliga", "home_win", now, .70, 1.5)
    bad = cai.Opportunity(2, "laliga", "home_win", now, .40, 1.5)
    single, _ = cai.allocate({}, state, [good], [], [], now, historical_revision=True)
    revised, audit = cai.allocate({}, state, [good, bad], [], [], now, historical_revision=True)
    legacy, _ = cai.allocate({}, state, [good, bad], [], [], now)
    assert revised == {1: single[1], 2: 0}
    assert legacy[1] < revised[1]
    assert audit[1]["correlation_penalty"] == 1


@pytest.mark.parametrize("capital", [5000, 10000, 30000, 50000, 100000])
@pytest.mark.parametrize("size", [1, 5, 10, 20])
def test_controlled_replay_matrix(capital, size):
    now = datetime(2026, 12, 1)
    rows = []
    for group in range(6):
        for slot in range(size):
            identifier = group * size + slot
            capture = now + timedelta(hours=group)
            kickoff = capture + timedelta(hours=1)
            row = {"match_id": identifier, "match": str(identifier), "league": "laliga",
                   "capture": capture.isoformat() + "Z", "kickoff": kickoff.isoformat() + "Z"}
            pick = {"market": "home_win", "price": 1.40 + .1 * (slot % 5),
                    "probability": .55 + .07 * (slot % 5),
                    "outcome": "lost" if group in (1, 2) else "won"}
            pick["prediction_id"] = identifier + 1
            rows.append((row, pick))
    inputs = SimpleNamespace(
        predictions={d["prediction_id"]: SimpleNamespace(
            uncertainty_low=max(.01, d["probability"]-.03), uncertainty_high=min(.99, d["probability"]+.03),
            model_probability=d["probability"], market_probability=None, market_probability_source=None)
            for _, d in rows}, reliability={(r["league"], d["market"], datetime.fromisoformat(r["capture"][:-1])):
                                     SimpleNamespace(n_observations=150, source_level="competition_market", value=.8)
                                     for r, d in rows},
        load_predictions=lambda _: None, load_reliability=lambda _: None,
    )
    configs = [*lab.REFERENCE_METHOD_SEEDS, *cai.SEEDS, *cai.V2_SEEDS,
               {"method": "fixed", "params": {"stake_cents": 500}},
               {"method": "optimal_fraction", "params": {"fraction": .7554791985065443}},
               {"method": "optimal_fraction", "params": {"fraction": .02}}]
    for config in configs:
        args = (len(rows), config["method"], config["params"], capital, "cumulative")
        result = lab._replay(inputs, rows, *args)
        reversed_result = lab._replay(inputs, rows[::-1], *args)
        assert [t["stake_cents"] for t in result.tickets] == [t["stake_cents"] for t in reversed_result.tickets]
        for point in result.capital_timeline:
            balances = [point[key] for key in ("available_cents", "committed_cents", "reserve_cents")]
            assert min(balances) >= 0
            assert point["equity_cents"] == sum(balances)
        assert result.equity_cents == capital + result.realized_profit_cents - result.realized_loss_cents
        for ticket in result.tickets:
            if ticket["stake_cents"]:
                assert ticket["settled_at"] > ticket["decision_at"]
                assert ticket["stake_cents"] >= config["params"].get("min_stake_cents", 1)
