from random import Random

import pytest

from backend.app.services.capital_allocation import Request, resolve_batch
from backend.app.services.capital_methods import LedgerState, StakeDecision, request_stake


@pytest.mark.parametrize("size", [1, 2, 3, 5, 10, 20])
@pytest.mark.parametrize("method,params", [
    ("fixed", {"stake_cents": 1000}),
    ("reserve", {"base_stake_cents": 1000}),
    ("percent", {"fraction": .05}),
    ("optimal_fraction", {"fraction": .08}),
    ("reinvestment", {"base_stake_cents": 1000, "lockup_selections": 20, "profit_fraction": .5}),
])
def test_equal_intentions_are_independent_of_order(size, method, params):
    state = LedgerState(6000, 9000, 15000, 2000, 500, 30000, 25, 30000)
    intent = request_stake(method, params, state, {"probability": .75, "price": 1.6})
    requests = [Request(i, intent) for i in range(size)]
    rules = {"max_daily_stake_cents": 3600, "max_stake_fraction_per_match": .2}
    expected = resolve_batch(state, requests, rules, daily_stake_cents=400)
    assert len({outcome.stake_cents for outcome, _ in expected.values()}) == 1
    assert sum(outcome.stake_cents for outcome, _ in expected.values()) <= 3200
    for seed in range(10):
        Random(seed).shuffle(requests)
        assert resolve_batch(state, requests, rules, daily_stake_cents=400) == expected
    assert state.equity_cents == 30000


def test_equal_intents_do_not_break_tie_by_fixture_id_when_slots_are_limited():
    state = LedgerState(900, 100, 500, 0, 0, 1500)
    requests = [Request(key, StakeDecision("selected", amount, "test"))
                for key, amount in [(1, 300), (2, 200), (3, 200)]]
    result = resolve_batch(state, requests, {"max_concurrent_tickets": 3}, pending_count=1)
    assert [outcome.stake_cents for outcome, _ in result.values()] == [300, 0, 0]


def test_transport_minimum_and_duplicate_requests():
    state = LedgerState(3, 0, 1000, 0, 0, 1003)
    requests = [Request(key, StakeDecision("selected", 10, "kelly_fraccionado"), 2) for key in (1, 2)]
    result = resolve_batch(state, requests)
    assert all(ticket.stake_cents == 0 for ticket, _ in result.values())
    with pytest.raises(ValueError):
        resolve_batch(state, [requests[0], requests[0]])
