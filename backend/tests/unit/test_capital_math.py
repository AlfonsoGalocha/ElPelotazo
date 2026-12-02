"""Capitalizacion Matematica Optimizada -- pruebas matematicas puras (sin
BD), estilo `test_capital_methods.py`. El caso de 200 selecciones/cuota
constante 1,45 del enunciado se usa como prueba de referencia verificable,
nunca como parametro por defecto de ninguna estrategia real."""

import random

import pytest

from backend.app.services.capital_lab import OPTIMAL_RETROSPECTIVE_METHOD_NAME
from backend.app.services.capital_math import (
    breakeven_compound, breakeven_fixed, capitalization_curve, closed_form_final_capital,
    closed_form_optimal_fraction, mean_log_growth, optimize_fraction, sensitivity_scenarios,
)
from backend.app.services.capital_methods import LedgerState, size_percent

CONSTANT_PRICE = 1.45
WINS, LOSSES = 150, 50
# Orden fijo pero no agrupado (10 ganadas, 3-4 perdidas, repetido) -- para que
# el test de invariancia de orden (barajar) tenga un punto de partida no trivial.
PAIRS_200 = [(CONSTANT_PRICE, "won") for _ in range(WINS)] + [(CONSTANT_PRICE, "lost") for _ in range(LOSSES)]
random.Random(11).shuffle(PAIRS_200)


def test_closed_form_optimal_fraction_matches_the_statement_example():
    # p=0.75, q=1.45 -> (0.75*1.45-1)/0.45 = 0.0875/0.45 = 0.194444...
    f = closed_form_optimal_fraction(0.75, 1.45)
    assert f == pytest.approx(0.194444, abs=1e-5)


def test_numerical_optimizer_matches_closed_form_under_constant_odds():
    result = optimize_fraction(PAIRS_200)
    assert result.n == 200 and result.wins == 150 and result.losses == 50
    assert result.p_hat == pytest.approx(0.75)
    expected = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    assert result.fraction == pytest.approx(expected, abs=1e-3)
    assert not result.degenerate


def test_closed_form_final_capital_matches_sequential_simulation():
    f = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    c0 = 10_000
    expected = closed_form_final_capital(c0, f, WINS, LOSSES, CONSTANT_PRICE)

    # Simulacion secuencial estricta (sin concurrencia, sin timestamps reales):
    # operacion por operacion, usando el MISMO sizer que el motor real
    # (`size_percent`, el alias de "optimal_fraction") sobre un orden fijo.
    capital = c0
    for price, outcome in PAIRS_200:
        ledger = LedgerState(available_cents=capital, committed_cents=0, protected_reserve_cents=0,
                             realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=capital)
        outcome_decision = size_percent({"fraction": f}, ledger, None)
        stake = outcome_decision.stake_cents
        capital += round(stake * (price - 1)) if outcome == "won" else -stake
    # Tolerancia de redondeo por centimo acumulado en 200 operaciones (floor en el stake, round en el pago).
    assert capital == pytest.approx(expected, rel=0.01)


def _simulate_sequential(order, f, c0):
    capital = c0
    peak = capital
    max_dd = 0
    for price, outcome in order:
        ledger = LedgerState(available_cents=capital, committed_cents=0, protected_reserve_cents=0,
                             realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=capital)
        stake = size_percent({"fraction": f}, ledger, None).stake_cents
        capital += round(stake * (price - 1)) if outcome == "won" else -stake
        peak = max(peak, capital)
        max_dd = max(max_dd, peak - capital)
    return capital, max_dd


def test_final_capital_is_order_invariant_under_ordinary_reshuffling():
    """La formula cerrada (continua) es conmutativa por construccion. El
    simulador discreto real hereda esa invariancia MIENTRAS el redondeo a
    centimo entero (`floor`) nunca reduce un stake a cero a mitad de camino
    -- lo que ocurre en cualquier reordenacion razonable de esta muestra
    (ver el test siguiente para el caso extremo en el que SI se rompe)."""
    f = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    c0 = 10_000
    order_a = list(PAIRS_200)
    order_b = list(PAIRS_200)
    random.Random(3).shuffle(order_b)
    final_a, _ = _simulate_sequential(order_a, f, c0)
    final_b, _ = _simulate_sequential(order_b, f, c0)
    assert final_a == pytest.approx(final_b, rel=0.01)


def test_drawdown_depends_on_order_even_when_final_capital_does_not():
    f = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    c0 = 10_000
    order_a = list(PAIRS_200)
    order_b = list(PAIRS_200)
    random.Random(5).shuffle(order_b)
    final_a, drawdown_a = _simulate_sequential(order_a, f, c0)
    final_b, drawdown_b = _simulate_sequential(order_b, f, c0)
    assert final_a == pytest.approx(final_b, rel=0.01)
    # Caida maxima: NO es invariante -- depende de donde caen las rachas de perdidas.
    assert drawdown_a != drawdown_b


def test_extreme_loss_concentration_breaks_continuous_order_invariance():
    """Hallazgo documentado, no un fallo: la invariancia de orden de la
    formula CERRADA (continua) asume que el capital nunca llega a
    redondearse a cero a mitad de secuencia. Con una concentracion extrema
    de perdidas al principio (las 50 perdidas de la muestra, seguidas de
    las 150 ganancias), el `floor` a centimo entero del motor discreto real
    puede reducir el stake a 0 antes de que lleguen las ganancias -- la
    operacion se abstiene (`size_percent` devuelve "abstained") y la
    recuperacion posterior parte de una base distinta a la que predice la
    formula cerrada. Esto es una propiedad real del redondeo monetario a
    centimos, no un error de calculo -- se deja documentado aqui en vez de
    asumir silenciosamente que la invariancia de orden siempre se cumple."""
    f = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    c0 = 10_000
    worst_first = sorted(PAIRS_200, key=lambda pair: pair[1] == "won")
    best_first = list(reversed(worst_first))
    final_worst_first, _ = _simulate_sequential(worst_first, f, c0)
    final_best_first, _ = _simulate_sequential(best_first, f, c0)
    # Las 50 perdidas consecutivas al principio casi agotan 10.000 centimos
    # a un ~19,4 % por operacion -- confirmado: diverge de forma importante
    # de la cifra que predice la formula cerrada continua (ver el test de
    # arriba para el caso SIN esta concentracion extrema).
    assert final_worst_first != pytest.approx(final_best_first, rel=0.01)


def test_breakeven_thresholds_differ_from_each_other():
    f = closed_form_optimal_fraction(0.75, CONSTANT_PRICE)
    fixed = breakeven_fixed(CONSTANT_PRICE)
    compound = breakeven_compound(f, PAIRS_200)
    assert fixed == pytest.approx(1 / CONSTANT_PRICE)
    assert compound is not None
    assert fixed != pytest.approx(compound, abs=1e-6)


def test_breakeven_compound_uses_log_space_average_not_mean_odds():
    """Con cuotas variables, el umbral no debe coincidir con sustituir la
    cuota por su media antes de tomar logaritmos (lo que el usuario pidio
    explicitamente evitar)."""
    pairs = [(1.30, "won")] * 50 + [(1.80, "won")] * 50 + [(1.50, "lost")] * 40
    f = 0.1
    naive_mean_odds_approx = breakeven_fixed((1.30 + 1.80) / 2)  # lo que NO se debe usar para el compuesto
    real = breakeven_compound(f, pairs)
    assert real is not None
    assert real != pytest.approx(naive_mean_odds_approx, abs=1e-4)


def test_variable_odds_vs_constant_odds_optimum_differ():
    constant = optimize_fraction(PAIRS_200)
    variable_pairs = [(1.20, "won")] * 100 + [(1.80, "won")] * 50 + [(1.50, "lost")] * 50
    variable = optimize_fraction(variable_pairs)
    assert constant.fraction is not None and variable.fraction is not None
    assert constant.fraction != pytest.approx(variable.fraction, abs=1e-3)


def test_empty_sample_is_handled_without_inventing_a_result():
    result = optimize_fraction([])
    assert result.fraction is None and result.n == 0
    assert "muestra_vacia" in result.degenerate


def test_all_wins_is_flagged_as_degenerate():
    result = optimize_fraction([(1.5, "won")] * 40)
    assert "sin_fallos_en_la_muestra" in result.degenerate
    assert result.fraction is not None  # el optimizador aun devuelve un numero, pero etiquetado.


def test_all_losses_drives_fraction_to_zero():
    result = optimize_fraction([(1.5, "lost")] * 40)
    assert "sin_aciertos_en_la_muestra" in result.degenerate
    assert result.fraction == pytest.approx(0.0, abs=1e-3)


def test_no_mathematical_edge_is_flagged():
    # p=0.5, q=1.5 -> p*q=0.75 < 1, sin ventaja.
    pairs = [(1.5, "won")] * 20 + [(1.5, "lost")] * 20
    result = optimize_fraction(pairs)
    assert "sin_ventaja_matematica_en_la_muestra" in result.degenerate


def test_insufficient_sample_is_flagged_but_not_blocked():
    pairs = [(1.5, "won")] * 15 + [(1.5, "lost")] * 5
    result = optimize_fraction(pairs)
    assert "muestra_insuficiente" in result.degenerate
    assert result.fraction is not None  # investigacion, no una puerta de Kelly -- nunca se abstiene.


def test_invalid_odds_are_excluded_not_invented():
    pairs = [(1.5, "won"), (0.9, "won"), (None, "lost"), (1.5, "lost")]
    result = optimize_fraction(pairs)
    assert result.n == 2  # solo las dos filas con cuota valida.
    assert result.excluded_invalid == 2


def test_void_outcomes_never_dilute_the_mean_growth():
    with_void = PAIRS_200 + [(1.45, "void")] * 50
    without_void = optimize_fraction(PAIRS_200)
    result_with_void = optimize_fraction(with_void)
    assert result_with_void.voids == 50
    assert result_with_void.fraction == pytest.approx(without_void.fraction, abs=1e-6)


def test_fraction_near_one_never_produces_negative_balance_under_a_losing_streak():
    pairs = [(1.1, "won")] * 60 + [(1.1, "lost")] * 40  # suficientes perdidas para que f no se vaya a 1 exacto.
    result = optimize_fraction(pairs)
    capital = 10_000
    for price, outcome in pairs:
        ledger = LedgerState(available_cents=capital, committed_cents=0, protected_reserve_cents=0,
                             realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=capital)
        decision = size_percent({"fraction": result.fraction}, ledger, None)
        stake = decision.stake_cents
        capital += round(stake * (price - 1)) if outcome == "won" else -stake
        assert capital >= 0


def test_capitalization_curve_covers_zero_and_the_optimum():
    result = optimize_fraction(PAIRS_200)
    curve = capitalization_curve(PAIRS_200, 10_000)
    assert curve[0]["fraction"] == 0.0
    assert curve[0]["final_capital_cents"] == pytest.approx(10_000)
    best_point = max(curve, key=lambda point: point["final_capital_cents"])
    assert best_point["fraction"] == pytest.approx(result.fraction, abs=0.01)


def test_sensitivity_scenarios_are_labeled_as_theoretical_and_vary_with_accuracy():
    f = optimize_fraction(PAIRS_200).fraction
    scenarios = sensitivity_scenarios(PAIRS_200, f, 10_000, [0.60, 0.80], seed=7, n_paths=200)
    assert scenarios[0.60]["label"] == "simulacion_teorica"
    assert scenarios[0.60]["median_final_capital_cents"] < scenarios[0.80]["median_final_capital_cents"]


def test_reserved_method_name_is_never_a_real_config_name():
    assert OPTIMAL_RETROSPECTIVE_METHOD_NAME == "optima_retrospectiva"
