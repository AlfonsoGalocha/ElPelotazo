"""Metodo "6 %" en el Centro de Bots -- misma prueba de oro que ya existe
para CAI (`test_bot_center.test_cai_shared_batch_is_idempotent_and_liquidates_after_kickoff`):
un bot con este metodo debe producir EXACTAMENTE el mismo stake que un
ledger equivalente del Laboratorio de Capital sobre la misma captura y el
mismo instante."""

from datetime import timedelta

from backend.app.db.models.bot_center import BotCenterDecision
from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalLabTicket, CapitalMethodConfig
from backend.app.services import capital_lab
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, settle_bot_center_due, start_bot
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match


def test_six_percent_bot_matches_capital_lab_for_a_shared_batch(db_session):
    db = db_session
    league, season = make_league(db)
    bot, _, bot_ledger = create_bot(
        db, name="6 % unificado", family="static", strategy="original", band="principal",
        capital_method="six_percent", capital_method_params={}, initial_capital_cents=30000,
        competition_scope="all", market_scope="all", now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    # Primer tick: siembra la configuracion "6 %" de Capital Lab (igual que
    # hace el test equivalente de CAI) antes de que exista ninguna captura.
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
    assert capture_bot_center_due(db, now=cut) == 0  # idempotente.

    config_id = db.query(CapitalMethodConfig.id).filter_by(method="six_percent").scalar()
    lab_ledger = db.query(CapitalLabLedger).filter_by(
        method_config_id=config_id, strategy="original", band="principal", market_scope="all",
    ).one()
    bot_tickets = db.query(BotCenterDecision).filter_by(bot_id=bot.id).order_by(BotCenterDecision.match_id).all()
    lab_tickets = db.query(CapitalLabTicket).filter_by(ledger_id=lab_ledger.id).order_by(CapitalLabTicket.match_id).all()
    assert len(bot_tickets) == len(lab_tickets) == 2
    assert [t.stake_cents for t in bot_tickets] == [t.stake_cents for t in lab_tickets]
    # 2 selecciones en el mismo lote: 40 %/2=20 % > 6 % -> se queda en el 6 % plano.
    assert {t.stake_cents for t in bot_tickets} == {1800}
    assert bot_ledger.committed_cents == lab_ledger.committed_cents == 3600

    for fixture in fixtures:
        fixture.status, fixture.home_goals, fixture.away_goals = "finished", 2, 0
    db.flush()
    assert settle_bot_center_due(db, now=kickoff) == 0  # aun no liquidable (< kickoff + 2h de margen de datos).
    capital_lab.settle_capital_lab_due(db, now=kickoff)
    assert settle_bot_center_due(db, now=kickoff + timedelta(hours=3)) == 2
    capital_lab.settle_capital_lab_due(db, now=kickoff + timedelta(hours=3))
    assert bot_ledger.available_cents == lab_ledger.available_cents > 30000
    assert bot_ledger.committed_cents == lab_ledger.committed_cents == 0
