"""Campeon-Aspirante del Centro de Bots (Fase 5): nunca sustituir por una
sola jornada, nunca coronar sin evidencia sostenida. Los informes del
Supervisor se insertan directamente con el payload exacto que se quiere
probar -- este modulo solo LEE `SupervisorReport` (ver
`bot_center_champion.py`), nunca lo recalcula, asi que no hace falta
reproducir el pipeline completo de captura/liquidacion para probarlo."""

from datetime import timedelta

from backend.app.db.models.bot_center import ChampionRecord, SupervisorReport
from backend.app.services.bot_center_champion import category_key, current_champions, run_champion_evaluation
from backend.app.services.bot_center_engine import archive_bot, create_bot, start_bot
from backend.tests.unit.test_bot_center import NOW

CATEGORY = category_key("original", "1.35-1.50", "all")


def _make_bot(db, name):
    bot, config, ledger = create_bot(
        db, name=name, family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    return bot, config, ledger


def _report(db, bot, *, run_at, state, z_full=None, z_out_of_sample=None, correlation_adjustment=0.0, n=100):
    payload = {
        "state": state, "n": n, "z_full": z_full, "z_out_of_sample": z_out_of_sample,
        "correlation_adjustment": correlation_adjustment, "drawdown_ratio": 0.1, "isolated_dependency": False,
        "roi": 0.1, "hit_rate": 0.6,
    }
    db.add(SupervisorReport(run_at=run_at, scope=f"bot:{bot.id}", report_type="state_classification",
                            payload=payload, created_at=run_at))
    db.flush()


def _sustain(db, bot, *, state, since, until, z_full, step=timedelta(days=1)):
    """Una fila de SupervisorReport por paso, todas en `state` -- simula
    una racha continuada entre `since` y `until`."""
    at = since
    while at <= until:
        _report(db, bot, run_at=at, state=state, z_full=z_full, z_out_of_sample=z_full)
        at += step


def test_sin_campeon_previo_corona_al_mejor_candidato_con_evidencia_sostenida(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Candidato sostenido")
    _sustain(db, bot, state="elite", since=NOW - timedelta(days=20), until=NOW, z_full=3.0)

    created = run_champion_evaluation(db, now=NOW)
    assert created == 1
    record = db.query(ChampionRecord).filter_by(category=CATEGORY).one()
    assert record.status == "crowned"
    assert record.bot_id == bot.id
    assert record.previous_champion_bot_id is None


def test_aspirante_que_acaba_de_llegar_a_elite_hoy_no_sustituye_al_campeon(db_session):
    db = db_session
    champion, _, _ = _make_bot(db, "Campeon estable")
    challenger, _, _ = _make_bot(db, "Aspirante recien llegado")
    _sustain(db, champion, state="elite", since=NOW - timedelta(days=30), until=NOW - timedelta(days=1), z_full=2.5)
    run_champion_evaluation(db, now=NOW - timedelta(days=1))  # bootstrap: corona al campeon estable primero
    # Un dia despues: el campeon sigue bien, el aspirante ACABA de llegar a elite (z mucho mayor, pero sin racha).
    _report(db, champion, run_at=NOW, state="elite", z_full=2.5, z_out_of_sample=2.5)
    _report(db, challenger, run_at=NOW, state="elite", z_full=10.0, z_out_of_sample=10.0)
    second_run = run_champion_evaluation(db, now=NOW)
    assert second_run == 1
    record = db.query(ChampionRecord).filter_by(category=CATEGORY).order_by(ChampionRecord.decided_at.desc()).first()
    assert record.status == "unchanged"
    assert record.bot_id == champion.id
    considered = {c["bot_id"]: c for c in record.considered_challengers}
    assert considered[challenger.id]["eligible"] is False


def test_campeon_en_deterioro_se_sustituye_por_aspirante_elegible(db_session):
    db = db_session
    champion, _, _ = _make_bot(db, "Campeon que decae")
    challenger, _, _ = _make_bot(db, "Aspirante listo")
    _sustain(db, champion, state="elite", since=NOW - timedelta(days=30), until=NOW - timedelta(days=5), z_full=2.5)
    run_champion_evaluation(db, now=NOW - timedelta(days=5))  # corona al campeon mientras seguia bien
    _sustain(db, challenger, state="elite", since=NOW - timedelta(days=20), until=NOW, z_full=2.8)
    _report(db, champion, run_at=NOW, state="en_deterioro")  # cae HOY

    run_champion_evaluation(db, now=NOW)
    record = db.query(ChampionRecord).filter_by(category=CATEGORY).order_by(ChampionRecord.decided_at.desc()).first()
    assert record.status == "crowned"
    assert record.bot_id == challenger.id
    assert record.previous_champion_bot_id == champion.id


def test_campeon_en_deterioro_sin_aspirante_deja_la_categoria_vacante(db_session):
    db = db_session
    champion, _, _ = _make_bot(db, "Campeon solo")
    _sustain(db, champion, state="elite", since=NOW - timedelta(days=30), until=NOW - timedelta(days=5), z_full=2.5)
    run_champion_evaluation(db, now=NOW - timedelta(days=5))
    _report(db, champion, run_at=NOW, state="en_deterioro")

    run_champion_evaluation(db, now=NOW)
    record = db.query(ChampionRecord).filter_by(category=CATEGORY).order_by(ChampionRecord.decided_at.desc()).first()
    assert record.status == "vacated"
    assert record.bot_id is None


def test_cada_ejecucion_registra_una_fila_incluso_sin_cambios(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Estable")
    _sustain(db, bot, state="elite", since=NOW - timedelta(days=20), until=NOW, z_full=3.0)
    run_champion_evaluation(db, now=NOW)
    run_champion_evaluation(db, now=NOW + timedelta(days=1))
    rows = db.query(ChampionRecord).filter_by(category=CATEGORY).all()
    assert len(rows) == 2
    assert all(r.status in ("crowned", "unchanged") for r in rows)


def test_bot_archivado_nunca_es_campeon_pero_cuenta_como_deterioro_del_anterior(db_session):
    db = db_session
    champion, _, _ = _make_bot(db, "Campeon a archivar")
    _sustain(db, champion, state="elite", since=NOW - timedelta(days=30), until=NOW - timedelta(days=5), z_full=2.5)
    run_champion_evaluation(db, now=NOW - timedelta(days=5))
    archive_bot(db, champion.id, now=NOW)
    _report(db, champion, run_at=NOW, state="archivado")

    run_champion_evaluation(db, now=NOW)
    record = db.query(ChampionRecord).filter_by(category=CATEGORY).order_by(ChampionRecord.decided_at.desc()).first()
    assert record.status == "vacated"


def test_current_champions_devuelve_solo_la_ultima_fila_por_categoria(db_session):
    db = db_session
    bot, _, _ = _make_bot(db, "Unico")
    _sustain(db, bot, state="elite", since=NOW - timedelta(days=20), until=NOW, z_full=3.0)
    run_champion_evaluation(db, now=NOW)
    run_champion_evaluation(db, now=NOW + timedelta(days=1))
    rows = current_champions(db)
    matching = [r for r in rows if r.category == CATEGORY]
    assert len(matching) == 1
    assert matching[0].decided_at == NOW + timedelta(days=1)
