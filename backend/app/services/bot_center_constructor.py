"""Centro de Bots: constructor automatico de combinaciones (Fase 3).

Principio rector (igual que el resto del Centro de Bots): este modulo nunca
inventa estrategias, bandas ni configuraciones de capital -- genera un `Bot`
real (identidad + version + banca propia, via `bot_center_engine.create_bot`)
por cada combinacion de:

- Las 8 estrategias (`strategy_shadow.WEIGHTS`) y las bandas
  (`strategy_shadow.BANDS`) ya existentes.
- Las 3 cohortes de mercado (`bot_center_engine.MARKET_SCOPES`).
- Las configuraciones de capital YA DEFINIDAS en los dos laboratorios:
  `capital_methods.REFERENCE_METHOD_SEEDS` (8 semillas no-CAI) +
  `adaptive_capital.SEEDS` (3 perfiles CAI) -- cero formulas nuevas.

No se filtran combinaciones "incompatibles" a priori: `capital_lab.
ensure_reference_scenarios` ya demuestra que generar las 3 cohortes para
todas las combinaciones es seguro -- la elegibilidad de mercado
(`bot_center_engine._market_eligible`) ya absorbe en tiempo de decision los
casos donde una estrategia no elige un mercado de corners para un partido
dado (abstencion, nunca un error de generacion).

Identidad idempotente: igual que `ensure_control_bots`, la deduplicacion se
hace por `BotConfig.name` (determinista, ver `catalog_bot_name`) -- nunca por
una columna nueva. Una llamada repetida en cada tick del scheduler nunca
duplica ni reinicia un bot ya creado.

Los bots del catalogo se crean en `status="draft"` (nunca arrancan solos):
subir de golpe miles de bots activos sin medir antes el coste por tick del
scheduler ignoraria la propia peticion de auditar el rendimiento. Activarlos
es una accion explicita y reversible (`activate_catalog_bots`).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import text

from backend.app.db.models.capital_lab import CapitalMethodConfig
from backend.app.db.models.bot_center import Bot, BotConfig
from backend.app.services import adaptive_capital as cai
from backend.app.services import strategy_shadow
from backend.app.services.bot_center_listing import filter_capital_method
from backend.app.services.bot_center_engine import MARKET_SCOPES, create_bot, start_bot
from backend.app.services.capital_methods import REFERENCE_METHOD_SEEDS

CATALOG_GROUP = "catalog"
DEFAULT_INITIAL_CAPITAL_CENTS = 30_000  # 300 EUR -- mismo valor que los bots de control.


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def catalog_capital_configs(db=None):
    """General-purpose configurations already defined in Capital Lab."""
    configs = {seed["name"]: {k: seed[k] for k in ("method", "name", "params")}
               for seed in REFERENCE_METHOD_SEEDS + cai.SEEDS + cai.V2_SEEDS}
    if db is not None:
        persisted = db.query(CapitalMethodConfig).filter(
            CapitalMethodConfig.retired_at.is_(None), CapitalMethodConfig.method != "optimal_fraction",
        ).order_by(CapitalMethodConfig.version, CapitalMethodConfig.id)
        for config in persisted:
            if config.name not in configs:
                configs[config.name] = {"method": config.method, "name": config.name, "params": config.params}
    return list(configs.values())


def catalog_bot_name(strategy: str, band: str, market_scope: str, capital_name: str) -> str:
    return f"Catálogo — {strategy}:{band}:{market_scope}:{capital_name}"


def iter_catalog_combinations(db=None):
    """Orden determinista -- usado tanto por la generacion como por las
    pruebas de recuento."""
    configurations = catalog_capital_configs(db)
    for strategy in sorted(strategy_shadow.WEIGHTS):
        for band in sorted(strategy_shadow.BANDS):
            for market_scope in MARKET_SCOPES:
                for capital in configurations:
                    yield strategy, band, market_scope, capital


def catalog_size(db=None) -> int:
    return len(strategy_shadow.WEIGHTS) * len(strategy_shadow.BANDS) * len(MARKET_SCOPES) \
        * len(catalog_capital_configs(db))


def ensure_catalog_bots(db, *, initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, now=None):
    """Idempotente: precarga los nombres ya existentes en una sola query (en
    vez de una query por combinacion) y solo crea los que faltan. Mismo
    patron que `ensure_control_bots`/`capital_lab.ensure_reference_scenarios`,
    sin resembrar los bots existentes."""
    now = _now(now)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(391780308)"))
    existing_names = {name for name, in db.query(BotConfig.name).filter(BotConfig.version == 1)}
    created = []
    for strategy, band, market_scope, capital in iter_catalog_combinations(db):
        name = catalog_bot_name(strategy, band, market_scope, capital["name"])
        if name in existing_names:
            continue
        family = "adaptive" if capital["method"] == "cai" else "static"
        bot, config, ledger = create_bot(
            db, name=name,
            description="Bot generado automaticamente por el Constructor del catalogo "
                        f"(estrategia {strategy}, banda {band}, mercado {market_scope}, "
                        f"capital {capital['name']}).",
            family=family, strategy=strategy, band=band, capital_method=capital["method"],
            capital_method_params=capital["params"], initial_capital_cents=initial_capital_cents,
            competition_scope="main", market_scope=market_scope, experimental_group=CATALOG_GROUP,
            created_by="catalog", now=now,
        )
        created.append(bot)
        existing_names.add(name)
    db.flush()
    return created


def activate_catalog_bots(db, *, bot_ids=None, strategy=None, band=None, capital_method=None,
                          market_scope=None, now=None):
    """Arranque explicito y reversible de un subconjunto del catalogo (por
    id o por filtro) -- nunca activa todo el catalogo de golpe salvo que se
    pida explicitamente sin filtros. Solo toca bots en `status="draft"`;
    reanudar uno pausado sigue siendo `resume_bot` (ciclo de vida normal)."""
    now = _now(now)
    query = (
        db.query(Bot, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(Bot.status == "draft", BotConfig.experimental_group == CATALOG_GROUP)
    )
    if bot_ids is not None:
        query = query.filter(Bot.id.in_(bot_ids))
    if strategy is not None:
        query = query.filter(BotConfig.strategy == strategy)
    if band is not None:
        query = query.filter(BotConfig.band == band)
    query = filter_capital_method(query, capital_method)
    if market_scope is not None:
        query = query.filter(BotConfig.market_scope == market_scope)
    activated = []
    for bot, _config in query.all():
        start_bot(db, bot.id, now=now)
        activated.append(bot)
    db.flush()
    return activated
