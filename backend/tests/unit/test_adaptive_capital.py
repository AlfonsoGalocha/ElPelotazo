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
