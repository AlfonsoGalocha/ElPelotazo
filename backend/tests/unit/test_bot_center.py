"""Centro de Bots -- pruebas con BD (mismo estilo que `test_capital_lab.py`):
filas ORM reales, `StrategyCapture.payload` construido a mano con la misma
forma que produce `capture_strategy_due`. La prueba mas importante de todo
el proyecto (segun el plan aprobado): un bot ESTATICO debe producir
EXACTAMENTE el mismo stake/decision/beneficio que un ledger equivalente del
Laboratorio de Capital, sobre la misma captura y el mismo instante -- ambos
llaman al mismo punto unico de dimensionamiento
(`capital_methods.build_stake_decision`)."""

from datetime import datetime, timedelta

import pytest

from backend.app.db.models.core import Competition, Season, Team
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture
from backend.app.services import capital_lab, lab_settlement
from backend.app.services.bot_center_engine import (
    BotCenterError, archive_bot, capture_bot_center_due, create_bot, create_bot_version, duplicate_bot,
    ensure_control_bots, pause_bot, settle_bot_center_due, start_bot,
)
from backend.app.services.strategy_shadow import BANDS, WEIGHTS

NOW = datetime(2026, 11, 23, 18)


def make_league(db, code="laliga"):
    league = Competition(code=code, name=code, country="Spain")
    db.add(league)
    db.flush()
    season = Season(competition_id=league.id, label="2026/27")
    db.add(season)
    db.flush()
    return league, season


_team_counter = iter(range(2_000_000))


def make_match(db, league, season, *, kickoff, status="scheduled", home_goals=None, away_goals=None, matchday=1):
    n = next(_team_counter)
    home, away = Team(canonical_name=f"Home{n}"), Team(canonical_name=f"Away{n}")
    db.add_all([home, away])
    db.flush()
    match = Match(provider="test", provider_id=f"m{home.id}-{away.id}", competition_id=league.id,
                 season_id=season.id, kickoff_utc=kickoff, home_team_id=home.id, away_team_id=away.id,
                 matchday=matchday, status=status, home_goals=home_goals, away_goals=away_goals)
    db.add(match)
    db.flush()
    return match


def decision(*, market="home_win", probability=0.7, price=1.4, bookmaker="Pinnacle"):
    return {"market": market, "line": None, "selection": "home", "price": price, "bookmaker": bookmaker,
           "quote_id": 1, "origin_at": NOW.isoformat(), "fetched_at": NOW.isoformat(), "recorded_at": NOW.isoformat(),
           "reference": {"probability": probability, "houses": 2}, "probabilities": {"original": probability},
           "scores": {"original": 0.5}, "corrected_source": "original", "corrected_model_version_id": None,
           "prediction_id": None, "prediction_source": "stored_prediction", "prediction_at": NOW.isoformat(),
           "model_version_id": None, "probability": probability, "ev": probability * price - 1, "score": 0.5}


def capture_for(match, *, captured_at, decisions):
    full = {f"{s}:{b}": None for s in WEIGHTS for b in BANDS}
    full.update(decisions)
    return StrategyCapture(match_id=match.id, captured_at=captured_at,
                           payload={"version": "test", "bands": BANDS, "common": [], "decisions": full,
                                   "decision_reasons": {}, "blocked_by_quality_gate": []})


def make_static_bot(db, league_code, *, strategy="original", band="1.35-1.50", stake_cents=10000,
                    initial_capital_cents=30_000, now=NOW):
    bot, config, ledger = create_bot(
        db, name=f"test-{strategy}", family="static", strategy=strategy, band=band, capital_method="fixed",
        capital_method_params={"stake_cents": stake_cents}, initial_capital_cents=initial_capital_cents,
        competition_scope="individual", competition_codes=[league_code], market_scope="all", now=now,
    )
    start_bot(db, bot.id, now=now)
    return bot, config, ledger


@pytest.mark.parametrize("led_by_two", [False, True])
def test_bot_estatico_reproduce_exactamente_el_mismo_capital_que_capital_lab(db_session, monkeypatch, led_by_two):
    """La prueba de correccion mas importante: mismo stake, misma decision,
    mismo beneficio que un ledger de Capital Lab equivalente, porque ambos
    pasan por `capital_methods.build_stake_decision`."""
    db = db_session
    league, season = make_league(db)
    m1 = make_match(db, league, season, kickoff=NOW + timedelta(hours=2))
    m2 = make_match(db, league, season, kickoff=NOW + timedelta(hours=3))
    db.add(capture_for(m1, captured_at=NOW - timedelta(hours=4), decisions={
        "original:1.35-1.50": decision(market="home_win", probability=0.72, price=1.4)}))
    db.add(capture_for(m2, captured_at=NOW - timedelta(hours=3), decisions={
        "original:1.35-1.50": decision(market="home_win", probability=0.72, price=1.4)}))
    db.flush()

    bot, _, bot_ledger = make_static_bot(db, league.code, stake_cents=10_000, initial_capital_cents=30_000)

    cl_config = capital_lab.create_custom_config(
        db, method="fixed", name="test_equivalencia_fijo_10000", params={"stake_cents": 10_000}, now=NOW - timedelta(hours=10),
    )
    cl_ledger = capital_lab.create_custom_ledger(
        db, config=cl_config, strategy="original", band="1.35-1.50", market_scope="all",
        initial_capital_cents=30_000, now=NOW - timedelta(hours=10),
    )

    capture_bot_center_due(db, now=NOW)
    capital_lab.capture_capital_lab_due(db, now=NOW)

    from backend.app.db.models.bot_center import BotCenterDecision
    from backend.app.db.models.capital_lab import CapitalLabTicket

    bc_rows = {row.match_id: row for row in db.query(BotCenterDecision).filter(BotCenterDecision.bot_id == bot.id)}
    cl_rows = {row.match_id: row for row in db.query(CapitalLabTicket).filter(CapitalLabTicket.ledger_id == cl_ledger.id)}

    assert set(bc_rows) == {m1.id, m2.id}
    for match_id in (m1.id, m2.id):
        assert bc_rows[match_id].decision == cl_rows[match_id].decision
        assert bc_rows[match_id].stake_cents == cl_rows[match_id].stake_cents
        assert bc_rows[match_id].odds_price == cl_rows[match_id].price

    if led_by_two:
        monkeypatch.setattr(lab_settlement, "archived_goal_leads", lambda db, matches: {m2.id: {1}})

    # El segundo equipo local pierde en el marcador final.
    m1.status, m1.home_goals, m1.away_goals = "finished", 2, 0
    m2.status, m2.home_goals, m2.away_goals = "finished", 2, 3
    db.flush()

    settle_bot_center_due(db, now=NOW + timedelta(hours=5))
    capital_lab.settle_capital_lab_due(db, now=NOW + timedelta(hours=5))

    from backend.app.db.models.bot_center import BotSettlement
    from backend.app.db.models.capital_lab import CapitalLabSettlement

    bc_settlements = {
        row.decision_id: row for row in db.query(BotSettlement)
        .join(BotCenterDecision, BotCenterDecision.id == BotSettlement.decision_id)
        .filter(BotCenterDecision.bot_id == bot.id)
    }
    cl_settlements = {
        row.ticket_id: row for row in db.query(CapitalLabSettlement)
        .join(CapitalLabTicket, CapitalLabTicket.id == CapitalLabSettlement.ticket_id)
        .filter(CapitalLabTicket.ledger_id == cl_ledger.id)
    }

    bc_by_match = {bc_rows[mid].match_id: bc_settlements[bc_rows[mid].id] for mid in (m1.id, m2.id)}
    cl_by_match = {cl_rows[mid].match_id: cl_settlements[cl_rows[mid].id] for mid in (m1.id, m2.id)}
    for match_id in (m1.id, m2.id):
        assert bc_by_match[match_id].status == cl_by_match[match_id].status
        assert bc_by_match[match_id].profit_cents == cl_by_match[match_id].profit_cents

    assert bc_by_match[m2.id].status == ("won" if led_by_two else "lost")
    assert bc_by_match[m2.id].profit_cents == (4000 if led_by_two else -10000)

    db.refresh(bot_ledger)
    db.refresh(cl_ledger)
    assert bot_ledger.available_cents + bot_ledger.committed_cents == cl_ledger.available_cents + cl_ledger.committed_cents
    assert bot_ledger.realized_profit_cents == cl_ledger.realized_profit_cents
    assert bot_ledger.realized_loss_cents == cl_ledger.realized_loss_cents


def test_captura_dos_veces_seguidas_es_idempotente(db_session):
    """Simula un reinicio del scheduler: ejecutar `capture_bot_center_due`
    dos veces con el mismo `now` no debe crear filas nuevas la segunda vez."""
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=2))
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=4), decisions={
        "original:1.35-1.50": decision()}))
    db.flush()
    make_static_bot(db, league.code)

    created_first = capture_bot_center_due(db, now=NOW)
    created_second = capture_bot_center_due(db, now=NOW)
    assert created_first == 1
    assert created_second == 0
    from backend.app.db.models.bot_center import BotCenterDecision

    row = db.query(BotCenterDecision).filter_by(match_id=match.id).one()
    proof = row.capital_config_snapshot["research_provenance"]
    assert proof["match_id"] == match.id and proof["price"] == row.odds_price
    assert proof["capture_at"] < row.kickoff_utc.isoformat()
    assert len(proof["sha256"]) == 64


def test_liquidar_dos_veces_seguidas_es_idempotente(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=2), status="finished", home_goals=1, away_goals=0)
    match.status = "scheduled"
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=4), decisions={
        "original:1.35-1.50": decision(market="home_win")}))
    db.flush()
    make_static_bot(db, league.code)
    capture_bot_center_due(db, now=NOW)

    match.status, match.home_goals, match.away_goals = "finished", 1, 0
    db.flush()
    settled_first = settle_bot_center_due(db, now=NOW + timedelta(hours=3))
    settled_second = settle_bot_center_due(db, now=NOW + timedelta(hours=3))
    assert settled_first == 1
    assert settled_second == 0


def test_pausar_bloquea_nuevas_decisiones_pero_liquida_las_pendientes(db_session):
    db = db_session
    league, season = make_league(db)
    m1 = make_match(db, league, season, kickoff=NOW + timedelta(hours=2))
    m2 = make_match(db, league, season, kickoff=NOW + timedelta(hours=3))
    db.add(capture_for(m1, captured_at=NOW - timedelta(hours=4), decisions={"original:1.35-1.50": decision()}))
    db.add(capture_for(m2, captured_at=NOW + timedelta(minutes=2), decisions={"original:1.35-1.50": decision()}))
    db.flush()
    bot, _, _ = make_static_bot(db, league.code)

    # Solo m1 esta "due" en el primer corte (m2 se captura mas tarde).
    capture_bot_center_due(db, now=NOW)
    pause_bot(db, bot.id, now=NOW)

    # m2 ya esta due, pero el bot esta pausado -- no debe generar decision.
    capture_bot_center_due(db, now=NOW + timedelta(minutes=5))

    from backend.app.db.models.bot_center import BotCenterDecision
    rows = db.query(BotCenterDecision).filter(BotCenterDecision.bot_id == bot.id).all()
    assert {r.match_id for r in rows} == {m1.id}

    # Pero la decision pendiente de m1 SI debe poder liquidarse estando pausado.
    m1.status, m1.home_goals, m1.away_goals = "finished", 1, 0
    db.flush()
    settled = settle_bot_center_due(db, now=NOW + timedelta(hours=3))
    assert settled == 1


def test_versionado_no_permite_cambiar_de_estrategia(db_session):
    db = db_session
    league, _ = make_league(db)
    bot, config, _ = make_static_bot(db, league.code)
    try:
        create_bot_version(db, bot.id, strategy="corregida", change_reason="probar")
        assert False, "debia rechazar el cambio de estrategia por version"
    except BotCenterError:
        pass


def test_versionado_exige_motivo_y_conserva_decisiones_pasadas(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=2))
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=4), decisions={"original:1.35-1.50": decision()}))
    db.flush()
    bot, config_v1, _ = make_static_bot(db, league.code)
    capture_bot_center_due(db, now=NOW)

    from backend.app.db.models.bot_center import BotCenterDecision
    row = db.query(BotCenterDecision).filter(BotCenterDecision.bot_id == bot.id).one()
    assert row.bot_config_id == config_v1.id

    _, config_v2 = create_bot_version(db, bot.id, change_reason="ajustar stake", capital_method_params={"stake_cents": 500})
    assert config_v2.version == 2
    db.refresh(config_v1)
    assert config_v1.superseded_at is not None
    # La decision ya escrita sigue apuntando a la version antigua -- nunca se reinterpreta.
    db.refresh(row)
    assert row.bot_config_id == config_v1.id


def test_duplicar_bot_empieza_con_banca_y_muestra_desde_cero(db_session):
    db = db_session
    league, _ = make_league(db)
    bot, _, ledger = make_static_bot(db, league.code, initial_capital_cents=30_000)
    ledger.available_cents = 10_000
    ledger.committed_cents = 5_000
    db.flush()

    new_bot, new_config, new_ledger = duplicate_bot(db, bot.id, initial_capital_cents=50_000)
    assert new_bot.id != bot.id
    assert new_ledger.available_cents == 50_000
    assert new_ledger.committed_cents == 0
    assert new_config.generation == 0
    assert new_config.parent_bot_id is None


def test_ensure_control_bots_es_idempotente(db_session):
    db = db_session
    created_first = ensure_control_bots(db, now=NOW)
    created_second = ensure_control_bots(db, now=NOW)
    assert len(created_first) == 2
    assert len(created_second) == 0


@pytest.mark.parametrize(("params", "method_name"), [
    ({"profile": 1}, "cai_equilibrada"),
    ({"profile": 1, "engine_version": 2, "policy": "proteccion"}, "cai_v2_proteccion"),
])
def test_cai_shared_batch_is_idempotent_and_liquidates_after_kickoff(db_session, params, method_name):
    from backend.app.db.models.bot_center import BotCenterDecision
    from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalLabTicket, CapitalMethodConfig

    db = db_session
    league, season = make_league(db)
    bot, _, bot_ledger = create_bot(
        db, name="CAI unificado", family="adaptive", strategy="original", band="principal",
        capital_method="cai", capital_method_params=params,
        initial_capital_cents=30000, competition_scope="all", market_scope="all", now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    capital_lab.capture_capital_lab_due(db, now=NOW, bankroll_modes=("cumulative",))
    kickoff = NOW + timedelta(hours=2)
    fixtures = [make_match(db, league, season, kickoff=kickoff) for _ in range(2)]
    cut = NOW + timedelta(minutes=5)
    for fixture in fixtures:
        db.add(capture_for(fixture, captured_at=cut, decisions={
            "original:principal": decision(probability=.83, price=1.65)}))
    db.flush()
    assert capture_bot_center_due(db, now=cut) == 2
    capital_lab.capture_capital_lab_due(db, now=cut, bankroll_modes=("cumulative",))
    assert capture_bot_center_due(db, now=cut) == 0
    assert capital_lab.capture_capital_lab_due(db, now=cut, bankroll_modes=("cumulative",)) == 0
    config_id = db.query(CapitalMethodConfig.id).filter_by(name=method_name).scalar()
    lab_ledger = db.query(CapitalLabLedger).filter_by(
        method_config_id=config_id, strategy="original", band="principal", market_scope="all",
    ).one()
    bot_tickets = db.query(BotCenterDecision).filter_by(bot_id=bot.id).order_by(BotCenterDecision.match_id).all()
    lab_tickets = db.query(CapitalLabTicket).filter_by(ledger_id=lab_ledger.id).order_by(CapitalLabTicket.match_id).all()
    assert [t.stake_cents for t in bot_tickets] == [t.stake_cents for t in lab_tickets]
    assert all(t.adaptive_audit["batch_size"] == 2 for t in lab_tickets)
    assert bot_ledger.committed_cents == lab_ledger.committed_cents > 0
    for fixture in fixtures:
        fixture.status, fixture.home_goals, fixture.away_goals = "finished", 2, 0
    db.flush()
    assert settle_bot_center_due(db, now=kickoff) == 0
    capital_lab.settle_capital_lab_due(db, now=kickoff)
    assert lab_ledger.committed_cents == bot_ledger.committed_cents > 0
    assert settle_bot_center_due(db, now=kickoff + timedelta(hours=3)) == 2
    capital_lab.settle_capital_lab_due(db, now=kickoff + timedelta(hours=3))
    assert bot_ledger.available_cents == lab_ledger.available_cents > 30000
    assert bot_ledger.committed_cents == lab_ledger.committed_cents == 0
