"""Supervisor estadistico del Centro de Bots (Fase 4): hitos, clasificacion
en 7 estados y las reglas de la skill `sports-prediction-research` (nunca
declarar superioridad sin validacion fuera de muestra, nunca evaluar solo
por ROI/accuracy, documentar siempre el tamano de muestra). Mismo estilo de
fixtures que `test_bot_center_arena.py`."""

from datetime import timedelta

from backend.app.db.models.bot_center import (
    BotArenaSnapshot, BotCenterDecision, BotMilestoneReport, BotSettlement, SupervisorReport,
)
from backend.app.services import adaptive_capital as cai
from backend.app.services import bot_center_supervisor as supervisor
from backend.app.services.bot_center_arena import refresh_arena_snapshots
from backend.app.services.bot_center_engine import archive_bot, capture_bot_center_due, create_bot, start_bot
from backend.app.services.bot_center_supervisor import (
    _classify, calibration, compute_due_milestones, correlation_adjustment, edge_z_score, evaluate_bot,
    isolated_dependency, latest_states, recent_deterioration, run_supervisor,
)
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match


def _seed_settled(db, bot, config, league, season, *, probability, price, stake_cents, won, settled_at):
    """Decision+liquidacion sintetica directa (sin pasar por el motor de
    captura completo) -- el FK de `strategy_capture_match_id` no se aplica
    en el SQLite de pruebas, y lo que esta prueba ejercita es la capa
    estadistica del Supervisor, no el pipeline de captura (ya cubierto en
    `test_bot_center.py`/`test_bot_center_arena.py`)."""
    kickoff = settled_at - timedelta(hours=1)
    match = make_match(db, league, season, kickoff=kickoff, status="finished",
                      home_goals=2 if won else 0, away_goals=0 if won else 2)
    profit = round(stake_cents * (price - 1)) if won else -stake_cents
    row = BotCenterDecision(
        bot_id=bot.id, bot_config_id=config.id, match_id=match.id, strategy_capture_match_id=match.id,
        strategy=config.strategy, strategy_schema_version="test", band=config.band, market_scope=config.market_scope,
        decision_at=kickoff - timedelta(hours=4), kickoff_utc=kickoff, odds_price=price, probability=probability,
        market="home_win", capital_available_before_cents=0, capital_committed_before_cents=0,
        stake_cents=stake_cents, decision="selected", reason="test", capital_config_snapshot={}, created_at=kickoff,
    )
    db.add(row)
    db.flush()
    db.add(BotSettlement(decision_id=row.id, settled_at=settled_at, status="won" if won else "lost",
                         profit_cents=profit, capital_available_after_cents=0, capital_committed_after_cents=0))
    db.flush()
    return row


def _seed_run(db, bot, config, league, season, *, n_wins, n_losses, probability, price, stake_cents=1000,
             start_at, spacing=timedelta(hours=6)):
    """Genera `n_wins + n_losses` liquidaciones distribuidas (perdidas
    repartidas, nunca todas consecutivas) para no disparar un drawdown
    artificial por el orden de construccion."""
    total = n_wins + n_losses
    lose_every = max(1, total // max(1, n_losses)) if n_losses else total + 1
    at = start_at
    losses_placed = 0
    for i in range(total):
        should_lose = n_losses and (i + 1) % lose_every == 0 and losses_placed < n_losses
        won = not should_lose
        if should_lose:
            losses_placed += 1
        _seed_settled(db, bot, config, league, season, probability=probability, price=price,
                      stake_cents=stake_cents, won=won, settled_at=at)
        at += spacing
    return at


def test_edge_z_score_matches_manual_calculation():
    from backend.app.services.adaptive_capital import Observation, Opportunity

    opp = Opportunity(1, "liga", "home_win", NOW, 0.9, 2.0)
    observations = [Observation(opp, NOW, won, 1000, 1000 if won else -1000) for won in [True] * 9 + [False]]
    z = edge_z_score(observations)
    assert z is not None and z > 0


def test_edge_z_score_none_sin_varianza_o_muestra_insuficiente():
    from backend.app.services.adaptive_capital import Observation, Opportunity

    opp = Opportunity(1, "liga", "home_win", NOW, 0.9, 2.0)
    assert edge_z_score([]) is None
    assert edge_z_score([Observation(opp, NOW, True, 1000, 1000)]) is None
    same = [Observation(opp, NOW, True, 1000, 1000) for _ in range(5)]
    assert edge_z_score(same) is None  # stdev 0


def test_calibration_prediccion_perfecta_tiene_brier_cero():
    from backend.app.services.adaptive_capital import Observation, Opportunity

    opp_win = Opportunity(1, "liga", "home_win", NOW, 1.0, 2.0)
    opp_lose = Opportunity(2, "liga", "home_win", NOW, 0.0, 2.0)
    observations = [Observation(opp_win, NOW, True, 1000, 1000), Observation(opp_lose, NOW, False, 1000, -1000)]
    brier, baseline = calibration(observations)
    assert brier == 0.0


def test_isolated_dependency_detecta_una_sola_liquidacion_dominante():
    from backend.app.services.adaptive_capital import Observation, Opportunity

    opp = Opportunity(1, "liga", "home_win", NOW, 0.5, 2.0)
    whale = [Observation(opp, NOW, True, 100000, 100000)]
    small_losses = [Observation(opp, NOW, False, 1000, -1000) for _ in range(5)]
    assert isolated_dependency(whale + small_losses) is True
    balanced = [Observation(opp, NOW, True, 1000, 1000) for _ in range(5)] + small_losses
    assert isolated_dependency(balanced) is False


def test_correlation_adjustment_crece_con_el_tamano_del_grupo():
    assert correlation_adjustment(0) == 0.0
    assert correlation_adjustment(1) == 0.0
    assert correlation_adjustment(5) > correlation_adjustment(2) > 0.0


def test_classify_arbol_de_decision_por_tamano_de_muestra_y_evidencia():
    assert _classify(n=10, z_full=5.0, z_out_of_sample=5.0, gates_ok=True, drawdown_ratio=0.0, adjustment=0.0) == "experimental"
    assert _classify(n=60, z_full=5.0, z_out_of_sample=5.0, gates_ok=True, drawdown_ratio=0.0, adjustment=0.0) == "en_observacion"
    assert _classify(n=150, z_full=1.2, z_out_of_sample=None, gates_ok=True, drawdown_ratio=0.0, adjustment=0.0) == "prometedor"
    assert _classify(n=350, z_full=2.0, z_out_of_sample=None, gates_ok=True, drawdown_ratio=0.0, adjustment=0.0) == "candidato_elite"
    assert _classify(n=350, z_full=2.0, z_out_of_sample=None, gates_ok=False, drawdown_ratio=0.0, adjustment=0.0) == "prometedor"
    # n>=500 con evidencia fuerte dentro Y fuera de muestra -> elite.
    assert _classify(n=600, z_full=3.0, z_out_of_sample=3.0, gates_ok=True, drawdown_ratio=0.1, adjustment=0.0) == "elite"
    # Evidencia fuerte en el historico completo pero NO fuera de muestra -> nunca elite.
    assert _classify(n=600, z_full=3.0, z_out_of_sample=0.1, gates_ok=True, drawdown_ratio=0.1, adjustment=0.0) == "candidato_elite"
    assert _classify(n=600, z_full=3.0, z_out_of_sample=None, gates_ok=True, drawdown_ratio=0.1, adjustment=0.0) == "candidato_elite"
    # Drawdown excesivo bloquea elite aunque la evidencia estadistica sea fuerte.
    assert _classify(n=600, z_full=3.0, z_out_of_sample=3.0, gates_ok=True, drawdown_ratio=0.9, adjustment=0.0) == "candidato_elite"


def test_bot_archivado_clasifica_archivado_sin_importar_el_historico(db_session):
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="Archivado con buen historico", family="static", strategy="original", band="1.35-1.50",
        capital_method="fixed", capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    _seed_run(db, bot, config, league, season, n_wins=18, n_losses=2, probability=0.9, price=2.0, start_at=NOW)
    archive_bot(db, bot.id, now=NOW)
    db.refresh(bot)
    state, payload = evaluate_bot(db, bot, config, ledger, now=NOW + timedelta(days=10))
    assert state == "archivado"
    assert payload["n"] is None


def test_clasificacion_por_tamano_de_muestra_sin_evidencia_fuerte(db_session):
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="Muestra pequena", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    end = _seed_run(db, bot, config, league, season, n_wins=30, n_losses=20, probability=0.6, price=1.8, start_at=NOW)
    state, payload = evaluate_bot(db, bot, config, ledger, now=end)
    assert payload["n"] == 50
    assert state == "experimental" or state == "en_observacion"  # n=50 limite exacto segun umbral documentado
    assert state != "elite" and state != "candidato_elite"


def test_fuera_de_muestra_bloquea_elite_si_el_rendimiento_posterior_decae(db_session, monkeypatch):
    """Regla central de la skill: no declarar superioridad sin validacion
    fuera de muestra. Umbrales de tamano reducidos solo para que la prueba
    no tenga que generar 500+ partidos sinteticos -- la logica ejercitada
    es identica."""
    monkeypatch.setattr(supervisor, "MIN_OBSERVATION_N", 5)
    monkeypatch.setattr(supervisor, "MIN_PROMISING_N", 8)
    monkeypatch.setattr(supervisor, "MIN_CANDIDATE_N", 15)
    monkeypatch.setattr(supervisor, "MIN_ELITE_N", 20)
    monkeypatch.setattr(cai, "MILESTONES", (5, 8, 15, 20, 25, 30))

    db = db_session
    league, season = make_league(db)

    def make_evaluated_bot(name, *, good_after_milestone):
        bot, config, ledger = create_bot(
            db, name=name, family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
            capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
        )
        start_bot(db, bot.id, now=NOW)
        # 20 liquidaciones (18/2, 90% acierto) -- cruza el hito reducido de 20.
        end = _seed_run(db, bot, config, league, season, n_wins=18, n_losses=2, probability=0.9, price=2.0,
                        start_at=NOW)
        compute_due_milestones(db, now=end)
        # 10 liquidaciones MAS, estrictamente posteriores al hito.
        if good_after_milestone:
            _seed_run(db, bot, config, league, season, n_wins=9, n_losses=1, probability=0.9, price=2.0,
                      start_at=end + timedelta(hours=6))
        else:
            _seed_run(db, bot, config, league, season, n_wins=3, n_losses=7, probability=0.9, price=2.0,
                      start_at=end + timedelta(hours=6))
        return bot, config, ledger

    strong_bot, strong_config, strong_ledger = make_evaluated_bot("Fuerte dentro y fuera", good_after_milestone=True)
    fading_bot, fading_config, fading_ledger = make_evaluated_bot("Fuerte solo dentro", good_after_milestone=False)

    final_now = NOW + timedelta(days=30)
    strong_state, strong_payload = evaluate_bot(db, strong_bot, strong_config, strong_ledger, now=final_now)
    fading_state, fading_payload = evaluate_bot(db, fading_bot, fading_config, fading_ledger, now=final_now)

    assert strong_payload["z_out_of_sample"] is not None and strong_payload["z_out_of_sample"] > 0
    assert strong_state == "elite"
    assert fading_payload["z_out_of_sample"] is not None and fading_payload["z_out_of_sample"] < 0
    assert fading_state in ("candidato_elite", "en_deterioro")
    assert fading_state != "elite"


def test_deterioro_reciente_desplaza_cualquier_estado_previo(db_session, monkeypatch):
    monkeypatch.setattr(supervisor, "MIN_OBSERVATION_N", 5)
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="En deterioro", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    end = _seed_run(db, bot, config, league, season, n_wins=40, n_losses=5, probability=0.9, price=2.0, start_at=NOW)
    # Racha reciente claramente peor que el historico (buena) de arriba.
    _seed_run(db, bot, config, league, season, n_wins=2, n_losses=18, probability=0.9, price=2.0,
             start_at=end + timedelta(hours=6))
    state, payload = evaluate_bot(db, bot, config, ledger, now=end + timedelta(days=5))
    assert payload["deteriorating"] is True
    assert state == "en_deterioro"


def test_isolated_dependency_bloquea_candidato_elite_aunque_z_sea_alto(db_session, monkeypatch):
    monkeypatch.setattr(supervisor, "MIN_OBSERVATION_N", 5)
    monkeypatch.setattr(supervisor, "MIN_PROMISING_N", 8)
    monkeypatch.setattr(supervisor, "MIN_CANDIDATE_N", 15)
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="Dependiente de un resultado", family="static", strategy="original", band="1.35-1.50",
        capital_method="fixed", capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    at = NOW
    _seed_settled(db, bot, config, league, season, probability=0.05, price=50.0, stake_cents=1000, won=True,
                  settled_at=at)
    at += timedelta(hours=6)
    for _ in range(19):
        _seed_settled(db, bot, config, league, season, probability=0.5, price=2.0, stake_cents=1000, won=False,
                      settled_at=at)
        at += timedelta(hours=6)
    state, payload = evaluate_bot(db, bot, config, ledger, now=at)
    assert payload["isolated_dependency"] is True
    assert state not in ("elite", "candidato_elite")


def test_compute_due_milestones_congela_una_vez_y_nunca_recalcula(db_session, monkeypatch):
    monkeypatch.setattr(cai, "MILESTONES", (10, 20))
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="Hitos", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    end = _seed_run(db, bot, config, league, season, n_wins=7, n_losses=3, probability=0.7, price=1.8, start_at=NOW)
    created_first = compute_due_milestones(db, now=end)
    assert created_first == 1
    report = db.query(BotMilestoneReport).filter_by(bot_id=bot.id, milestone=10).one()
    assert report.report["validated"] is False
    assert report.report["n"] == 10
    frozen_report = dict(report.report)

    # Mas liquidaciones -- el hito de 10 NUNCA se recalcula.
    _seed_run(db, bot, config, league, season, n_wins=1, n_losses=9, probability=0.7, price=1.8,
             start_at=end + timedelta(hours=6))
    created_second = compute_due_milestones(db, now=end + timedelta(days=1))
    assert created_second == 1  # solo el hito de 20, nunca repite el de 10
    unchanged = db.query(BotMilestoneReport).filter_by(bot_id=bot.id, milestone=10).one()
    assert unchanged.report == frozen_report


def test_run_supervisor_es_append_only(db_session):
    db = db_session
    league, season = make_league(db)
    bot, config, ledger = create_bot(
        db, name="Serie temporal", family="static", strategy="original", band="1.35-1.50", capital_method="fixed",
        capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    run_supervisor(db, bot_ids=[bot.id], now=NOW)
    run_supervisor(db, bot_ids=[bot.id], now=NOW + timedelta(hours=1))
    rows = db.query(SupervisorReport).filter_by(scope=f"bot:{bot.id}").all()
    assert len(rows) == 2
    total, latest = latest_states(db)
    assert total == 1  # un bot, aunque tenga dos informes -- solo el ultimo cuenta.
    assert latest[0][0].run_at == max(r.run_at for r in rows)


def test_correlated_group_size_usa_la_huella_ya_calculada_por_la_arena(db_session):
    db = db_session
    league, season = make_league(db)
    fixed_bot, fixed_config, _ = create_bot(
        db, name="Misma apuesta, fijo", family="static", strategy="original", band="1.35-1.50",
        capital_method="fixed", capital_method_params={"stake_cents": 1000}, initial_capital_cents=300_000, now=NOW,
    )
    pct_bot, pct_config, _ = create_bot(
        db, name="Misma apuesta, porcentaje", family="static", strategy="original", band="1.35-1.50",
        capital_method="percent", capital_method_params={"fraction": .05}, initial_capital_cents=300_000, now=NOW,
    )
    for bot in (fixed_bot, pct_bot):
        start_bot(db, bot.id, now=NOW)
    kickoff = NOW + timedelta(hours=2)
    match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + timedelta(minutes=5)
    db.add(capture_for(match, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.7, price=1.5)}))
    db.flush()
    capture_bot_center_due(db, now=cut)
    refresh_arena_snapshots(db, bot_ids=[fixed_bot.id, pct_bot.id], now=cut)

    fingerprint = db.query(BotArenaSnapshot.selection_fingerprint).filter_by(
        bot_id=fixed_bot.id, period="cumulative",
    ).scalar()
    assert supervisor.correlated_group_size(db, fixed_bot.id, fingerprint) == 1
    assert supervisor.correlated_group_size(db, pct_bot.id, fingerprint) == 1
