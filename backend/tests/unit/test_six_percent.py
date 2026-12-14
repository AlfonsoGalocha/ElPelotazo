"""Metodo de capitalizacion "6 %" -- sin BD, mismo estilo que
`test_capital_methods.py`/`test_capital_allocation.py`. Cada caso recibe un
`LedgerState` y los numeros del dia ya resueltos por el llamador (este
modulo nunca lee la base de datos ni guarda estado propio, ver docstring de
`six_percent.py`)."""

import datetime as dt

from backend.app.services.capital_methods import LedgerState
from backend.app.services.six_percent import (
    DEFAULT_PARAMS, bankroll_reference_cents, jornada_bounds, jornada_date, size_batch,
)


def ledger(available, committed=0, realized_profit=0, realized_loss=0):
    equity = available + committed
    return LedgerState(available_cents=available, committed_cents=committed, protected_reserve_cents=0,
                       realized_profit_cents=realized_profit, realized_loss_cents=realized_loss,
                       peak_equity_cents=equity)


def test_thirteen_selections_at_once_all_receive_40_pct_over_n_regardless_of_batch_order():
    state = ledger(40000)
    result = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=40000, known_before=0, batch_size=13)
    assert result.decision == "selected"
    assert result.stake_cents == 1230  # 40 %/13 de 400 EUR = 12,3077 EUR -> 12,30 EUR
    # El orden de llegada dentro del mismo lote no puede importar: recalcular
    # con otro tamano de lote "aparente" (p.ej. si llegaran de una en una
    # pero ya se supiera que hay 13 conocidas) da el mismo importe.
    same = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=40000, known_before=12, batch_size=1)
    assert same.stake_cents == result.stake_cents


def test_three_selections_all_receive_the_flat_six_percent():
    state = ledger(40000)
    result = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=40000, known_before=0, batch_size=3)
    assert result.decision == "selected"
    assert result.stake_cents == 2400  # 6 % de 400 EUR


def test_bankroll_reference_never_subtracts_committed_pending_money():
    still_pending = ledger(9400, committed=600)
    assert bankroll_reference_cents(still_pending) == 10000


def test_pending_bet_does_not_shrink_the_next_stake_but_settlement_updates_it():
    # Primera seleccion del dia ya colocada (N conocido = 1) y TODAVIA
    # pendiente de liquidar: la banca de referencia no se mueve por eso, y la
    # segunda recibe simplemente el 6 % de esa misma banca (40 %/2 = 20 % > 6 %).
    pending_ledger = ledger(9400, committed=600)
    result_while_pending = size_batch(
        DEFAULT_PARAMS, pending_ledger, bankroll_reference_cents=bankroll_reference_cents(pending_ledger),
        known_before=1, batch_size=1,
    )
    assert result_while_pending.bankroll_reference_cents == 10000
    assert result_while_pending.stake_cents == 600  # 6 % de 10000

    # Si en cambio esa primera selección YA liquido con perdida, la banca de
    # referencia cae y la siguiente stake se actualiza a la baja.
    settled_loss_ledger = ledger(9400, committed=0, realized_loss=600)
    result_after_loss = size_batch(
        DEFAULT_PARAMS, settled_loss_ledger, bankroll_reference_cents=bankroll_reference_cents(settled_loss_ledger),
        known_before=1, batch_size=1,
    )
    assert result_after_loss.bankroll_reference_cents == 9400
    assert result_after_loss.stake_cents == 560  # 6 % de 9400 = 564 -> redondeo a 0,10 EUR


def test_never_commits_more_than_40_pct_of_the_bankroll_even_when_new_selections_arrive_later():
    bankroll = 100000  # 1000 EUR
    # 5 selecciones ya colocadas por la manana al 6 % cada una (30 % comprometido).
    committed_so_far = 5 * 6000
    state = ledger(bankroll - committed_so_far, committed=committed_so_far)
    # Por la tarde llegan 2 selecciones nuevas: N total del dia = 7. El 40 %/7
    # (~5,71 %) ya cabe por debajo del 6 %, pero solo queda un 10 % de margen
    # (10.000 centimos) para repartir entre las 2 -- el reparto se recorta
    # (nunca sequencial) para no pasar del tope, sin caer por debajo del suelo.
    result = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=bankroll, known_before=5, batch_size=2)
    total_committed_after = committed_so_far + result.stake_cents * 2
    assert total_committed_after <= round(0.40 * bankroll)
    assert result.decision == "selected"
    assert result.stake_cents == 5000

    # Si en cambio llegan 8 de golpe, el reparto equitativo haria caer cada
    # una por debajo del suelo del 2 % -- se abstiene entera (nunca un
    # residuo), aunque matematicamente "cupieran" sumando menos del 40 %.
    result_too_many = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=bankroll, known_before=5, batch_size=8)
    assert result_too_many.decision == "abstained" and result_too_many.reason == "sin_presupuesto"
    assert committed_so_far + result_too_many.stake_cents * 8 <= round(0.40 * bankroll)


def test_floor_below_2_pct_abstains_with_sin_presupuesto_never_a_residual_stake():
    bankroll = 100000
    # El dia ya comprometio el 39,99 % -- casi sin presupuesto para una mas.
    state = ledger(bankroll - 39990, committed=39990)
    result = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=bankroll, known_before=1, batch_size=1)
    assert result.decision == "abstained"
    assert result.reason == "sin_presupuesto"
    assert result.stake_cents == 0


def test_no_budget_or_no_known_selections_abstains_without_crashing():
    state = ledger(0)
    result = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=0, known_before=0, batch_size=1)
    assert result.decision == "abstained" and result.stake_cents == 0


def test_replay_is_reproducible_with_fixed_inputs():
    state = ledger(40000)
    first = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=40000, known_before=0, batch_size=13)
    second = size_batch(DEFAULT_PARAMS, state, bankroll_reference_cents=40000, known_before=0, batch_size=13)
    assert first == second


def test_jornada_date_uses_the_0600_europe_madrid_cutoff():
    # 05:59 hora de Madrid en invierno (UTC+1) todavia pertenece al dia anterior.
    before_cutoff = dt.datetime(2026, 12, 6, 4, 59)  # UTC naive == 05:59 Madrid
    after_cutoff = dt.datetime(2026, 12, 6, 5, 0)  # UTC naive == 06:00 Madrid
    assert jornada_date(before_cutoff) == dt.date(2026, 12, 5)
    assert jornada_date(after_cutoff) == dt.date(2026, 12, 6)


def test_jornada_bounds_round_trip_into_the_same_jornada():
    day = dt.date(2026, 12, 6)
    start, end = jornada_bounds(day)
    assert jornada_date(start) == day
    assert jornada_date(end - dt.timedelta(microseconds=1)) == day
    assert end - start == dt.timedelta(days=1)
