"""Centro de Bots: bootstrap por jornadas reales (Fase 6, Parte 3).

Remuestrea con reemplazo el ORDEN de las jornadas REALES ya liquidadas de
un bot (nunca inventa un resultado de partido que no este en los datos:
cada "camino" es una permutacion con reemplazo de que JORNADA aparece en
que posicion, nunca de lo que paso dentro de ella) y vuelve a ejecutar,
para cada camino, el mismo `capital_methods.build_stake_decision` +
`bot_center_engine._apply_exposure_rules` que usa produccion -- caja
negra, nunca reimplementados.

Limite honesto confirmado con el usuario (2026-12-04): "kelly" (y "cai",
mismo motivo) dependen de un historial de mercado que se calcula EN VIVO
contra la cronologia REAL en el momento de decidir, nunca se congela --
re-derivarlo para una cronologia hipotetica que nunca ocurrio excede esta
fase. Esos bots aparecen en el ranking real (Parte 2) pero
`is_bootstrap_applicable` es `False` para ellos: nunca se les asigna un
numero aproximado.

Por el mismo motivo (nunca reimplementar el sizing), el camino NO se
vectoriza con NumPy mas alla de generar los indices de jornada
remuestreados (eso si es puro ruido, comun a toda la categoria) -- cada
paso de cada camino es una llamada Python real a la funcion de
produccion. Pensado para ejecutarse como job nocturno (Parte 5), nunca en
la peticion HTTP.
"""

from __future__ import annotations

import hashlib
import statistics
from collections import defaultdict
from dataclasses import replace

import numpy as np

from backend.app.services import adaptive_capital as cai
from backend.app.services.bot_center_capital_metrics import jornada_blocks
from backend.app.services.bot_center_engine import _apply_exposure_rules
from backend.app.services.capital_methods import LedgerState, METHOD_SIZERS, build_stake_decision

# "kelly"/"cai" excluidos -- ver docstring. El resto de `METHOD_SIZERS`
# (fija, porcentaje, reinversion, con reserva, fraccion optima) dependen
# solo del `LedgerState` + la probabilidad/cuota ya congelada: replayables
# de forma exacta.
REPLAYABLE_METHODS = frozenset(METHOD_SIZERS) - {"kelly"}
DEFAULT_PATHS = 5000
DEFAULT_SEED = 20261204
RUIN_FRACTION = 0.10
HEAVY_DRAWDOWN_FRACTION = 0.50
INCONCLUSIVE_LOW, INCONCLUSIVE_HIGH = 0.25, 0.75


def is_bootstrap_applicable(capital_method):
    return capital_method in REPLAYABLE_METHODS


def category_seed(category, *, global_seed=DEFAULT_SEED):
    """Semilla determinista por categoria derivada de una semilla global
    (configurable) -- reproducible, pero nunca identica entre categorias
    distintas."""
    digest = hashlib.sha256(f"{global_seed}:{category}".encode()).hexdigest()
    return int(digest[:16], 16)


def resample_paths(n_jornadas, *, n_paths=DEFAULT_PATHS, seed):
    """`n_paths` secuencias de indices de jornada (0..n_jornadas-1) con
    reemplazo, misma longitud que la muestra real. Nunca aleatoriedad sin
    semilla: reproducible con la misma `seed`."""
    if n_jornadas == 0:
        return np.empty((n_paths, 0), dtype=np.int64)
    return np.random.default_rng(seed).integers(0, n_jornadas, size=(n_paths, n_jornadas))


def _stress(blocks, *, drop_fraction, seed):
    """Modo estres (desactivado por defecto, parametro explicito): elimina
    aleatoriamente un `drop_fraction` de los ACIERTOS reales (los convierte
    en perdida de la misma apuesta) antes de remuestrear. Nunca se activa
    solo; el llamador debe marcar el resultado como hipotetico."""
    rng = np.random.default_rng(seed)
    dropped = []
    for block in blocks:
        new_block = []
        for obs in block:
            if obs.won and rng.random() < drop_fraction:
                new_block.append(replace(obs, won=False, profit=-obs.stake))
            else:
                new_block.append(obs)
        dropped.append(new_block)
    return dropped


def replay_path(blocks, day_indices, *, method, params, exposure_rules, initial_capital_cents):
    """Re-ejecuta `build_stake_decision` + `_apply_exposure_rules` (caja
    negra, produccion real) sobre el orden de jornadas de `day_indices`.
    Cada jornada se trata como unidad atomica de colocacion+liquidacion
    (todas sus apuestas se colocan primero, con las reglas de exposicion
    aplicadas en el orden real dentro del dia, y se liquidan todas al
    cierre de esa misma jornada -- limite honesto: no modela liquidaciones
    que caen en un dia de calendario distinto al de colocacion)."""
    ledger = LedgerState(available_cents=initial_capital_cents, committed_cents=0, protected_reserve_cents=0,
                         realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=initial_capital_cents,
                         settled_count=0, initial_capital_cents=initial_capital_cents)
    peak = initial_capital_cents
    max_drawdown_cents = 0
    for day_index in day_indices:
        placed = []
        pending_count, daily_stake_cents = 0, 0
        for obs in blocks[day_index]:
            payload = {"probability": obs.opportunity.probability, "price": obs.opportunity.price, "fetched_at": None}
            outcome = build_stake_decision(method, params, ledger, payload)
            outcome = _apply_exposure_rules(outcome, exposure_rules, available_cents=ledger.available_cents,
                                            pending_count=pending_count, daily_stake_cents=daily_stake_cents)
            if outcome.decision == "selected" and outcome.stake_cents > 0:
                stake = outcome.stake_cents
                ledger = replace(ledger, available_cents=ledger.available_cents - stake,
                                 committed_cents=ledger.committed_cents + stake)
                pending_count += 1
                daily_stake_cents += stake
                placed.append((stake, obs.won, obs.opportunity.price))
        for stake, won, price in placed:
            profit = cai.winning_profit(stake, price) if won else -stake
            ledger = replace(
                ledger, committed_cents=ledger.committed_cents - stake,
                available_cents=ledger.available_cents + stake + profit,
                realized_profit_cents=ledger.realized_profit_cents + max(0, profit),
                realized_loss_cents=ledger.realized_loss_cents + max(0, -profit),
                settled_count=ledger.settled_count + 1,
            )
        equity = ledger.equity_cents
        peak = max(peak, equity)
        max_drawdown_cents = max(max_drawdown_cents, peak - equity)
    return {"final_equity_cents": ledger.equity_cents, "max_drawdown_cents": max_drawdown_cents}


def bootstrap_bot(observations, *, method, params, exposure_rules, initial_capital_cents, seed,
                  n_paths=DEFAULT_PATHS, cutoff_hours=None, stress_drop_fraction=0.0):
    """Bootstrap de un bot sobre su propio historial liquidado real.
    Devuelve los caminos crudos (banca final/drawdown por camino) y el
    resumen agregado de la Parte 3 -- nunca aplicable si el metodo no es
    replayable (ver `is_bootstrap_applicable`)."""
    if not is_bootstrap_applicable(method):
        return {"applicable": False, "reason": "metodo_no_replayable_sin_aproximar"}
    kwargs = {} if cutoff_hours is None else {"cutoff_hours": cutoff_hours}
    blocks = jornada_blocks(observations, **kwargs)
    hypothetical = stress_drop_fraction > 0
    if hypothetical:
        blocks = _stress(blocks, drop_fraction=stress_drop_fraction, seed=seed)
    n_jornadas = len(blocks)
    paths = resample_paths(n_jornadas, n_paths=n_paths, seed=seed)
    results = [replay_path(blocks, path, method=method, params=params, exposure_rules=exposure_rules,
                           initial_capital_cents=initial_capital_cents) for path in paths]
    finals = [row["final_equity_cents"] for row in results]
    drawdowns = [row["max_drawdown_cents"] for row in results]
    summary = {
        "applicable": True, "hypothetical": hypothetical, "n_jornadas_reales": n_jornadas, "n_paths": len(results),
        "median_final_capital_cents": statistics.median(finals) if finals else None,
        "p5_final_capital_cents": _percentile(finals, 5), "p95_final_capital_cents": _percentile(finals, 95),
        "p_heavy_drawdown": (sum(d > HEAVY_DRAWDOWN_FRACTION * initial_capital_cents for d in drawdowns) / len(drawdowns)
                            if drawdowns else None),
        "p_ruin": (sum(f < RUIN_FRACTION * initial_capital_cents for f in finals) / len(finals) if finals else None),
    }
    return {**summary, "paths": {"final_equity_cents": finals, "max_drawdown_cents": drawdowns}}


def _percentile(values, pct):
    if not values:
        return None
    return float(np.percentile(np.asarray(values, dtype=float), pct))


def pairwise_probability(paths_a, paths_b):
    """P(A termina por encima de B), usando la MISMA secuencia remuestreada
    para ambos (misma longitud y misma semilla de categoria -- exige que
    ambos bots se hayan bootstrapeado con exactamente el mismo numero de
    caminos sobre el mismo numero de jornadas; si no, no son comparables
    de forma pareada y se devuelve `None` en vez de aproximar)."""
    finals_a, finals_b = paths_a["final_equity_cents"], paths_b["final_equity_cents"]
    if len(finals_a) != len(finals_b) or not finals_a:
        return None
    wins = sum(a > b for a, b in zip(finals_a, finals_b))
    return wins / len(finals_a)


def inconclusive(p_a_over_b):
    return p_a_over_b is not None and INCONCLUSIVE_LOW <= p_a_over_b <= INCONCLUSIVE_HIGH


def bootstrap_group(bots, *, category, method, initial_capitals, exposure_rules_by_bot, params_by_bot,
                    n_paths=DEFAULT_PATHS, cutoff_hours=None, global_seed=DEFAULT_SEED):
    """Bootstrapea TODOS los bots de una categoria+metodo+tramo con la
    MISMA secuencia remuestreada (seccion 3: "comparacion pareada real")
    -- solo se garantiza una secuencia idéntica entre bots con el MISMO
    numero de jornadas reales liquidadas; bots con historiales de
    longitud distinta se bootstrapean igual (su propio numero de
    jornadas), pero quedan fuera de la comparacion pareada exacta con
    ellos (`pairwise_probability` devuelve `None` en ese caso, nunca una
    aproximacion).

    `bots`: `{bot_id: observations}` (liquidaciones reales de cada bot,
    via `bot_center_arena.settled_observations_for_bots`)."""
    seed = category_seed(f"{category}:{method}")
    results = {}
    for bot_id, observations in bots.items():
        results[bot_id] = bootstrap_bot(
            observations, method=method, params=params_by_bot[bot_id], exposure_rules=exposure_rules_by_bot.get(bot_id),
            initial_capital_cents=initial_capitals[bot_id], seed=seed, n_paths=n_paths, cutoff_hours=cutoff_hours,
        )
    pairwise = {}
    bot_ids = sorted(bot_id for bot_id, result in results.items() if result.get("applicable"))
    for i, bot_a in enumerate(bot_ids):
        for bot_b in bot_ids[i + 1:]:
            p = pairwise_probability(results[bot_a]["paths"], results[bot_b]["paths"])
            pairwise[(bot_a, bot_b)] = {"p_a_over_b": p, "inconclusive": inconclusive(p)}
    return {"category": category, "capital_method": method, "seed": seed, "bots": results, "pairwise": pairwise}


CAPITAL_BOOTSTRAP_LOCK_ID = 391780312  # siguiente libre tras 391780300-308/311 ya en uso.


def run_capital_bootstrap(db, *, now=None, n_paths=DEFAULT_PATHS, global_seed=DEFAULT_SEED):
    """Job nocturno (Parte 5): persiste en `SupervisorReport` (reutilizada,
    nunca una tabla nueva) tanto el ranking real por tramo (Parte 2, TODOS
    los metodos, para que las rutas nunca tengan que llamar a
    `rank_capital_methods` en caliente -- ~4.3s sobre los ~2.000 bots del
    catalogo de hoy, solo crecera) como el bootstrap por jornadas (Parte 3,
    solo metodos replayables):
    - `report_type="capital_ranking"`, `scope="bot:<id>"`: metricas reales +
      puesto en su grupo, para CUALQUIER metodo.
    - `report_type="capital_bootstrap"`, `scope="bot:<id>"`: resumen del
      bootstrap (nunca los 5.000 caminos crudos), solo metodos replayables.
    - `report_type="capital_bootstrap_pairwise"`, `scope="category:..."`:
      matriz de comparacion pareada del grupo.
    Nunca se ejecuta en la peticion HTTP -- solo lee liquidaciones reales
    ya existentes."""
    import datetime as dt

    from sqlalchemy import text

    from backend.app.db.models.bot_center import Bot, BotConfig, BotLedger, SupervisorReport
    from backend.app.services.bot_center_arena import settled_observations_for_bots
    from backend.app.services.bot_center_capital_ranking import rank_capital_methods

    if db.get_bind().dialect.name == "postgresql":
        if not db.scalar(text(f"SELECT pg_try_advisory_xact_lock({CAPITAL_BOOTSTRAP_LOCK_ID})")):
            return 0
    run_at = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    groups = rank_capital_methods(db)
    all_bot_ids = {entry["bot_id"] for group in groups.values() for entry in group["bots"]}
    configs = dict(db.query(Bot.id, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id)
                   .filter(Bot.id.in_(all_bot_ids))) if all_bot_ids else {}
    initial_capitals = dict(db.query(BotLedger.bot_id, BotLedger.initial_capital_cents)
                            .filter(BotLedger.bot_id.in_(all_bot_ids))) if all_bot_ids else {}
    written = 0
    for (category, method, tier), group in groups.items():
        bot_ids = [entry["bot_id"] for entry in group["bots"]]
        for entry in group["bots"]:
            db.add(SupervisorReport(run_at=run_at, scope=f"bot:{entry['bot_id']}", report_type="capital_ranking",
                                    payload={"category": category, "capital_method": method, "exposure_tier": tier,
                                             "n_bots_in_group": group["n_bots"],
                                             "correlation_adjustment": group["correlation_adjustment"], **entry},
                                    created_at=run_at))
            written += 1
        if method not in REPLAYABLE_METHODS:
            continue
        observations = settled_observations_for_bots(db, bot_ids)
        bootstrapped = bootstrap_group(
            {bot_id: observations.get(bot_id, []) for bot_id in bot_ids}, category=category, method=method,
            initial_capitals={bot_id: initial_capitals[bot_id] for bot_id in bot_ids},
            exposure_rules_by_bot={bot_id: configs[bot_id].exposure_rules for bot_id in bot_ids},
            params_by_bot={bot_id: configs[bot_id].capital_method_params for bot_id in bot_ids},
            n_paths=n_paths, global_seed=global_seed,
        )
        for bot_id, result in bootstrapped["bots"].items():
            summary = {key: value for key, value in result.items() if key != "paths"}
            db.add(SupervisorReport(run_at=run_at, scope=f"bot:{bot_id}", report_type="capital_bootstrap",
                                    payload={"category": category, "capital_method": method, "exposure_tier": tier,
                                             **summary}, created_at=run_at))
        pairwise_payload = {f"{bot_a}:{bot_b}": value for (bot_a, bot_b), value in bootstrapped["pairwise"].items()}
        db.add(SupervisorReport(
            run_at=run_at, scope=f"category:{category}:{method}:{tier}", report_type="capital_bootstrap_pairwise",
            payload={"category": category, "capital_method": method, "exposure_tier": tier,
                     "n_bots": len(bot_ids), "bot_ids": bot_ids, "pairwise": pairwise_payload}, created_at=run_at,
        ))
    db.flush()
    return written


def comparison_sentence(bot_a_name, bot_b_name, real_profit_delta_cents, p_a_over_b):
    """Frase-plantilla del encargo (Parte 4): nunca mezcla el resultado
    real (beneficio liquidado) con el bootstrap sin decirlo -- siempre
    las dos frases por separado."""
    real = f"{bot_a_name} vs {bot_b_name}: {real_profit_delta_cents / 100:+.2f}€ reales."
    if p_a_over_b is None:
        return f"{real} Sin comparacion pareada disponible (historiales de distinta longitud)."
    bootstrap = f"En combinaciones de jornadas reales, {bot_a_name} supera a {bot_b_name} el {p_a_over_b * 100:.0f}% de las veces."
    verdict = " Diferencia no concluyente." if inconclusive(p_a_over_b) else ""
    return f"{real} {bootstrap}{verdict}"
