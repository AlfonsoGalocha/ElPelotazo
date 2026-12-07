"""Shared allocation of requests competing for one frozen cash balance."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Hashable

from backend.app.services.capital_methods import LedgerState, StakeDecision

VERSION = "capital-batch-v1"


@dataclass(frozen=True)
class Request:
    key: Hashable
    intent: StakeDecision
    minimum_cents: int = 1


def resolve_batch(state: LedgerState, requests, rules=None, *, pending_count=0, daily_stake_cents=0, include_sizing=False):
    rules = rules or {}
    requests = list(requests)
    if len({request.key for request in requests}) != len(requests):
        raise ValueError("Identificadores duplicados en el lote de capital")
    cash = max(0, state.available_cents)
    day_limit = rules.get("max_daily_stake_cents")
    daily = max(0, day_limit - daily_stake_cents) if day_limit is not None else cash
    budget = min(cash, daily)
    fraction = rules.get("max_stake_fraction_per_match")
    individual = int(Decimal(str(fraction)) * cash) if fraction is not None else None
    concurrent = rules.get("max_concurrent_tickets")
    slots = max(0, concurrent - pending_count) if concurrent is not None else len(requests)

    capped = {}
    constraints = {request.key: [] for request in requests}
    for request in requests:
        if request.intent.decision != "selected" or request.intent.stake_cents <= 0:
            continue
        amount = request.intent.stake_cents
        if len(requests) == 1 and amount > cash and request.intent.reason in (
            "importe_fijo", "importe_fijo_con_reserva_protegida", "fase_inicial_capital_base",
        ):
            constraints[request.key].append("efectivo libre insuficiente para el importe fijo")
            continue
        if individual is not None and amount > individual:
            amount = individual
            constraints[request.key].append("límite individual por partido")
        if amount < request.minimum_cents:
            constraints[request.key].append("importe mínimo")
            continue
        capped[request.key] = amount

    # A position limit can separate different requests. Equal requests at the
    # boundary are withheld together: no hidden ranking by fixture identifier.
    remaining = slots
    by_amount = {}
    for key, amount in capped.items():
        by_amount.setdefault(amount, []).append(key)
    for amount in sorted(by_amount, reverse=True):
        keys = by_amount[amount]
        if len(keys) <= remaining:
            remaining -= len(keys)
        else:
            remaining = 0
            for key in keys:
                capped.pop(key)
                constraints[key].append("límite de operaciones simultáneas")

    total = sum(capped.values())
    result = {}
    for request in requests:
        key = request.key
        amount = capped.get(key, 0)
        if amount and total > budget:
            amount = amount * budget // total
            if cash <= daily:
                constraints[key].append("efectivo libre insuficiente para el lote")
            if day_limit is not None and daily <= cash:
                constraints[key].append("límite diario de volumen")
        if amount and amount < request.minimum_cents:
            amount = 0
            constraints[key].append("importe mínimo tras el reparto")
        reason = request.intent.reason if not constraints[key] else (
            "importe_reducido_en_lote" if amount else "sin_asignacion_en_lote")
        if constraints[key] == ["efectivo libre insuficiente para el importe fijo"]:
            reason = "capital_disponible_insuficiente"
        audit = dict(version=VERSION, batch_size=len(requests), equity_cents=state.equity_cents,
                     available_cents=state.available_cents, committed_cents=state.committed_cents,
                     reserve_cents=state.protected_reserve_cents, requested_cents=request.intent.stake_cents,
                     assigned_cents=amount, budget_cents=budget, pending_count=pending_count,
                     settled_count=state.settled_count, rule=request.intent.reason,
                     constraints=constraints[key])
        if include_sizing:
            audit.update(minimum_cents=request.minimum_cents, capped_cents=capped.get(key, 0),
                         proration_factor=min(1., budget / total) if total else 0.)
        result[key] = (StakeDecision("selected" if amount else "abstained", amount, reason), audit)
    return result
