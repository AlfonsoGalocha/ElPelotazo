"""Arena del Centro de Bots (Fase 3): snapshots materializados, nunca
recalculados en caliente ni sobre informacion futura. Mismo estilo que
`test_bot_center.py`/`test_bot_center_constructor.py` (BD real, fixtures
compartidas)."""

from datetime import timedelta

from backend.app.db.models.bot_center import BotArenaSnapshot
from backend.app.services.bot_center_arena import refresh_arena_snapshots
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, settle_bot_center_due, start_bot
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match


def _settle_two_picks(db, league, season, *, strategy, band, win_price=1.5):
    """Dos partidos liquidados (un acierto, un fallo) para la misma
    estrategia:banda -- usado para alimentar mas de un bot con las MISMAS
    selecciones (spec 4, comparacion justa)."""
    kickoff = NOW + timedelta(hours=2)
    win_match = make_match(db, league, season, kickoff=kickoff)
    lose_match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + timedelta(minutes=5)
    db.add(capture_for(win_match, captured_at=cut, decisions={
        f"{strategy}:{band}": decision(probability=.7, price=win_price)}))
    db.add(capture_for(lose_match, captured_at=cut, decisions={
        f"{strategy}:{band}": decision(probability=.7, price=win_price)}))
    db.flush()
    yield cut
    for match, (status, home, away) in ((win_match, ("finished", 2, 0)), (lose_match, ("finished", 0, 2))):
        match.status, match.home_goals, match.away_goals = status, home, away
    db.flush()
    yield kickoff + timedelta(hours=3)


def test_refresh_sin_liquidaciones_nunca_inventa_metricas_de_riesgo(db_session):
    db = db_session
    bot, _, ledger = create_bot(
        db, name="Vacio", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=30_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    refresh_arena_snapshots(db, bot_ids=[bot.id], now=NOW)
    cumulative = db.query(BotArenaSnapshot).filter_by(bot_id=bot.id, period="cumulative").one()
    assert cumulative.settled_count == 0
    assert cumulative.net_profit_cents == 0
    assert cumulative.final_capital_cents == 30_000
    assert cumulative.roi is None
    assert cumulative.max_drawdown_cents is None
    assert cumulative.stability is None
    assert cumulative.simulated_loss_probability is None


def test_refresh_solo_cuenta_liquidaciones_nunca_decisiones_futuras(db_session):
    db = db_session
    bot, _, ledger = create_bot(
        db, name="Con pendiente", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=30_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    league, season = make_league(db)
    steps = _settle_two_picks(db, league, season, strategy="original", band="1.35-1.50")
    cut = next(steps)
    capture_bot_center_due(db, now=cut)
    # Partido futuro adicional, todavia sin resultado -- no debe contar.
    future = make_match(db, league, season, kickoff=NOW + timedelta(days=2))
    db.add(capture_for(future, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.7, price=1.5)}))
    db.flush()
    capture_bot_center_due(db, now=cut)

    settle_at = next(steps)
    settle_bot_center_due(db, now=settle_at)
    refresh_arena_snapshots(db, bot_ids=[bot.id], now=settle_at)

    cumulative = db.query(BotArenaSnapshot).filter_by(bot_id=bot.id, period="cumulative").one()
    assert cumulative.settled_count == 2
    assert cumulative.hit_rate == 0.5
    assert cumulative.net_profit_cents == 500 - 1000  # gana 1000*(1.5-1)=500, pierde 1000
    assert cumulative.final_capital_cents == 30_000 - 500


def test_refresh_es_upsert_no_duplica_filas(db_session):
    db = db_session
    bot, _, ledger = create_bot(
        db, name="Upsert", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=30_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    refresh_arena_snapshots(db, bot_ids=[bot.id], now=NOW)
    refresh_arena_snapshots(db, bot_ids=[bot.id], now=NOW + timedelta(hours=1))
    assert db.query(BotArenaSnapshot).filter_by(bot_id=bot.id, period="cumulative").count() == 1


def test_bots_con_mismas_selecciones_comparten_huella_distinta_estrategia_no(db_session):
    """Comparacion justa (spec 4): mismo strategy:band y mismas selecciones
    con distinto metodo de capital -> misma `selection_fingerprint`. Otra
    estrategia -> huella distinta."""
    db = db_session
    league, season = make_league(db)
    fixed_bot, _, _ = create_bot(
        db, name="A fijo", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=30_000, now=NOW,
    )
    pct_bot, _, _ = create_bot(
        db, name="A porcentaje", family="static", strategy="original", band="1.35-1.50", capital_method="percent",
        capital_method_params={"fraction": .05}, initial_capital_cents=30_000, now=NOW,
    )
    other_bot, _, _ = create_bot(
        db, name="B otra estrategia", family="static", strategy="corregida", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=30_000, now=NOW,
    )
    for bot in (fixed_bot, pct_bot, other_bot):
        start_bot(db, bot.id, now=NOW)
    kickoff = NOW + timedelta(hours=2)
    shared_match = make_match(db, league, season, kickoff=kickoff)
    other_match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + timedelta(minutes=5)
    db.add(capture_for(shared_match, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.7, price=1.5)}))
    db.add(capture_for(other_match, captured_at=cut, decisions={
        "corregida:1.35-1.50": decision(probability=.6, price=1.5)}))
    db.flush()
    capture_bot_center_due(db, now=cut)

    refresh_arena_snapshots(db, bot_ids=[fixed_bot.id, pct_bot.id, other_bot.id], now=cut)
    fixed_fp = db.query(BotArenaSnapshot).filter_by(bot_id=fixed_bot.id, period="cumulative").one().selection_fingerprint
    pct_fp = db.query(BotArenaSnapshot).filter_by(bot_id=pct_bot.id, period="cumulative").one().selection_fingerprint
    other_fp = db.query(BotArenaSnapshot).filter_by(bot_id=other_bot.id, period="cumulative").one().selection_fingerprint
    assert fixed_fp == pct_fp
    assert fixed_fp != other_fp
