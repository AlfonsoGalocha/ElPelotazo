"""Metodo de capitalizacion "6 %": presupuesto diario conjunto sobre la
banca de referencia (capital inicial + beneficio YA liquidado), nunca sobre
el efectivo disponible -- a diferencia de `capital_methods.size_percent`,
que si resta lo comprometido. Mismo patron que `adaptive_capital.py` (CAI):
una funcion pura que recibe el estado YA resuelto por el llamador (nunca
lee la base de datos ni guarda estado propio entre llamadas).

Reglas (pedido explicito del usuario):
1. Banca de referencia = `ledger.available + ledger.committed + ledger.
   reserve` (== capital inicial + beneficio neto liquidado; nunca se
   descuenta lo comprometido en apuestas pendientes).
2. Se fija al inicio de cada jornada (corte 06:00 Europe/Madrid). Si
   `refresh_on_settle` (por defecto True), cada liquidacion durante el dia
   la actualiza para las selecciones AUN no colocadas; si es False, se
   mantiene congelada hasta el siguiente corte -- el llamador decide cual
   pasar en `bankroll_reference_cents` segun ese flag (este modulo no sabe
   si una liquidacion ya ocurrio, solo recibe el numero final).
3-4. Stake por seleccion = min(6 %, 40 % / N) x banca, donde N = selecciones
   de la jornada ya conocidas (colocadas o abstenidas por presupuesto) mas
   las nuevas del mismo instante -- todas las del mismo instante reciben el
   mismo importe. Nunca se supera el 40 % ya comprometido en la jornada
   (incluyendo lo abierto de jornadas anteriores: `ledger.committed_cents`
   ya es justo esa cifra, al ser un ledger exclusivo de este metodo).
5. Suelo: por debajo del 2 % de la banca, no se apuesta -- nunca un
   residuo.
8. Redondeo a 0,10 EUR; si el redondeo normal rompiera el tope del 40 %, se
   redondea hacia abajo en su lugar (el tope manda sobre el redondeo).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
CUTOFF_HOUR = 6

DEFAULT_FRACTION = 0.06
DEFAULT_DAILY_CAP_FRACTION = 0.40
DEFAULT_MIN_FRACTION = 0.02
DEFAULT_PARAMS = {
    "fraction": DEFAULT_FRACTION, "daily_cap_fraction": DEFAULT_DAILY_CAP_FRACTION,
    "min_fraction": DEFAULT_MIN_FRACTION, "refresh_on_settle": True,
}
SEEDS = [{"method": "six_percent", "name": "seis_por_ciento", "params": dict(DEFAULT_PARAMS)}]


def jornada_date(at: dt.datetime):
    """Jornada (fecha) a la que pertenece `at`: el dia que empieza a las
    06:00 Europe/Madrid. `at` se interpreta como UTC si no lleva zona (igual
    que el resto del motor, que guarda siempre UTC naive)."""
    aware = at if at.tzinfo is not None else at.replace(tzinfo=dt.timezone.utc)
    local = aware.astimezone(MADRID)
    if local.hour < CUTOFF_HOUR:
        local -= dt.timedelta(days=1)
    return local.date()


def jornada_bounds(day):
    """Limites [inicio, fin) de la jornada `day` en UTC naive, para filtrar
    columnas `decision_at`/`settled_at` tal cual se guardan en la base."""
    start_local = dt.datetime.combine(day, dt.time(CUTOFF_HOUR, 0), tzinfo=MADRID)
    end_local = start_local + dt.timedelta(days=1)
    return (start_local.astimezone(dt.timezone.utc).replace(tzinfo=None),
            end_local.astimezone(dt.timezone.utc).replace(tzinfo=None))


def bankroll_reference_cents(ledger):
    """Regla 1: nunca restar `committed_cents` (a diferencia de
    `available_cents`) -- equivale a `equity_cents`, pero se nombra aparte
    porque la regla lo exige explicitamente como concepto propio del
    metodo, no un alias incidental de otro campo."""
    return ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents


def _round_to_10_cents(cents) -> int:
    quantum = (Decimal(repr(cents)) / 10).to_integral_value(rounding=ROUND_HALF_UP)
    return int(quantum) * 10


def _floor_to_10_cents(cents) -> int:
    quantum = (Decimal(repr(cents)) / 10).to_integral_value(rounding=ROUND_FLOOR)
    return int(quantum) * 10


@dataclass(frozen=True)
class SizingResult:
    stake_cents: int
    reason: str  # "porcentaje_diario" | "sin_presupuesto"
    bankroll_reference_cents: int
    n_known: int
    daily_cap_cents: int
    stake_theoretical_cents: int
    committed_before_cents: int

    @property
    def decision(self):
        return "selected" if self.stake_cents else "abstained"

    def audit(self):
        return {
            "bankroll_reference_cents": self.bankroll_reference_cents, "n_today": self.n_known,
            "daily_cap_cents": self.daily_cap_cents, "stake_theoretical_cents": self.stake_theoretical_cents,
            "committed_before_cents": self.committed_before_cents, "stake_cents": self.stake_cents,
            "reason": self.reason,
        }


def size_batch(params, ledger, *, bankroll_reference_cents, known_before, batch_size) -> SizingResult:
    """Importe por seleccion para un lote de `batch_size` selecciones
    conocidas en el MISMO instante (regla 4: todas reciben el mismo
    importe). `known_before` es cuanto ya se conocia de la jornada antes de
    este lote (colocadas o abstenidas por presupuesto, regla 4 parrafo 2);
    `ledger.committed_cents` ya es "lo comprometido en cualquier momento"
    (regla 6), porque cada config de este metodo tiene su propio ledger."""
    fraction = params.get("fraction", DEFAULT_FRACTION)
    daily_cap_fraction = params.get("daily_cap_fraction", DEFAULT_DAILY_CAP_FRACTION)
    floor_fraction = params.get("min_fraction", DEFAULT_MIN_FRACTION)
    n = known_before + batch_size
    daily_cap_cents = daily_cap_fraction * bankroll_reference_cents
    if n <= 0 or batch_size <= 0 or bankroll_reference_cents <= 0:
        return SizingResult(0, "sin_presupuesto", bankroll_reference_cents, n,
                            round(daily_cap_cents), 0, ledger.committed_cents)
    per_selection_cents = min(fraction, daily_cap_fraction / n) * bankroll_reference_cents
    theoretical_cents = _round_to_10_cents(per_selection_cents)
    remaining_budget_cents = max(0.0, min(ledger.available_cents, daily_cap_cents - ledger.committed_cents))
    total_requested_cents = per_selection_cents * batch_size
    scale = min(1.0, remaining_budget_cents / total_requested_cents) if total_requested_cents > 0 else 0.0
    stake_cents = _round_to_10_cents(per_selection_cents * scale)
    if stake_cents * batch_size > remaining_budget_cents:
        # El tope del 40 % manda sobre el redondeo habitual (regla 6 > regla 8).
        stake_cents = _floor_to_10_cents(per_selection_cents * scale)
    floor_cents = floor_fraction * bankroll_reference_cents
    if stake_cents < floor_cents:
        return SizingResult(0, "sin_presupuesto", bankroll_reference_cents, n,
                            round(daily_cap_cents), theoretical_cents, ledger.committed_cents)
    return SizingResult(stake_cents, "porcentaje_diario", bankroll_reference_cents, n,
                        round(daily_cap_cents), theoretical_cents, ledger.committed_cents)
