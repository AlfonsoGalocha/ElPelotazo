from datetime import datetime, timedelta

import pytest

from backend.app.services import adaptive_capital as cai
from backend.app.services.capital_methods import LedgerState

NOW = datetime(2026, 12, 1, 17)
BANK = LedgerState(30000, 0, 0, 0, 0, 30000)


def candidate(id, *, league="laliga", probability=.80, kickoff=NOW + timedelta(hours=1)):
    return cai.Opportunity(id, league, "over_1_5", kickoff, probability, 1.65)


def test_batch_is_deterministic_and_caps_total_individual_and_cash():
    prospects = [candidate(i) for i in range(20)]
    first, audit = cai.allocate({"profile": 1}, BANK, prospects, [], [], NOW)
    second, reverse_audit = cai.allocate({"profile": 1}, BANK, list(reversed(prospects)), [], [], NOW)
    assert first == second and audit == reverse_audit
    assert 0 < sum(first.values()) <= 10500
    assert all(0 <= stake <= 1650 for stake in first.values())
    assert all(row["batch_size"] == 20 for row in audit.values())
    tight = LedgerState(2000, 28000, 0, 0, 0, 30000)
    sizes, _ = cai.allocate({"profile": 1}, tight, prospects, [], [], NOW)
    assert not any(sizes.values())


def test_no_future_or_equal_time_observations_and_drawdown_never_boosts():
    pick = candidate(1)
    previous = cai.Observation(candidate(2), NOW - timedelta(seconds=1), False, 1000, -1000)
    future = [cai.Observation(candidate(3), NOW + delay, True, 1000, 650)
              for delay in (timedelta(), timedelta(hours=1))]
    actual, audited = cai.allocate({}, BANK, [pick], [previous, *future], [], NOW)
    expected, _ = cai.allocate({}, BANK, [pick], [previous], [], NOW)
    assert actual == expected
    assert audited[1]["history"]["n"] == 1
    assert audited[1]["p_adapted"] < pick.probability
    impaired = LedgerState(25000, 0, 0, 0, 5000, 30000)
    after_loss, _ = cai.allocate({}, impaired, [pick], [previous], [], NOW)
    assert after_loss[1] <= actual[1]


def test_pending_correlated_selection_reduces_allocation():
    pick = candidate(1)
    pending = candidate(2)
    ledger = LedgerState(26500, 3500, 0, 0, 0, 30000)
    correlated, _ = cai.allocate({}, ledger, [pick], [], [(pending, 3500)], NOW)
    unrelated, _ = cai.allocate({}, ledger, [pick], [], [(candidate(2, league="serie_a"), 3500)], NOW)
    assert correlated[1] < unrelated[1]


def test_historical_fallback_and_prospective_settlement_are_distinct():
    pick = candidate(1)
    assert cai.historical_end(pick.kickoff) == pick.kickoff + timedelta(hours=2)
    registered = pick.kickoff + timedelta(hours=5)
    assert cai.historical_end(pick.kickoff, registered) == registered
    rows = [(pick, 1000, registered, "won", 650)]
    pending, known = cai.prospective_inputs(rows, registered)
    assert pending == [(pick, 1000)] and not known
    pending, known = cai.prospective_inputs(rows, registered + timedelta(microseconds=1))
    assert not pending and known[0].won


def test_stress_simulation_reproducible_and_more_losses_at_lower_accuracy():
    tickets = [dict(match_id=i, kickoff=f"2026-12-{1 + i:02d}T18:00:00Z", league="laliga",
                    price=1.65, stake_cents=500, adaptive=dict(p_adapted=.75, posterior_sigma=.07))
               for i in range(12)]
    first = cai.simulate(tickets, 30000, 7, 1000)
    assert first == cai.simulate(tickets, 30000, 7, 1000)
    assert first["stress"]["55"]["probability_of_loss"] > first["stress"]["84"]["probability_of_loss"]
    assert first["stress"]["55"]["cvar_5pct_cents"] <= first["stress"]["55"]["median_final_cents"]


def test_rejects_non_integer_or_out_of_range_profile():
    for value in (True, -1, 3, 1.0, "1"):
        with pytest.raises(ValueError):
            cai.profile_index({"profile": value})


def test_postgres_capture_and_settlement_share_transaction_lock():
    """Opt-in against PostgreSQL. Both transactions roll back."""
    import os

    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    from backend.app.services import bot_center_engine, capital_lab

    url = os.environ.get("CAI_POSTGRES_TEST_URL")
    if not url:
        pytest.skip("CAI_POSTGRES_TEST_URL no está configurada")
    engine = create_engine(url)
    try:
        cases = (
            (capital_lab.CAPITAL_LAB_ADVISORY_LOCK_ID,
             capital_lab.capture_capital_lab_due, capital_lab.settle_capital_lab_due),
            (bot_center_engine.BOT_CENTER_CAPTURE_LOCK_ID,
             bot_center_engine.capture_bot_center_due, bot_center_engine.settle_bot_center_due),
        )
        for lock, capture, settle in cases:
            for action in (capture, settle):
                with Session(engine) as holding, Session(engine) as waiting:
                    holding.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": lock})
                    waiting.execute(text("SET LOCAL lock_timeout = '250ms'"))
                    with pytest.raises(OperationalError) as timeout:
                        action(waiting, now=NOW)
                    assert timeout.value.orig.sqlstate == "55P03"
    finally:
        engine.dispose()


def test_v2_realized_profit_and_loss_change_bankroll_for_a_whole_batch():
    from dataclasses import replace

    params = {"engine_version": 2, "policy": "compuesta"}
    candidates = [candidate(i, league=str(i), probability=.92) for i in range(5)]
    for net in (2500, 10000, -2000):
        equity = 30000 + net
        ledger = replace(BANK, initial_capital_cents=30000, available_cents=equity - 4000,
                         committed_cents=4000, realized_profit_cents=max(0, net),
                         realized_loss_cents=max(0, -net), peak_equity_cents=max(30000, equity))
        stakes, audit = cai.allocate(params, ledger, candidates, [], [], NOW)
        reversed_stakes, _ = cai.allocate(params, ledger, candidates[::-1], [], [], NOW)
        assert stakes == reversed_stakes
        assert {line["equity_cents"] for line in audit.values()} == {equity}
        assert {line["committed_cents"] for line in audit.values()} == {4000}
        assert all(line["initial_capital_cents"] == 30000 for line in audit.values())
        assert sum(stakes.values()) <= ledger.available_cents
        if net > 0:
            previous, _ = cai.allocate(params, replace(BANK, available_cents=26000, committed_cents=4000),
                                       candidates, [], [], NOW)
            assert stakes[0] > previous[0]


def test_v2_protection_segregates_principal_and_realized_gains_from_budget():
    ledger = LedgerState(30000, 18000, 2000, 20000, 0, 50000, initial_capital_cents=30000)
    params = {"engine_version": 2, "policy": "proteccion", "retention_bps": 5000}
    stakes, audit = cai.allocate(params, ledger, [candidate(i) for i in range(5)], [], [], NOW)
    snapshot = audit[0]
    assert snapshot["effective_reserve_cents"] == 13000
    assert snapshot["reserved_cash_cents"] == 11000
    assert sum(stakes.values()) <= 30000 - 11000 - snapshot["cash_buffer_cents"]
    assert snapshot["simultaneous_worst_loss_cents"] == sum(stakes.values()) + 18000
    with pytest.raises(ValueError, match="concilia"):
        inconsistent = LedgerState(32000, 0, 0, 0, 0, 32000, initial_capital_cents=30000)
        cai.allocate(params, inconsistent, [candidate(1)], [], [], NOW)


def test_v2_validates_money_rounding_and_does_not_learn_from_other_scenarios():
    assert cai.winning_profit(1, 1.50, 2) == 0
    assert cai.winning_profit(3, 1.50, 2) == 2
    params = {"engine_version": 2, "policy": "riesgo"}
    known = cai.Observation(candidate(2), NOW - timedelta(seconds=1), False, 100, -100)
    future = cai.Observation(candidate(3), NOW, True, 100, 65)
    left, audit = cai.allocate(params, BANK, [candidate(1)], [known, future], [], NOW)
    expected, _ = cai.allocate(params, BANK, [candidate(1)], [known], [], NOW)
    _, independent = cai.allocate(params, BANK, [candidate(1)], [], [], NOW)
    assert left == expected
    assert audit[1]["history"]["n"] == 1
    assert independent[1]["history"]["n"] == 0
    assert independent[1]["p_adapted"] > audit[1]["p_adapted"]
