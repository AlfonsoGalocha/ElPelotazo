"""Constructor automatico del Centro de Bots (Fase 3): generacion masiva de
bots por combinacion estrategia x banda x cohorte x metodo de capital, nunca
manual. Mismo estilo que `test_bot_center.py` (BD real, fixtures compartidas)."""

from datetime import datetime, timedelta

from backend.app.db.models.bot_center import Bot, BotConfig, BotLedger
from backend.app.services.adaptive_capital import SEEDS as CAI_SEEDS, V2_SEEDS as CAI_V2_SEEDS
from backend.app.services.bot_center_constructor import (
    activate_catalog_bots, catalog_bot_name, catalog_capital_configs, catalog_size, ensure_catalog_bots,
)
from backend.app.services.bot_center_engine import MARKET_SCOPES, capture_bot_center_due, settle_bot_center_due
from backend.app.services.capital_methods import REFERENCE_METHOD_SEEDS
from backend.app.services.strategy_shadow import BANDS, WEIGHTS
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match

EXPECTED_SIZE = len(WEIGHTS) * len(BANDS) * len(MARKET_SCOPES) * (len(REFERENCE_METHOD_SEEDS) + len(CAI_SEEDS) + len(CAI_V2_SEEDS))


def test_catalog_size_matches_combinatoria_documentada():
    # 8 estrategias x 7 bandas x 3 cohortes x 14 configuraciones de capital.
    assert EXPECTED_SIZE == 2352
    assert catalog_size() == EXPECTED_SIZE


def test_ensure_catalog_bots_genera_el_catalogo_completo_en_draft(db_session):
    db = db_session
    created = ensure_catalog_bots(db, now=NOW)
    assert len(created) == EXPECTED_SIZE
    assert all(bot.status == "draft" for bot in created)
    configs = db.query(BotConfig).filter(BotConfig.experimental_group == "catalog").all()
    assert len(configs) == EXPECTED_SIZE
    assert {c.capital_method for c in configs} == {s["method"] for s in catalog_capital_configs()}
    assert all(c.initial_capital_cents == 30_000 for c in configs)
    # Un ledger propio por bot, nunca compartido.
    ledgers = db.query(BotLedger).filter(BotLedger.bot_id.in_([b.id for b in created])).all()
    assert len(ledgers) == EXPECTED_SIZE
    assert len({l.id for l in ledgers}) == EXPECTED_SIZE


def test_ensure_catalog_bots_es_idempotente_tras_reinicio_del_scheduler(db_session):
    db = db_session
    first = ensure_catalog_bots(db, now=NOW)
    second = ensure_catalog_bots(db, now=NOW + timedelta(hours=1))
    assert len(first) == EXPECTED_SIZE
    assert len(second) == 0
    assert db.query(BotConfig).filter(BotConfig.experimental_group == "catalog").count() == EXPECTED_SIZE


def test_catalog_bot_name_es_determinista_y_unica_por_combinacion():
    names = {
        catalog_bot_name(strategy, band, scope, capital["name"])
        for strategy in WEIGHTS for band in BANDS for scope in MARKET_SCOPES
        for capital in catalog_capital_configs()
    }
    assert len(names) == EXPECTED_SIZE


def test_activate_catalog_bots_con_filtro_solo_activa_el_subconjunto_pedido(db_session):
    db = db_session
    ensure_catalog_bots(db, now=NOW)
    activated = activate_catalog_bots(db, capital_method="cai", band="principal", now=NOW)
    assert len(activated) == len(WEIGHTS) * len(MARKET_SCOPES) * (len(CAI_SEEDS) + len(CAI_V2_SEEDS))
    assert all(bot.status == "active" for bot in activated)
    still_draft = db.query(Bot).filter(Bot.status == "draft").count()
    assert still_draft == EXPECTED_SIZE - len(activated)


def test_activate_catalog_bots_sin_filtros_activa_todo_el_resto_en_draft(db_session):
    db = db_session
    ensure_catalog_bots(db, now=NOW)
    activated = activate_catalog_bots(db, now=NOW)
    assert len(activated) == EXPECTED_SIZE
    assert db.query(Bot).filter(Bot.status == "draft").count() == 0


def test_bots_con_configuracion_identica_salvo_el_metodo_tienen_capital_independiente(db_session):
    """Aislamiento de capital (spec 2/4): dos bots del catalogo que comparten
    estrategia/banda/cohorte pero no metodo de capital deben divergir en su
    ledger tras liquidar resultados distintos -- nunca comparten banca."""
    db = db_session
    ensure_catalog_bots(db, now=NOW)
    activate_catalog_bots(db, strategy="original", band="1.35-1.50", market_scope="all", now=NOW)

    league, season = make_league(db)
    kickoff = NOW + timedelta(hours=2)
    match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + timedelta(minutes=5)
    db.add(capture_for(match, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.8, price=1.4)}))
    db.flush()

    capture_bot_center_due(db, now=cut)
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    settle_bot_center_due(db, now=kickoff + timedelta(hours=3))

    fixed_name = catalog_bot_name("original", "1.35-1.50", "all", "fijo_10")
    pct_name = catalog_bot_name("original", "1.35-1.50", "all", "pct_alta_5")
    fixed_bot = db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(
        BotConfig.name == fixed_name).one()
    pct_bot = db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(
        BotConfig.name == pct_name).one()
    fixed_ledger = db.query(BotLedger).filter_by(bot_id=fixed_bot.id).one()
    pct_ledger = db.query(BotLedger).filter_by(bot_id=pct_bot.id).one()
    assert fixed_ledger.id != pct_ledger.id
    # Mismo acierto, distinto stake (10.00 EUR fijo vs 5% de 300 EUR) -> distinto beneficio.
    assert fixed_ledger.available_cents != pct_ledger.available_cents
    assert fixed_ledger.realized_profit_cents > 0
    assert pct_ledger.realized_profit_cents > 0


def test_activar_dos_veces_seguidas_no_duplica_ni_reinicia_ledgers(db_session):
    """Simula un reinicio del scheduler: `ensure_catalog_bots` +
    `activate_catalog_bots` llamados dos veces no crean bots nuevos ni
    reinician la banca de los ya activos (misma garantia que
    `ensure_control_bots`, escalada al catalogo)."""
    db = db_session
    ensure_catalog_bots(db, now=NOW)
    activate_catalog_bots(db, strategy="original", band="1.35-1.50", market_scope="all",
                          capital_method="fixed", now=NOW)
    name = catalog_bot_name("original", "1.35-1.50", "all", "fijo_10")
    bot = db.query(Bot).join(BotConfig, BotConfig.id == Bot.current_config_id).filter(
        BotConfig.name == name).one()
    ledger_id_before = db.query(BotLedger).filter_by(bot_id=bot.id).one().id

    ensure_catalog_bots(db, now=NOW + timedelta(hours=1))
    second_activation = activate_catalog_bots(db, strategy="original", band="1.35-1.50", market_scope="all",
                                              capital_method="fixed", now=NOW + timedelta(hours=1))
    assert second_activation == []
    assert db.query(BotConfig).filter(BotConfig.experimental_group == "catalog").count() == EXPECTED_SIZE
    ledger_id_after = db.query(BotLedger).filter_by(bot_id=bot.id).one().id
    assert ledger_id_after == ledger_id_before
