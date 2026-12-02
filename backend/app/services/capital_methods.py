"""Formulas puras de los 5 metodos de gestion de capital del Laboratorio de
Capital. Ninguna funcion de este modulo accede a la base de datos ni lee
resultados de partidos -- solo reciben el estado actual de un `LedgerState`
(efectivo disponible/comprometido/reserva/beneficios realizados) y los datos
de la decision YA congelada por una de las 8 estrategias (probabilidad,
cuota), y devuelven cuanto arriesgar o por que se abstienen.

Regla dura (pedido explicito del usuario, parrafo Kelly): ninguna de estas
funciones lee `economics()`/resultados de tickets antes de dimensionar un
stake -- harian trampa ajustando el metodo con el mismo ROI que luego se
reporta. Los unicos insumos son la decision congelada y el estado del ledger.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

from backend.app.services.bot_capital import drawdown_multiplier, effective_probability, kelly_fraction, statistical_confidence


class StakeDecision(NamedTuple):
    decision: str  # "selected" | "abstained"
    stake_cents: int
    reason: str


@dataclass(frozen=True)
class LedgerState:
    """Snapshot minimo de un `CapitalLabLedger` necesario para dimensionar un stake."""

    available_cents: int
    committed_cents: int
    protected_reserve_cents: int
    realized_profit_cents: int
    realized_loss_cents: int
    peak_equity_cents: int
    settled_count: int = 0  # tickets ya liquidados de este ledger -- usado por reinversion.

    @property
    def equity_cents(self) -> int:
        return self.available_cents + self.committed_cents + self.protected_reserve_cents


def _floor_cents(value: float) -> int:
    return max(0, int(math.floor(value)))


def size_fixed(params: dict, ledger: LedgerState, candidate) -> StakeDecision:
    stake = params["stake_cents"]
    if ledger.available_cents < stake:
        return StakeDecision("abstained", 0, "capital_disponible_insuficiente")
    return StakeDecision("selected", stake, "importe_fijo")


def size_percent(params: dict, ledger: LedgerState, candidate) -> StakeDecision:
    # Base = capital DISPONIBLE (confirmado con el usuario), nunca el capital
    # total -- excluye explicitamente lo comprometido y la reserva protegida.
    stake = _floor_cents(params["fraction"] * ledger.available_cents)
    if stake <= 0:
        return StakeDecision("abstained", 0, "stake_resultante_nulo")
    if stake > ledger.available_cents:
        return StakeDecision("abstained", 0, "capital_disponible_insuficiente")
    return StakeDecision("selected", stake, "porcentaje_fijo")


def size_reinvestment(params: dict, ledger: LedgerState, candidate) -> StakeDecision:
    base_stake = params["base_stake_cents"]
    lockup = params["lockup_selections"]
    if ledger.settled_count < lockup:
        if ledger.available_cents < base_stake:
            return StakeDecision("abstained", 0, "capital_disponible_insuficiente")
        return StakeDecision("selected", base_stake, "fase_inicial_capital_base")
    net_realized = ledger.realized_profit_cents - ledger.realized_loss_cents
    if net_realized <= 0:
        return StakeDecision("abstained", 0, "sin_beneficios_disponibles_tras_fase_inicial")
    stake = min(base_stake, _floor_cents(params["profit_fraction"] * net_realized), ledger.available_cents)
    if stake <= 0:
        return StakeDecision("abstained", 0, "capital_disponible_insuficiente")
    return StakeDecision("selected", stake, "reinversion_de_beneficios")


def size_reserve(params: dict, ledger: LedgerState, candidate) -> StakeDecision:
    # La reserva ya se excluyo de `available_cents` al crear el ledger
    # (`protected_reserve_cents` se fija una vez y nunca se gasta) -- aqui
    # solo queda dimensionar sobre lo disponible, igual que el metodo fijo.
    stake = params["base_stake_cents"]
    if ledger.available_cents < stake:
        return StakeDecision("abstained", 0, "capital_disponible_insuficiente")
    return StakeDecision("selected", stake, "importe_fijo_con_reserva_protegida")


def size_kelly(params: dict, ledger: LedgerState, candidate, *, prediction=None, reliability=None, decision_at=None) -> StakeDecision:
    """Kelly fraccionado, reutilizando `bot_capital.py` sin reimplementar nada.

    `prediction`/`reliability` son adaptadores de solo lectura construidos
    por el orquestador (`capital_lab.py`) a partir de la `Prediction`
    original (si aun existe) y de `evaluation_service.
    market_track_records_with_provenance` -- nunca se inventan si faltan:
    su ausencia hace que las puertas de `statistical_confidence` se activen
    y el metodo se abstenga, nunca que se calcule con datos ficticios.
    """
    n_obs = reliability.n_observations if reliability is not None else 0
    if n_obs < params.get("min_sample_n", 0):
        return StakeDecision("abstained", 0, "muestra_insuficiente_para_ventaja_robusta")

    from types import SimpleNamespace

    item = SimpleNamespace(
        probability=candidate.probability, probability_source=candidate.probability_source,
        age_minutes=candidate.age_minutes, max_age_minutes=candidate.max_age_minutes,
        quote=SimpleNamespace(price=candidate.price, fetched_at=candidate.fetched_at),
    )
    pred = prediction or SimpleNamespace(
        uncertainty_low=None, uncertainty_high=None, model_probability=candidate.probability,
        market_probability=None, market_probability_source=None,
    )
    confidence = statistical_confidence(pred, item, reliability, now=decision_at)
    if confidence["gates"] or confidence["score"] < params.get("min_confidence", 0):
        return StakeDecision("abstained", 0, "sin_confianza_estadistica")

    p_eff = effective_probability(candidate.probability, pred.uncertainty_low, candidate.price, confidence["score"])
    if p_eff is None or p_eff * candidate.price <= 1:
        return StakeDecision("abstained", 0, "sin_ventaja_tras_confianza")

    f = kelly_fraction(p_eff, candidate.price) * params["kelly_fraction"]
    f *= drawdown_multiplier(ledger.equity_cents, ledger.peak_equity_cents)
    stake = min(_floor_cents(f * ledger.equity_cents), ledger.available_cents)
    if stake < params.get("min_stake_cents", 0):
        return StakeDecision("abstained", 0, "stake_inferior_al_minimo")
    return StakeDecision("selected", stake, "kelly_fraccionado")


METHOD_SIZERS = {
    "fixed": size_fixed,
    "percent": size_percent,
    "reinvestment": size_reinvestment,
    "reserve": size_reserve,
    "kelly": size_kelly,
    # Capitalizacion Matematica Optimizada (capital_math.py calcula la
    # fraccion; una vez fijada, dimensionar la apuesta es exactamente el
    # metodo B -- alias directo, cero logica nueva.
    "optimal_fraction": size_percent,
}


# Configuraciones de referencia (spec 4): 8 configuraciones fijas, una semilla
# por metodo (varias para porcentaje/Kelly porque el spec pide explicitamente
# comparar variantes). `is_stress_test=True` marca las que el spec pide
# identificar como pruebas de estres, nunca como recomendacion.
REFERENCE_METHOD_SEEDS = [
    {"method": "fixed", "name": "fijo_10", "params": {"stake_cents": 1000}},
    {"method": "percent", "name": "pct_baja_1", "params": {"fraction": 0.01, "tier": "baja", "stress_test": False}},
    {"method": "percent", "name": "pct_media_2", "params": {"fraction": 0.02, "tier": "media", "stress_test": False}},
    {"method": "percent", "name": "pct_alta_5", "params": {"fraction": 0.05, "tier": "alta", "stress_test": True},
     "is_stress_test": True},
    {"method": "reinvestment", "name": "reinversion_estandar",
     "params": {"base_stake_cents": 1000, "lockup_selections": 20, "profit_fraction": 1.0}},
    {"method": "reserve", "name": "reserva_50",
     "params": {"base_stake_cents": 1000, "reserve_fraction": 0.5}},
    {"method": "kelly", "name": "kelly_prudente",
     "params": {"kelly_fraction": 0.25, "profile": "prudente", "min_stake_cents": 200,
                "min_confidence": 0.3, "min_sample_n": 30}},
    {"method": "kelly", "name": "kelly_moderado",
     "params": {"kelly_fraction": 0.35, "profile": "moderado", "min_stake_cents": 200,
                "min_confidence": 0.3, "min_sample_n": 30}},
]
