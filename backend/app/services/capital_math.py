"""Matematicas puras de la Capitalizacion Matematica Optimizada: que fraccion
constante del capital disponible habria maximizado el crecimiento compuesto
sobre una secuencia de (cuota, resultado) ya conocida.

Nunca accede a la base de datos ni genera resultados -- solo opera sobre
pares `(price, outcome)` que el llamante ya extrajo de decisiones congeladas
del Laboratorio de Estrategias (ver `capital_lab.compute_optimal_capitalization`).

Principio rector (pedido explicito del usuario): el optimo es RETROSPECTIVO,
dentro de muestra. Ninguna funcion de este modulo debe presentarse ni
etiquetarse como una prediccion -- quien llama es responsable de mostrar esa
advertencia, pero el propio resultado (`degenerate`, `n`, `p_hat`) siempre
lleva la informacion necesaria para no hacerlo pasar por mas de lo que es.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field

from scipy.optimize import minimize_scalar

MIN_SAMPLE_FOR_RELIABLE_OPTIMUM = 30
DEGENERATE_FRACTION_EPSILON = 0.001
UPPER_BOUND = 0.999


def _valid_pairs(pairs):
    """Filtra cuotas invalidas (<=1) y resultados anulados -- un `void` no
    aporta nada a `log_multiplier` (log(1)=0) pero, si se incluyera, diluiria
    la MEDIA de crecimiento logaritmico como si fuera un resultado neutro
    real, en vez de "esta operacion nunca llego a arriesgarse de verdad"."""
    excluded_invalid = sum(1 for price, outcome in pairs if outcome != "void" and not (price and price > 1))
    voids = sum(1 for _, outcome in pairs if outcome == "void")
    informative = [(price, outcome) for price, outcome in pairs
                   if outcome in ("won", "lost") and price and price > 1]
    return informative, voids, excluded_invalid


def log_multiplier(f: float, price: float, outcome: str) -> float:
    if outcome == "void":
        return 0.0
    if outcome == "lost":
        return math.log(max(1e-12, 1 - f))
    return math.log(max(1e-12, 1 + f * (price - 1)))


def mean_log_growth(f: float, pairs: list[tuple[float, str]]) -> float:
    if not pairs:
        return 0.0
    return statistics.mean(log_multiplier(f, price, outcome) for price, outcome in pairs)


@dataclass
class OptimizationResult:
    fraction: float | None
    n: int
    wins: int
    losses: int
    voids: int
    excluded_invalid: int
    p_hat: float | None
    mean_log_growth: float | None
    degenerate: list[str] = field(default_factory=list)


def optimize_fraction(pairs: list[tuple[float, str]], *, bounds: tuple[float, float] = (0.0, UPPER_BOUND),
                      include_boundaries: bool = True) -> OptimizationResult:
    """Optimizador numerico unidimensional acotado (spec 3): maximiza el
    crecimiento logaritmico medio por operacion -- la media (no la suma) es
    lo que hace comparable el resultado entre muestras de distinto tamano,
    y trabajar en espacio logaritmico es lo que garantiza estabilidad
    numerica con productos largos (spec 3)."""
    informative, voids, excluded_invalid = _valid_pairs(pairs)
    wins = sum(1 for _, outcome in informative if outcome == "won")
    losses = sum(1 for _, outcome in informative if outcome == "lost")
    n = wins + losses
    if n == 0:
        return OptimizationResult(fraction=None, n=0, wins=0, losses=0, voids=voids,
                                  excluded_invalid=excluded_invalid, p_hat=None, mean_log_growth=None,
                                  degenerate=["muestra_vacia"])

    result = minimize_scalar(lambda f: -mean_log_growth(f, informative), bounds=bounds, method="bounded")
    fraction = float(result.x)
    if include_boundaries:
        # The bounded search yields an interior point even for a monotone objective.
        fraction = max((*bounds, fraction), key=lambda f: mean_log_growth(f, informative))
    growth = mean_log_growth(fraction, informative)
    p_hat = wins / n

    degenerate = []
    if losses == 0:
        degenerate.append("sin_fallos_en_la_muestra")
    if wins == 0:
        degenerate.append("sin_aciertos_en_la_muestra")
    if fraction < DEGENERATE_FRACTION_EPSILON:
        degenerate.append("sin_ventaja_matematica_en_la_muestra")
    if n < MIN_SAMPLE_FOR_RELIABLE_OPTIMUM:
        degenerate.append("muestra_insuficiente")

    return OptimizationResult(fraction=fraction, n=n, wins=wins, losses=losses, voids=voids,
                              excluded_invalid=excluded_invalid, p_hat=p_hat, mean_log_growth=growth,
                              degenerate=degenerate)


def closed_form_final_capital(c0_cents: int, f: float, wins: int, losses: int, price: float) -> float:
    """Formula cerrada (spec 2), solo valida bajo cuota constante y
    liquidaciones estrictamente consecutivas -- usada como prueba
    matematica de referencia (tests), nunca como motor de simulacion real
    (ese es siempre `replay_historical`, que respeta cronologia real)."""
    return c0_cents * (1 + f * (price - 1)) ** wins * (1 - f) ** losses


def closed_form_optimal_fraction(p: float, price: float) -> float:
    """f_optimo = (p*q - 1) / (q - 1) -- prueba matematica del enunciado
    (p=0.75, q=1.45 -> ~19.44 %), nunca un porcentaje por defecto real."""
    return (p * price - 1) / (price - 1)


def breakeven_fixed(price_mean: float) -> float:
    """Umbral de equilibrio CONVENCIONAL de importe fijo: p = 1/cuota."""
    return 1 / price_mean if price_mean else None


def breakeven_compound(f: float, pairs: list[tuple[float, str]]) -> float | None:
    """Generalizacion honesta del umbral de crecimiento compuesto (spec 7)
    para cuotas variables: NUNCA sustituye las cuotas por su media antes de
    tomar logaritmos (eso seria "una aproximacion basada en cuota media
    presentada como resultado exacto", que el usuario pidio explicitamente
    no hacer). En su lugar, promedia `ln(1+f*(cuota_i-1))` -- el espacio
    logaritmico en el que ya se optimiza todo el modulo -- sobre las cuotas
    REALMENTE observadas, y resuelve `p` tal que el crecimiento logaritmico
    esperado sea cero bajo la hipotesis de resultados Bernoulli(p) i.i.d.
    independientes de que cuota concreta acompanase a cada operacion.

    Si `f=0` el umbral no esta definido (no hay exposicion que equilibrar).
    """
    if f <= 0:
        return None
    informative, _, _ = _valid_pairs(pairs)
    if not informative:
        return None
    mean_log_win = statistics.mean(math.log(max(1e-12, 1 + f * (price - 1))) for price, _ in informative)
    log_loss = math.log(max(1e-12, 1 - f))
    denominator = mean_log_win - log_loss
    if denominator == 0:
        return None
    return -log_loss / denominator


def capitalization_curve(pairs: list[tuple[float, str]], c0_cents: int, *, grid: int = 200,
                         f_max: float = 0.95) -> list[dict]:
    """Curva matematica (spec 8): eje X = fraccion, eje Y = capital final
    retrospectivo, siempre calculada en espacio logaritmico para evitar
    desbordes con muestras largas."""
    informative, _, _ = _valid_pairs(pairs)
    points = []
    for i in range(grid + 1):
        f = f_max * i / grid
        total_log_growth = sum(log_multiplier(f, price, outcome) for price, outcome in informative)
        final_cents = c0_cents * math.exp(total_log_growth)
        points.append({"fraction": f, "final_capital_cents": final_cents})
    return points


def sensitivity_scenarios(pairs: list[tuple[float, str]], f: float, c0_cents: int, hypothetical_rates: list[float],
                          *, seed: int = 7, n_paths: int = 2000) -> dict:
    """Analisis de sensibilidad (spec 9): que pasaria con ESTE `f` (ya
    fijado, nunca reoptimizado por escenario) si el acierto real fuera
    distinto del historico. Preserva el orden y las cuotas reales de la
    muestra -- solo se redibuja el resultado (gana/pierde) de cada posicion,
    Bernoulli(p) i.i.d., para que la caida maxima y la racha de fallos
    tengan sentido real (dependen del orden)."""
    informative, _, _ = _valid_pairs(pairs)
    rng = random.Random(seed)
    scenarios = {}
    for p in hypothetical_rates:
        finals, profits, growths, drawdowns, min_capitals, worst_streaks, volumes, max_committed = (
            [], [], [], [], [], [], [], [],
        )
        for _ in range(n_paths):
            capital = c0_cents
            peak = capital
            min_capital = capital
            max_dd = 0
            streak = best_streak = 0
            volume = 0
            for price, _ in informative:
                stake = math.floor(f * capital)
                volume += stake
                won = rng.random() < p
                capital += round(stake * (price - 1)) if won else -stake
                streak = 0 if won else streak + 1
                best_streak = max(best_streak, streak)
                peak = max(peak, capital)
                min_capital = min(min_capital, capital)
                max_dd = max(max_dd, peak - capital)
            finals.append(capital)
            profits.append(capital - c0_cents)
            growths.append((capital - c0_cents) / c0_cents if c0_cents else 0.0)
            drawdowns.append(max_dd)
            min_capitals.append(min_capital)
            worst_streaks.append(best_streak)
            volumes.append(volume)
            max_committed.append(math.floor(f * c0_cents))  # exposicion de una sola operacion, referencia simple.
        scenarios[p] = {
            "label": "simulacion_teorica", "hypothetical_accuracy": p,
            "median_final_capital_cents": statistics.median(finals),
            "median_profit_cents": statistics.median(profits),
            "median_growth_pct": statistics.median(growths),
            "median_max_drawdown_cents": statistics.median(drawdowns),
            "median_min_capital_cents": statistics.median(min_capitals),
            "median_worst_losing_streak": statistics.median(worst_streaks),
            "median_volume_cents": statistics.median(volumes),
            "median_single_bet_commitment_cents": statistics.median(max_committed),
        }
    return scenarios
