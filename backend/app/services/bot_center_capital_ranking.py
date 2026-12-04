"""Centro de Bots: comparacion justa de metodos de capital (Fase 6, Parte 2).

Agrupa bots que responden a la MISMA pregunta de prediccion (misma
`category = strategy:band:market_scope`, igual criterio que
`bot_center_champion.category_key` -- se importa, nunca se reinventa) y,
dentro, por metodo de capital Y por tramo de exposicion media: un bot que
arriesga <5% de banca nunca se rankea contra uno que arriesga >20%, aunque
compartan la misma pregunta de prediccion y metodo.

Orden dentro de cada grupo: crecimiento logaritmico medio (principal),
ratio crecimiento/drawdown maximo y tiempo bajo el agua (secundarios). El
beneficio bruto se incluye en la fila de cada bot, pero NUNCA ordena por
defecto (pedido explicito del usuario: ordenar solo por beneficio premia
quien encajo con la racha real, no al mejor metodo).

Solo lee `bot_center_capital_metrics.real_metrics` (que a su vez solo lee
liquidaciones reales) -- nunca recalcula el sizing ni toca
`bot_center_arena.py`/`BotArenaSnapshot`.
"""

from __future__ import annotations

from collections import defaultdict

from backend.app.db.models.bot_center import Bot, BotConfig, BotLedger
from backend.app.services.bot_center_capital_metrics import (
    DEFAULT_CUTOFF_HOURS, MIN_SETTLED_FOR_SAMPLE, real_metrics,
)
from backend.app.services.bot_center_champion import category_key
from backend.app.services.bot_center_supervisor import correlation_adjustment

# Tramos de exposicion media (seccion 2 del encargo), semiabiertos a la
# derecha salvo el ultimo.
EXPOSURE_TIERS = (("<5%", 0.0, 0.05), ("5-10%", 0.05, 0.10), ("10-20%", 0.10, 0.20), (">20%", 0.20, float("inf")))
# Umbral relativo para el aviso de progresion tras perdida (decision del
# usuario, 2026-12-04): deteccion EMPIRICA sobre el historial real del
# bot, nunca por nombre de metodo -- hoy ningun metodo real de
# `capital_methods.py` es una martingala, pero cualquiera podria llegar a
# comportarse asi en la practica.
MIN_PAIRS_FOR_PROGRESSION_CHECK = 10
PROGRESSION_RELATIVE_MARGIN = 0.2


def exposure_tier(avg_exposure):
    if avg_exposure is None:
        return None
    for name, low, high in EXPOSURE_TIERS:
        if low <= avg_exposure < high:
            return name
    return EXPOSURE_TIERS[-1][0]


def progression_after_loss(rows, *, min_pairs=MIN_PAIRS_FOR_PROGRESSION_CHECK, margin=PROGRESSION_RELATIVE_MARGIN):
    """Deteccion empirica de "riesgo de ruina en racha negativa" (Parte 4):
    compara, en el PROPIO historial liquidado del bot, la apuesta media
    justo despues de una perdida frente a justo despues de un acierto. No
    busca un `capital_method` concreto -- cubre cualquier bot cuyo
    comportamiento real escale tras perder, sea o no una "martingala" de
    libro."""
    after_loss, after_win = [], []
    for previous, current in zip(rows, rows[1:]):
        previous_profit = previous[4]
        stake = current[3]
        (after_loss if previous_profit < 0 else after_win).append(stake)
    if len(after_loss) < min_pairs or not after_win:
        return {"detected": False, "reason": "muestra_insuficiente", "n_after_loss": len(after_loss)}
    mean_after_loss = sum(after_loss) / len(after_loss)
    mean_after_win = sum(after_win) / len(after_win)
    detected = mean_after_win > 0 and (mean_after_loss / mean_after_win - 1) >= margin
    return {"detected": detected, "mean_stake_after_loss_cents": mean_after_loss,
            "mean_stake_after_win_cents": mean_after_win, "n_after_loss": len(after_loss)}


def _sort_key(entry):
    growth = entry["mean_log_growth_per_bet"]
    drawdown = entry["max_drawdown_cents"]
    ratio = (growth / drawdown) if growth is not None and drawdown else 0.0
    return (
        growth if growth is not None else float("-inf"),
        ratio,
        -(entry["jornadas_since_peak"] or 0),
        -(entry["bets_since_peak"] or 0),
    )


def rank_capital_methods(db, *, statuses=("active", "paused"), cutoff_hours=DEFAULT_CUTOFF_HOURS):
    """Agrupa y rankea los bots activos/pausados por categoria x metodo de
    capital x tramo de exposicion. Devuelve un dict `{(category, method,
    tier): grupo}`; cada grupo incluye el aviso de comparacion multiple
    (vía `correlation_adjustment`, reutilizada de `bot_center_supervisor.py`
    sin reinventar la formula) y, por bot, sus metricas reales y el aviso
    de progresion tras perdida."""
    from backend.app.services.bot_center_capital_metrics import settled_capital_rows

    rows = (
        db.query(Bot, BotConfig, BotLedger)
        .join(BotConfig, BotConfig.id == Bot.current_config_id)
        .join(BotLedger, BotLedger.bot_id == Bot.id)
        .filter(Bot.status.in_(statuses))
        .all()
    )
    groups: dict = defaultdict(list)
    for bot, config, ledger in rows:
        bot_metrics = real_metrics(db, bot, ledger, cutoff_hours=cutoff_hours)
        tier = exposure_tier(bot_metrics["avg_exposure"])
        progression = progression_after_loss(settled_capital_rows(db, bot.id))
        entry = {"bot_id": bot.id, "bot_name": config.name, "capital_method": config.capital_method,
                 **bot_metrics, "progression_after_loss": progression}
        groups[(category_key(config.strategy, config.band, config.market_scope), config.capital_method, tier)].append(entry)
    result = {}
    for key, entries in groups.items():
        category, method, tier = key
        ranked = sorted(entries, key=_sort_key, reverse=True)
        for position, entry in enumerate(ranked, start=1):
            entry["rank"] = position
        result[key] = {
            "category": category, "capital_method": method, "exposure_tier": tier,
            "n_bots": len(ranked), "correlation_adjustment": correlation_adjustment(len(ranked)),
            "multiple_comparison_warning": len(ranked) > 1,
            "bots": ranked,
        }
    return result


def insufficient_sample_warning(entry):
    sample = entry.get("sample") or {}
    if entry.get("insufficient_sample"):
        return (f"Muestra insuficiente ({sample.get('settled_selections', 0)} liquidadas, "
                f"{sample.get('distinct_jornadas', 0)} jornadas) -- resultados poco fiables todavia.")
    return None


def multiple_comparison_warning(group):
    if not group["multiple_comparison_warning"]:
        return None
    return (f"Ranking afectado por comparacion multiple: {group['n_bots']} bots compitiendo en este tramo -- "
            "el primero suele estar inflado por suerte.")


def progression_warning(entry):
    progression = entry.get("progression_after_loss") or {}
    if not progression.get("detected"):
        return None
    return ("Riesgo de ruina en racha negativa: este bot sube la apuesta de forma sistematica "
            "tras perder (progresion tipo martingala).")
