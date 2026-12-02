"""Formulas puras de los 5 metodos de gestion de capital -- sin BD, estilo
`test_strategy_dashboard.py`. Cada metodo recibe un `LedgerState` y una
decision ya congelada (nunca resultados de partidos ni ROI historico)."""

from types import SimpleNamespace

from backend.app.services.capital_methods import (
    LedgerState, size_fixed, size_kelly, size_percent, size_reinvestment, size_reserve,
)


def candidate(probability=0.7, price=1.6):
    return SimpleNamespace(probability=probability, price=price, probability_source="original",
                           age_minutes=0.0, max_age_minutes=360.0, fetched_at=None)


def test_fixed_stakes_the_configured_amount_or_abstains():
    params = {"stake_cents": 1000}
    ledger = LedgerState(available_cents=5000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=5000)
    outcome = size_fixed(params, ledger, candidate())
    assert outcome.decision == "selected" and outcome.stake_cents == 1000

    tight_ledger = LedgerState(available_cents=500, committed_cents=0, protected_reserve_cents=0,
                               realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=500)
    outcome = size_fixed(params, tight_ledger, candidate())
    assert outcome.decision == "abstained" and outcome.reason == "capital_disponible_insuficiente"
    assert outcome.stake_cents == 0


def test_percent_uses_available_capital_not_total():
    params = {"fraction": 0.02, "tier": "media", "stress_test": False}
    ledger = LedgerState(available_cents=10_000, committed_cents=50_000, protected_reserve_cents=5_000,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=65_000)
    outcome = size_percent(params, ledger, candidate())
    # 2% de 10.000 (disponible), nunca de 65.000 (total) -- confirmado con el usuario.
    assert outcome.decision == "selected" and outcome.stake_cents == 200


def test_percent_abstains_when_rounds_to_zero():
    params = {"fraction": 0.001, "tier": "baja", "stress_test": False}
    ledger = LedgerState(available_cents=10, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=10)
    outcome = size_percent(params, ledger, candidate())
    assert outcome.decision == "abstained" and outcome.reason == "stake_resultante_nulo"


def test_reinvestment_draws_from_initial_capital_during_lockup():
    params = {"base_stake_cents": 1000, "lockup_selections": 20, "profit_fraction": 1.0}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000, settled_count=5)
    outcome = size_reinvestment(params, ledger, candidate())
    assert outcome.decision == "selected" and outcome.stake_cents == 1000 and outcome.reason == "fase_inicial_capital_base"


def test_reinvestment_abstains_without_profit_after_lockup():
    params = {"base_stake_cents": 1000, "lockup_selections": 20, "profit_fraction": 1.0}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000, settled_count=20)
    outcome = size_reinvestment(params, ledger, candidate())
    assert outcome.decision == "abstained" and outcome.reason == "sin_beneficios_disponibles_tras_fase_inicial"
    assert outcome.stake_cents == 0


def test_reinvestment_stakes_from_net_realized_profit_after_lockup():
    params = {"base_stake_cents": 1000, "lockup_selections": 20, "profit_fraction": 1.0}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=2500, realized_loss_cents=1000, peak_equity_cents=31_500,
                         settled_count=25)
    outcome = size_reinvestment(params, ledger, candidate())
    # Beneficio neto = 2500-1000 = 1500; tope por base_stake_cents = 1000.
    assert outcome.decision == "selected" and outcome.stake_cents == 1000


def test_reinvestment_never_reads_roi_of_its_own_sample():
    """Regla dura del usuario: nunca ajustar y evaluar con el mismo ROI
    historico simultaneamente -- `LedgerState` no expone ROI/accuracy en
    absoluto, solo contadores de capital, asi que el metodo no puede leerlo
    aunque quisiera."""
    assert not hasattr(LedgerState(0, 0, 0, 0, 0, 0), "roi")
    assert not hasattr(LedgerState(0, 0, 0, 0, 0, 0), "accuracy")


def test_reserve_excludes_the_protected_amount():
    params = {"base_stake_cents": 1000, "reserve_fraction": 0.5}
    # El available_cents ya excluye la reserva al crear el ledger (ver capital_lab.py).
    ledger = LedgerState(available_cents=15_000, committed_cents=0, protected_reserve_cents=15_000,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000)
    outcome = size_reserve(params, ledger, candidate())
    assert outcome.decision == "selected" and outcome.stake_cents == 1000


def test_kelly_abstains_without_enough_sample():
    params = {"kelly_fraction": 0.25, "profile": "prudente", "min_stake_cents": 200,
             "min_confidence": 0.3, "min_sample_n": 30}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000)
    outcome = size_kelly(params, ledger, candidate(), prediction=None,
                         reliability=SimpleNamespace(value=0.7, source_level="competition_market", n_observations=5),
                         decision_at=None)
    assert outcome.decision == "abstained" and outcome.reason == "muestra_insuficiente_para_ventaja_robusta"


def test_kelly_abstains_without_uncertainty_interval():
    params = {"kelly_fraction": 0.25, "profile": "prudente", "min_stake_cents": 200,
             "min_confidence": 0.3, "min_sample_n": 30}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000)
    reliability = SimpleNamespace(value=0.7, source_level="competition_market", n_observations=200)
    # Sin Prediction real (artefacto no encontrado): no hay intervalo -> puerta de confianza.
    outcome = size_kelly(params, ledger, candidate(), prediction=None, reliability=reliability, decision_at=None)
    assert outcome.decision == "abstained" and outcome.reason == "sin_confianza_estadistica"


def test_kelly_stakes_with_real_evidence():
    params = {"kelly_fraction": 0.25, "profile": "prudente", "min_stake_cents": 200,
             "min_confidence": 0.1, "min_sample_n": 30}
    ledger = LedgerState(available_cents=30_000, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000)
    reliability = SimpleNamespace(value=0.75, source_level="competition_market", n_observations=200)
    prediction = SimpleNamespace(uncertainty_low=0.60, uncertainty_high=0.74, model_probability=0.70,
                                 market_probability=0.62, market_probability_source="consensus_no_vig")
    outcome = size_kelly(params, ledger, candidate(probability=0.70, price=1.65), prediction=prediction,
                         reliability=reliability, decision_at=None)
    assert outcome.decision == "selected"
    assert 0 < outcome.stake_cents <= ledger.available_cents


def test_kelly_never_stakes_more_than_available_cash():
    params = {"kelly_fraction": 1.0, "profile": "agresivo_experimental", "min_stake_cents": 0,
             "min_confidence": 0.0, "min_sample_n": 1}
    ledger = LedgerState(available_cents=100, committed_cents=29_900, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=30_000)
    reliability = SimpleNamespace(value=0.9, source_level="competition_market", n_observations=500)
    prediction = SimpleNamespace(uncertainty_low=0.85, uncertainty_high=0.95, model_probability=0.90,
                                 market_probability=0.80, market_probability_source="consensus_no_vig")
    outcome = size_kelly(params, ledger, candidate(probability=0.90, price=2.0), prediction=prediction,
                         reliability=reliability, decision_at=None)
    assert outcome.stake_cents <= 100
