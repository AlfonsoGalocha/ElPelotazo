"""Centro de Bots: Evolucion de variantes experimentales (Fase 5, seccion 7).

Principio rector: nunca busqueda combinatoria, nunca edicion retroactiva de
un bot existente. Este modulo solo propone -- un unico parametro por
propuesta, siempre congelando la evidencia del padre EN ESE INSTANTE
(`data_snapshot`), nunca recalculada despues. Aprobar una propuesta crea un
`Bot` HIJO real (`bot_center_engine.duplicate_bot(..., overrides=...)`),
jamas muta la configuracion del padre.

Las 3 heuristicas de abajo son exactamente 3 de los 5 ejemplos explicitos
del encargo (metodos adaptativos de capital, limites de exposicion,
configuraciones de reserva) -- deliberadamente no se implementa una
busqueda generica de hipotesis para evitar sobreajuste (regla explicita del
encargo: "evitar busquedas combinatorias ilimitadas y sobreajuste").
"""

from __future__ import annotations

import datetime as dt

from backend.app.db.models.bot_center import Bot, BotConfig, EvolutionProposal
from backend.app.services.bot_center_engine import BotCenterError, duplicate_bot, start_bot
from backend.app.services.bot_center_supervisor import latest_states

EVOLVABLE_STATES = ("elite", "candidato_elite")
MIN_DRAWDOWN_RATIO_FOR_EXPOSURE_LIMIT = 0.15
MIN_DRAWDOWN_RATIO_FOR_PRUDENT_CAI = 0.30
DEFAULT_RESERVE_FRACTION = 0.3
DEFAULT_EXPOSURE_FRACTION = 0.05


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _heuristic_exposure_limit(config, payload):
    """Spec 7, ejemplo "evaluar diferentes limites de exposicion"."""
    if config.exposure_rules:
        return None
    drawdown_ratio = payload.get("drawdown_ratio")
    if drawdown_ratio is None or drawdown_ratio < MIN_DRAWDOWN_RATIO_FOR_EXPOSURE_LIMIT:
        return None
    diff = {"exposure_rules": {"max_stake_fraction_per_match": DEFAULT_EXPOSURE_FRACTION}}
    justification = (
        f"El bot opera sin limite de exposicion por partido y muestra un drawdown de {drawdown_ratio:.0%} "
        f"sobre su capital inicial (n={payload.get('n')} resultados liquidados). Hipotesis: limitar la "
        f"exposicion por partido al {DEFAULT_EXPOSURE_FRACTION:.0%} del capital disponible puede reducir el "
        "drawdown sin alterar la seleccion de la estrategia."
    )
    return diff, justification


def _heuristic_cai_profile(config, payload):
    """Spec 7, ejemplo "comparar diferentes metodos adaptativos de capital" /
    "investigar sensibilidad a la fiabilidad estadistica"."""
    if config.capital_method != "cai":
        return None
    profile = (config.capital_method_params or {}).get("profile")
    if profile is None or profile <= 0:
        return None
    if not (payload.get("isolated_dependency") or (payload.get("drawdown_ratio") or 0) >= MIN_DRAWDOWN_RATIO_FOR_PRUDENT_CAI):
        return None
    diff = {"capital_method_params": {**config.capital_method_params, "profile": profile - 1}}
    signal = "dependencia de un resultado aislado" if payload.get("isolated_dependency") else "drawdown elevado"
    justification = (
        f"Perfil CAI actual ({profile}) con {signal} (n={payload.get('n')}). Hipotesis: el perfil CAI "
        "inmediatamente mas prudente puede sostener la misma ventaja estadistica con menor riesgo de cola."
    )
    return diff, justification


def _heuristic_reserve(config, payload):
    """Spec 7, ejemplo "evaluar configuraciones de reserva"."""
    if config.capital_method not in ("fixed", "percent"):
        return None
    params = config.capital_method_params or {}
    base_stake = params.get("stake_cents") or round(params.get("fraction", 0) * config.initial_capital_cents)
    if not base_stake:
        return None
    diff = {
        "capital_method": "reserve",
        "capital_method_params": {"base_stake_cents": base_stake, "reserve_fraction": DEFAULT_RESERVE_FRACTION},
    }
    justification = (
        f"El bot usa '{config.capital_method}' sin reserva protegida (n={payload.get('n')}, "
        f"ROI {payload.get('roi')}). Hipotesis: reservar un {DEFAULT_RESERVE_FRACTION:.0%} del capital inicial "
        "puede sostener el mismo stake base con menor riesgo de ruina en una racha adversa."
    )
    return diff, justification


HEURISTICS = (_heuristic_exposure_limit, _heuristic_cai_profile, _heuristic_reserve)


def _config_snapshot(config):
    return {
        "strategy": config.strategy, "band": config.band, "capital_method": config.capital_method,
        "capital_method_params": config.capital_method_params, "market_scope": config.market_scope,
        "exposure_rules": config.exposure_rules, "initial_capital_cents": config.initial_capital_cents,
    }


def propose_evolution_variants(db, *, now=None):
    """Como mucho UNA propuesta nueva por bot padre en esta pasada (la
    primera heuristica aplicable), y nunca si ya hay una propuesta
    `proposed` sin revisar para ese padre -- evita ruido y sobreajuste."""
    now = _now(now)
    _, rows = latest_states(db, states=list(EVOLVABLE_STATES), page=1, page_size=100_000)
    open_parents = {
        parent_id for parent_id, in db.query(EvolutionProposal.parent_bot_id)
        .filter(EvolutionProposal.status == "proposed")
    }
    created = []
    for report, bot, config in rows:
        if bot.id in open_parents:
            continue
        for heuristic in HEURISTICS:
            result = heuristic(config, report.payload)
            if result is None:
                continue
            diff, justification = result
            proposal = EvolutionProposal(
                parent_bot_id=bot.id, proposed_at=now, parameter_diff=diff, justification=justification,
                data_snapshot={"supervisor": report.payload, "config": _config_snapshot(config)},
                status="proposed", supervisor_report_id=report.id,
            )
            db.add(proposal)
            created.append(proposal)
            open_parents.add(bot.id)
            break
    db.flush()
    return created


def approve_evolution_proposal(db, proposal_id, *, reviewed_by, review_note=None, now=None):
    """Crea el hijo real (congelado, version 1, generacion+1, nunca muta al
    padre) y lo activa -- activar no es promocionar: la evidencia nueva
    que decide si llega a campeon la aporta `bot_center_champion.py`."""
    now = _now(now)
    proposal = db.get(EvolutionProposal, proposal_id)
    if proposal is None:
        raise BotCenterError(f"propuesta {proposal_id} no existe")
    if proposal.status != "proposed":
        raise BotCenterError(f"la propuesta {proposal_id} ya esta en estado '{proposal.status}', no se puede aprobar")
    parent = db.get(Bot, proposal.parent_bot_id)
    parent_config = db.get(BotConfig, parent.current_config_id)
    child, child_config, _ledger = duplicate_bot(
        db, proposal.parent_bot_id,
        name=f"{parent_config.name} · evolución g{parent_config.generation + 1}",
        carry_lineage=True, overrides=proposal.parameter_diff, now=now,
    )
    start_bot(db, child.id, now=now)
    proposal.status = "approved"
    proposal.reviewed_at = now
    proposal.reviewed_by = reviewed_by
    proposal.review_note = review_note
    proposal.child_bot_id = child.id
    db.flush()
    return child, proposal


def reject_evolution_proposal(db, proposal_id, *, reviewed_by, review_note, now=None):
    now = _now(now)
    proposal = db.get(EvolutionProposal, proposal_id)
    if proposal is None:
        raise BotCenterError(f"propuesta {proposal_id} no existe")
    if proposal.status != "proposed":
        raise BotCenterError(f"la propuesta {proposal_id} ya esta en estado '{proposal.status}', no se puede rechazar")
    proposal.status = "rejected"
    proposal.reviewed_at = now
    proposal.reviewed_by = reviewed_by
    proposal.review_note = review_note
    db.flush()
    return proposal


def bot_lineage(db, bot_id):
    """Cadena de ancestros (`parent_bot_id`) hacia arriba -- genealogia
    simple, nunca inventa relaciones no registradas en `BotConfig`."""
    chain = []
    current_id = bot_id
    seen = set()
    while current_id is not None and current_id not in seen:
        seen.add(current_id)
        bot = db.get(Bot, current_id)
        if bot is None:
            break
        config = db.get(BotConfig, bot.current_config_id)
        chain.append({"bot_id": bot.id, "name": config.name, "generation": config.generation,
                     "parent_bot_id": config.parent_bot_id})
        current_id = config.parent_bot_id
    return chain
