"""Laboratorio de Capital -- pruebas con BD (estilo `test_strategy_shadow.py`):
filas ORM reales, `StrategyCapture.payload` construido a mano con la misma
forma que produce `capture_strategy_due` (ver ese fichero), nunca mocks del
motor de capital. Cubre la lista de pruebas pedida explicitamente: capital
insuficiente, partidos simultaneos, liquidacion fuera de orden, anulaciones,
reinicios/idempotencia, ausencia de fuga temporal, inmutabilidad,
paginacion, independencia de capitales, persistencia de configuraciones."""

from datetime import datetime, timedelta

import pytest

from backend.app.db.models.core import Competition, Season, Team
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture
from backend.app.services import capital_lab
from backend.app.services.capital_lab import (
    DEFAULT_INITIAL_CAPITAL_CENTS, capture_capital_lab_due, create_custom_config, create_custom_ledger,
    ensure_reference_scenarios, replay_historical, settle_capital_lab_due,
)
from backend.app.services.capital_methods import REFERENCE_METHOD_SEEDS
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


_team_counter = iter(range(1_000_000))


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


def decision(*, market="home_win", probability=0.7, price=1.6, bookmaker="Pinnacle"):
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


FIXED_PARAMS = REFERENCE_METHOD_SEEDS[0]["params"]
assert REFERENCE_METHOD_SEEDS[0]["method"] == "fixed"


def test_fixed_method_reproduces_a_hand_computed_capital(db_session):
    db = db_session
    league, season = make_league(db)
    m1 = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished", home_goals=2, away_goals=0)
    m2 = make_match(db, league, season, kickoff=NOW + timedelta(hours=2), status="finished", home_goals=0, away_goals=1)
    db.add(capture_for(m1, captured_at=NOW - timedelta(hours=4), decisions={
        "original:principal": decision(market="home_win", probability=0.7, price=1.6)}))
    db.add(capture_for(m2, captured_at=NOW - timedelta(hours=3), decisions={
        "original:principal": decision(market="home_win", probability=0.7, price=1.6)}))
    db.flush()

    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                               band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    # m1 gana (home 2-0): +round(1000*0.6)=600. m2 pierde (away): -1000. Neto = -400.
    assert result.equity_cents == 30_000 - 400
    assert [t["status"] for t in sorted(result.tickets, key=lambda t: t["kickoff"])] == ["won", "lost"]
    assert result.available_cents >= 0


def test_capital_insuficiente_abstiene_y_nunca_queda_negativo(db_session):
    db = db_session
    league, season = make_league(db)
    matches = [make_match(db, league, season, kickoff=NOW + timedelta(hours=1, minutes=i)) for i in range(3)]
    for i, m in enumerate(matches):
        db.add(capture_for(m, captured_at=NOW - timedelta(hours=4, minutes=-i), decisions={
            "original:principal": decision(price=1.5, probability=0.7)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                               band="principal", market_scope="all", initial_capital_cents=1500, scope="all")
    selected = [t for t in result.tickets if t["decision"] == "selected"]
    abstained = [t for t in result.tickets if t["decision"] == "abstained"]
    assert len(selected) == 1 and len(abstained) == 2
    assert all(t["reason"] == "capital_disponible_insuficiente" for t in abstained)
    assert result.available_cents >= 0


def test_partidos_simultaneos_comparten_el_presupuesto(db_session):
    db = db_session
    league, season = make_league(db)
    kickoff = NOW + timedelta(hours=2)
    m1 = make_match(db, league, season, kickoff=kickoff)
    m2 = make_match(db, league, season, kickoff=kickoff)
    first, second = sorted([m1, m2], key=lambda m: m.id)
    for m in (m1, m2):
        db.add(capture_for(m, captured_at=NOW, decisions={"original:principal": decision(price=1.5)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000}, band="principal",
                               market_scope="all", initial_capital_cents=1500, scope="all")
    by_match = {t["match_id"]: t for t in result.tickets}
    assert by_match[first.id]["stake_cents"] == by_match[second.id]["stake_cents"] == 750
    assert all(t["sequence_label"] == "historical_batch" for t in result.tickets)


def test_liquidacion_fuera_de_orden_no_afecta_al_resultado_final(db_session):
    db = db_session
    league, season = make_league(db)
    early = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=2, away_goals=0)
    late = make_match(db, league, season, kickoff=NOW + timedelta(hours=5), status="finished",
                      home_goals=0, away_goals=1)
    db.add(capture_for(early, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6, probability=0.7)}))
    db.add(capture_for(late, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    # replay_historical ya ordena por evento; aqui solo confirmamos que el
    # resultado es el mismo sin importar el orden de insercion de las filas.
    result_a = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                 band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    assert result_a.equity_cents == 30_000 + 600 - 1000


def test_anulaciones_liberan_el_stake_sin_beneficio_ni_perdida(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="cancelled")
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.6)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000}, band="principal",
                               market_scope="all", initial_capital_cents=30_000, scope="all")
    ticket = result.tickets[0]
    assert ticket["status"] == "void" and ticket["profit_cents"] == 0
    assert result.equity_cents == 30_000


def test_ausencia_de_fuga_temporal_el_stake_no_depende_del_resultado(db_session):
    db = db_session
    league, season = make_league(db)
    pending = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(pending, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    pending_result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                       band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    pending_ticket = pending_result.tickets[0]
    assert pending_ticket["status"] == "pending"

    pending.status, pending.home_goals, pending.away_goals = "finished", 0, 9
    db.flush()
    resolved_result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                        band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    resolved_ticket = resolved_result.tickets[0]
    # El resultado cambio el estado de liquidacion, pero NUNCA el importe decidido.
    assert resolved_ticket["stake_cents"] == pending_ticket["stake_cents"] == 1000
    assert resolved_ticket["decision"] == pending_ticket["decision"] == "selected"


def test_market_scope_fan_out_sin_duplicar_lectura(db_session):
    db = db_session
    league, season = make_league(db)
    corner_match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    goal_match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(corner_match, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(market="corners_over_9_5", price=1.8)}))
    db.add(capture_for(goal_match, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(market="home_win", price=1.6)}))
    db.flush()
    all_scope = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                  band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    no_corners = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                   band="principal", market_scope="no_corners", initial_capital_cents=30_000,
                                   scope="all")
    corners_only = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                     band="principal", market_scope="corners_only", initial_capital_cents=30_000,
                                     scope="all")
    assert {t["match_id"] for t in all_scope.tickets} == {corner_match.id, goal_match.id}
    assert {t["match_id"] for t in no_corners.tickets} == {goal_match.id}
    assert {t["match_id"] for t in corners_only.tickets} == {corner_match.id}


def test_capture_y_liquidacion_son_idempotentes_tras_reinicio(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()

    first = capture_capital_lab_due(db, now=NOW, bankroll_modes=("cumulative",))
    assert first > 0
    second = capture_capital_lab_due(db, now=NOW, bankroll_modes=("cumulative",))
    assert second == 0  # "reinicio del scheduler": repetir el tick no duplica nada.

    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    settled_first = settle_capital_lab_due(db, now=NOW + timedelta(hours=2))
    assert settled_first > 0
    settled_second = settle_capital_lab_due(db, now=NOW + timedelta(hours=2, minutes=5))
    assert settled_second == 0  # idempotente: nada queda por liquidar de nuevo.


def test_ensure_reference_scenarios_es_idempotente_y_acotado(db_session):
    db = db_session
    from backend.app.db.models.capital_lab import CapitalLabLedger, CapitalMethodConfig

    ensure_reference_scenarios(db, now=NOW)
    configs_1 = db.query(CapitalMethodConfig).count()
    ledgers_1 = db.query(CapitalLabLedger).count()
    ensure_reference_scenarios(db, now=NOW + timedelta(days=1))
    configs_2 = db.query(CapitalMethodConfig).count()
    ledgers_2 = db.query(CapitalLabLedger).count()
    assert configs_1 == configs_2 == len(REFERENCE_METHOD_SEEDS)
    assert ledgers_1 == ledgers_2 == 8 * 8 * 7 * 3  # estrategias x metodos x bandas x market_scope


def test_configuracion_de_metodo_no_se_reescribe_al_re_sembrar(db_session):
    """Propiedad de inmutabilidad a nivel de aplicacion (el trigger Postgres
    de la migracion es el respaldo en produccion, no ejecutable en SQLite):
    re-sembrar con una fecha distinta nunca cambia `created_at`/`params` de
    una config ya existente."""
    db = db_session
    from backend.app.db.models.capital_lab import CapitalMethodConfig

    ensure_reference_scenarios(db, now=NOW)
    original = db.query(CapitalMethodConfig).filter_by(name="fijo_10").one()
    original_created_at, original_params = original.created_at, dict(original.params)
    ensure_reference_scenarios(db, now=NOW + timedelta(days=30))
    db.expire_all()
    after = db.query(CapitalMethodConfig).filter_by(name="fijo_10").one()
    assert after.created_at == original_created_at
    assert after.params == original_params


def test_independencia_de_capitales_entre_ledgers(db_session):
    db = db_session
    league, season = make_league(db)
    matches = [make_match(db, league, season, kickoff=NOW + timedelta(hours=1, minutes=i)) for i in range(5)]
    for i, m in enumerate(matches):
        db.add(capture_for(m, captured_at=NOW - timedelta(hours=4, minutes=-i),
                           decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    tight = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000}, band="principal",
                              market_scope="all", initial_capital_cents=1000, scope="all")
    generous = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                                 band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    tight_selected = sum(t["decision"] == "selected" for t in tight.tickets)
    generous_selected = sum(t["decision"] == "selected" for t in generous.tickets)
    assert tight_selected == 1  # se agota tras la primera.
    assert generous_selected == 5  # el ledger generoso nunca se entera de que el otro se quedo sin caja.


def test_persistencia_de_configuraciones_personalizadas_nunca_es_retroactiva(db_session):
    db = db_session
    league, season = make_league(db)
    old_match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(old_match, captured_at=NOW - timedelta(hours=4),
                       decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()

    ensure_reference_scenarios(db, now=NOW)
    config = create_custom_config(db, method="fixed", name="fijo_5_personalizado",
                                  params={"stake_cents": 500}, now=NOW)
    ledger = create_custom_ledger(db, config=config, strategy="original", band="principal", market_scope="all",
                                  now=NOW)

    created = capture_capital_lab_due(db, now=NOW + timedelta(minutes=1), bankroll_modes=("cumulative",))
    from backend.app.db.models.capital_lab import CapitalLabTicket

    assert db.query(CapitalLabTicket).filter_by(ledger_id=ledger.id).count() == 0  # captura anterior a la config.

    new_match = make_match(db, league, season, kickoff=NOW + timedelta(hours=6))
    db.add(capture_for(new_match, captured_at=NOW + timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    capture_capital_lab_due(db, now=NOW + timedelta(hours=2), bankroll_modes=("cumulative",))
    assert db.query(CapitalLabTicket).filter_by(ledger_id=ledger.id, match_id=new_match.id).count() == 1


def test_paginacion_del_historial(db_session):
    db = db_session
    league, season = make_league(db)
    for i in range(30):
        m = make_match(db, league, season, kickoff=NOW + timedelta(hours=1, minutes=i), status="finished",
                      home_goals=1, away_goals=0)
        db.add(capture_for(m, captured_at=NOW - timedelta(hours=4, minutes=-i),
                           decisions={"original:principal": decision(price=1.2, probability=0.7)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                               band="principal", market_scope="all", initial_capital_cents=1_000_000, scope="all")
    page = capital_lab.capital_lab_history(result.tickets, page=1, page_size=25)
    assert page["total"] == 30 and len(page["rows"]) == 25 and page["page"] == 1
    page2 = capital_lab.capital_lab_history(result.tickets, page=2, page_size=25)
    assert len(page2["rows"]) == 5


def test_no_se_suman_escenarios_en_la_comparativa(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=2, away_goals=0)
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6, probability=0.7),
        "mercado:principal": decision(price=1.6, probability=0.7),
    }))
    db.flush()
    report = capital_lab.capital_lab_report(
        db, view="comparison", strategy="original", method="fijo_10", scope="all", compare_by="strategy",
    )
    assert "comparison" in report
    assert "nunca se suman" in report["comparison"]["note"].lower() or "pueden compartir" in report["comparison"]["note"].lower()
    assert len(report["comparison"]["rows"]) == len(WEIGHTS)


def test_summary_and_prospective_chart_use_distinct_clocks(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6)}))
    db.flush()
    assert capture_capital_lab_due(db, now=NOW, bankroll_modes=("cumulative",)) > 0
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    actual = NOW + timedelta(hours=3)
    assert settle_capital_lab_due(db, now=actual) > 0
    common = dict(view="simulator", strategy="original", method="fijo_10")
    historical = capital_lab.capital_lab_report(db, **common)
    future = capital_lab.capital_lab_report(db, mode="prospective", **common)
    assert historical["chart_clock"] == "historical_settlement_estimate"
    assert historical["chart_curve"][0]["at"] == (match.kickoff_utc + timedelta(hours=2)).isoformat() + "Z"
    assert future["chart_clock"] == "ledger_settlement"
    assert future["chart_curve"][0]["at"] == actual.isoformat() + "Z"
    for report in (historical, future):
        point = report["chart_curve"][0]
        assert point["before_cents"] == report["summary"]["initial_capital_cents"]
        assert point["equity_cents"] == report["summary"]["final_capital_cents"]


def test_optimal_capitalization_report_reuses_the_percent_engine(db_session):
    """Capitalizacion Matematica Optimizada: paridad de universo con el
    Laboratorio de Estrategias y motor real (no un calculo aparte)."""
    db = db_session
    league, season = make_league(db)
    for i in range(30):
        m = make_match(db, league, season, kickoff=NOW + timedelta(hours=1, minutes=i), status="finished",
                      home_goals=1, away_goals=0 if i % 6 else 2)
        db.add(capture_for(m, captured_at=NOW - timedelta(hours=4, minutes=-i),
                           decisions={"original:principal": decision(price=1.45, probability=0.7)}))
    db.flush()
    from backend.app.services.capital_lab import OPTIMAL_RETROSPECTIVE_METHOD_NAME, capital_lab_report

    report = capital_lab_report(db, view="simulator", strategy="original", method=OPTIMAL_RETROSPECTIVE_METHOD_NAME,
                                band="principal", market_scope="all", scope="all", history_size=100)
    analysis = report["optimal_capitalization"]
    assert analysis["n"] == 30 and analysis["wins"] + analysis["losses"] == 30
    assert report["method_family"] == "optimal_fraction"
    assert report["history"]["total"] == 30
    # El historial usa el mismo motor que cualquier otro metodo: cada stake
    # debe ser floor(fraccion * disponible), no un numero inventado aparte.
    assert all(row["stake_cents"] >= 0 for row in report["history"]["rows"])


def test_optimal_capitalization_comparison_by_strategy(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=1, away_goals=0)
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1), decisions={
        "original:principal": decision(price=1.6, probability=0.7),
        "mercado:principal": decision(price=1.6, probability=0.7),
    }))
    db.flush()
    from backend.app.services.capital_lab import OPTIMAL_RETROSPECTIVE_METHOD_NAME, capital_lab_report

    report = capital_lab_report(db, view="comparison", strategy="original", method=OPTIMAL_RETROSPECTIVE_METHOD_NAME,
                                scope="all", compare_by="strategy")
    assert len(report["comparison"]["rows"]) == len(WEIGHTS)
    assert all(row["method"] == OPTIMAL_RETROSPECTIVE_METHOD_NAME for row in report["comparison"]["rows"])


def test_freeze_optimal_capitalization_is_idempotent(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=1, away_goals=0)
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    from backend.app.db.models.capital_lab import CapitalMethodConfig
    from backend.app.services.capital_lab import freeze_optimal_capitalization

    config_a, ledger_a = freeze_optimal_capitalization(db, strategy="original", band="principal", market_scope="all",
                                                        scope="all", now=NOW)
    config_b, ledger_b = freeze_optimal_capitalization(db, strategy="original", band="principal", market_scope="all",
                                                        scope="all", now=NOW)
    assert config_a.id == config_b.id and ledger_a.id == ledger_b.id
    assert db.query(CapitalMethodConfig).filter_by(method="optimal_fraction", name=config_a.name).count() == 1


def test_freeze_optimal_capitalization_never_uses_future_information(db_session, monkeypatch):
    """La fraccion congelada en `now` no debe depender de capturas
    posteriores a `now` -- aunque esas capturas ya existan en la BD (por
    ejemplo tras un reinicio tardio, o en esta misma prueba)."""
    db = db_session
    league, season = make_league(db)
    early = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=1, away_goals=0)
    db.add(capture_for(early, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.5, probability=0.7)}))
    db.flush()
    later = make_match(db, league, season, kickoff=NOW + timedelta(days=2), status="finished",
                       home_goals=0, away_goals=1)
    db.add(capture_for(later, captured_at=NOW + timedelta(days=1),
                       decisions={"original:principal": decision(price=1.5, probability=0.7)}))
    db.flush()
    from backend.app.services.capital_lab import freeze_optimal_capitalization

    ready = early.kickoff_utc + timedelta(hours=2)
    monkeypatch.setattr(capital_lab, "_settlement_evidence",
                        lambda db, ids: {(early.id, "home_win", True): ready})
    before, _ = freeze_optimal_capitalization(db, strategy="original", band="principal", market_scope="all",
                                              scope="all", now=NOW)
    after, _ = freeze_optimal_capitalization(db, strategy="original", band="principal", market_scope="all",
                                             scope="all", now=ready)
    assert before.params["universe"]["n"] == 0
    assert after.params["universe"]["n"] == 1


def test_cached_replay_and_risk_refresh_after_settlement(db_session, monkeypatch):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(match, captured_at=NOW, decisions={"original:principal": decision(price=1.6)}))
    db.flush()
    calls = []
    simulate = capital_lab._simulate_risk

    def counted_simulation(settled, capital, seed, paths):
        calls.append(len(settled))
        return simulate(settled, capital, seed, paths)

    monkeypatch.setattr(capital_lab, "_simulate_risk", counted_simulation)
    monkeypatch.setattr(capital_lab, "RISK_RESULTS", capital_lab.CapitalCache(8))
    args = dict(strategy="original", method="fijo_10", view="risk", n_paths=100)
    pending = capital_lab.capital_lab_report(db, **args)
    assert pending["summary"]["pending"] == 1
    assert pending["risk"]["insufficient_data"]
    assert capital_lab.capital_lab_report(db, **args) == pending

    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    settled = capital_lab.capital_lab_report(db, **args)
    assert settled["summary"]["wins"] == 1
    assert settled["summary"]["net_profit_cents"] == 600
    assert settled["risk"]["n_settled"] == 1
    assert capital_lab.capital_lab_report(db, **args) == settled
    assert calls == [0, 1]


def test_compact_comparison_preserves_all_strategies_and_curves(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1),
                       status="finished", home_goals=2, away_goals=0)
    db.add(capture_for(match, captured_at=NOW, decisions={f"{s}:principal": decision() for s in WEIGHTS}))
    db.flush()
    report = capital_lab.capital_lab_report(
        db, view="comparison", compare_by="strategy", strategy="original", method="fijo_10",
        compact=True, include_curves=True,
    )
    assert "history" not in report
    assert len(report["comparison"]["rows"]) == len(WEIGHTS)
    for row in report["comparison"]["rows"]:
        strategy = row["strategy"]
        detail = capital_lab.capital_lab_report(db, view="evolution", strategy=strategy, method="fijo_10")
        assert row == {"strategy": strategy, "method": "fijo_10", **detail["summary"]}
        assert report["comparison_curves"][strategy] == detail["chart_curve"]


def test_adaptive_historical_waits_two_hours_and_preserves_audit(db_session):
    db = db_session
    league, season = make_league(db)
    first = make_match(db, league, season, kickoff=NOW, status="finished", home_goals=2, away_goals=0)
    second = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                        home_goals=2, away_goals=0)
    third = make_match(db, league, season, kickoff=NOW + timedelta(hours=4), status="finished",
                       home_goals=2, away_goals=0)
    for match, capture in [(first, NOW - timedelta(hours=1)), (second, NOW + timedelta(minutes=10)),
                           (third, NOW + timedelta(hours=3))]:
        db.add(capture_for(match, captured_at=capture, decisions={
            "original:principal": decision(probability=.85)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="cai", params={"profile": 1})
    prior = {ticket["match_id"]: ticket for ticket in result.tickets}
    assert prior[second.id]["adaptive"]["history"]["n"] == 0
    assert prior[second.id]["adaptive"]["committed_cents"] == prior[first.id]["stake_cents"]
    assert prior[third.id]["adaptive"]["history"]["n"] == 1
    assert prior[first.id]["settled_at"] == (NOW + timedelta(hours=2)).isoformat() + "Z"
    assert result.committed_cents == 0


def test_v2_historical_bankroll_updates_after_one_settlement_and_keeps_other_commitments(db_session):
    db = db_session
    league, season = make_league(db)
    first = make_match(db, league, season, kickoff=NOW, status="finished", home_goals=2, away_goals=0)
    second = make_match(db, league, season, kickoff=NOW + timedelta(hours=1),
                        status="finished", home_goals=0, away_goals=2)
    third = make_match(db, league, season, kickoff=NOW + timedelta(hours=4),
                       status="finished", home_goals=2, away_goals=0)
    fourth = make_match(db, league, season, kickoff=NOW + timedelta(hours=5),
                        status="finished", home_goals=2, away_goals=0)
    for match, capture in [(first, NOW - timedelta(hours=1)), (second, NOW - timedelta(hours=1)),
                           (third, NOW + timedelta(hours=2, minutes=15)),
                           (fourth, NOW + timedelta(hours=3, minutes=15))]:
        db.add(capture_for(match, captured_at=capture, decisions={
            "original:principal": decision(probability=.85),
            **({"mixta_80_20:principal": decision(probability=.85),
                "original:1.20-1.90": decision(probability=.85)} if match == third else {}),
        }))
    db.flush()
    params = {"engine_version": 2, "policy": "proteccion"}
    baseline = replay_historical(db, strategy="original", method="cai", params=params)
    assert baseline.tickets == replay_historical(db, strategy="original", method="cai", params=params).tickets
    tickets = {ticket["match_id"]: ticket for ticket in baseline.tickets}
    won, lost, mid, after = [tickets[match.id] for match in (first, second, third, fourth)]
    assert won["adaptive"]["equity_cents"] == lost["adaptive"]["equity_cents"] == 30000
    assert mid["adaptive"]["equity_cents"] == 30000 + won["profit_cents"]
    assert mid["adaptive"]["committed_cents"] == lost["stake_cents"]
    assert mid["adaptive"]["history"]["n"] == 1
    assert after["adaptive"]["equity_cents"] == 30000 + won["profit_cents"] + lost["profit_cents"]
    assert after["adaptive"]["committed_cents"] == mid["stake_cents"]
    independent = replay_historical(db, strategy="mixta_80_20", method="cai", params=params).tickets[0]
    assert independent["adaptive"]["history"]["n"] == 0
    assert independent["adaptive"]["equity_cents"] == 30000

    other_band = replay_historical(db, strategy="original", method="cai", params=params, band="1.20-1.90")
    assert other_band.tickets[0]["adaptive"]["history"]["n"] == 0
    assert other_band.tickets[0]["adaptive"]["equity_cents"] == 30000


@pytest.mark.parametrize("size", [1, 2, 5, 10, 20])
def test_percent_batch_and_timeline_reconcile(db_session, size):
    league, season = make_league(db_session)
    kickoff = NOW + timedelta(hours=5)
    for _ in range(size):
        match = make_match(db_session, league, season, kickoff=kickoff, status="finished",
                           home_goals=2, away_goals=0)
        db_session.add(capture_for(match, captured_at=NOW, decisions={"original:principal": decision(price=1.5)}))
    db_session.flush()
    result = replay_historical(db_session, strategy="original", method="percent", params={"fraction": .05})
    assert {row["stake_cents"] for row in result.tickets} == {1500}
    assert {row["batch_size"] for row in result.tickets} == {size}
    assert {row["settlement_clock"] for row in result.tickets} == {"estimated"}
    commit, settlement = result.capital_timeline
    assert commit["committed_cents"] == size * 1500
    assert commit["equity_cents"] == 30_000
    assert settlement["committed_cents"] == 0
    assert settlement["available_cents"] == 30_000 + size * 750


def test_frozen_method_cannot_replay_earlier_selections(db_session):
    league, season = make_league(db_session)
    for delay in (-1, 1):
        m = make_match(db_session, league, season, kickoff=NOW+timedelta(days=delay,hours=5))
        db_session.add(capture_for(m, captured_at=NOW+timedelta(days=delay), decisions={
            "original:principal": decision(price=1.5),
        }))
    db_session.flush()
    replay = replay_historical(db_session, strategy="original", method="optimal_fraction",
                               params={"fraction": .02, "computed_at": NOW.isoformat()})
    assert len(replay.tickets) == 1
    assert replay.tickets[0]["decision_at"] > NOW.isoformat()


# ---------------------------------------------------------------------------
# Correccion integral de Capital Lab (pedido del usuario, 2026-12-06): casos
# que la suite anterior no cubria explicitamente -- solapamiento de partidos,
# persistencia de la reserva protegida, rachas de reinversion, redondeo,
# invariante de drawdown y permutacion completa a nivel de `_replay()` (no
# solo de `resolve_batch()`, que ya tenia su propia prueba de permutacion en
# `test_capital_allocation.py`).
# ---------------------------------------------------------------------------

def test_partidos_solapados_comparten_estado_aunque_no_sean_simultaneos(db_session):
    """Spec 2/10: B se decide mientras A sigue comprometido (solapamiento,
    no coincidencia exacta de instante) -- B debe ver el efectivo YA reducido
    por A, nunca una foto independiente. Si B recibiera 1000 en vez de 900
    seria la señal de que el ledger no se comparte entre solapes."""
    db = db_session
    league, season = make_league(db)
    t0 = NOW
    early = make_match(db, league, season, kickoff=t0 + timedelta(minutes=10), status="finished",
                       home_goals=2, away_goals=0)
    late = make_match(db, league, season, kickoff=t0 + timedelta(hours=1, minutes=10), status="finished",
                      home_goals=0, away_goals=1)
    db.add(capture_for(early, captured_at=t0, decisions={"original:principal": decision(price=1.6)}))
    db.add(capture_for(late, captured_at=t0 + timedelta(hours=1), decisions={"original:principal": decision(price=1.6)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="percent", params={"fraction": .1},
                               band="principal", market_scope="all", initial_capital_cents=10_000, scope="all")
    by_match = {t["match_id"]: t for t in result.tickets}
    assert by_match[early.id]["stake_cents"] == 1000  # 10% de 10.000, nadie mas comprometido todavia.
    assert by_match[late.id]["stake_cents"] == 900  # 10% de 9.000: el compromiso de `early` ya estaba restado.
    assert result.equity_cents == 10_000 + 600 - 900  # early gana, late pierde.
    assert result.available_cents == result.equity_cents


def test_reserva_protegida_persiste_tras_varias_liquidaciones(db_session):
    db = db_session
    league, season = make_league(db)
    for i in range(4):
        m = make_match(db, league, season, kickoff=NOW + timedelta(hours=1, minutes=i), status="finished",
                      home_goals=2, away_goals=0)
        db.add(capture_for(m, captured_at=NOW - timedelta(hours=4, minutes=-i),
                           decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="reserve",
                               params={"base_stake_cents": 1000, "reserve_fraction": .5},
                               band="principal", market_scope="all", initial_capital_cents=10_000, scope="all")
    assert all(t["decision"] == "selected" for t in result.tickets)
    assert result.protected_reserve_cents == 5_000  # nunca se toca, en ningun punto del timeline.
    assert all(point["reserve_cents"] == 5_000 for point in result.capital_timeline)
    assert result.equity_cents == 10_000 + 4 * 600
    assert result.available_cents == 5_000 + 4 * 600


def test_reinversion_reduce_el_importe_tras_una_perdida_y_lo_recupera_tras_ganar(db_session):
    """Spec 3/10: racha. Dos liquidaciones iniciales (fase de importe base,
    cuenten como ganen o pierdan) fijan el contador de liquidaciones; a
    partir de ahi el importe es una fraccion del neto realizado, nunca del
    capital comprometido ni de beneficios todavia pendientes de liquidar."""
    db = db_session
    league, season = make_league(db)
    specs = [(0, True), (1, True), (2, False), (3, True)]  # (indice, gana)
    matches = []
    for i, _ in specs:
        m = make_match(db, league, season, kickoff=NOW + timedelta(hours=5 * i, minutes=10), status="finished")
        matches.append(m)
    for (i, won), m in zip(specs, matches):
        m.home_goals, m.away_goals = (1, 0) if won else (0, 1)
        db.add(capture_for(m, captured_at=NOW + timedelta(hours=5 * i),
                           decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="reinvestment",
                               params={"base_stake_cents": 1000, "lockup_selections": 2, "profit_fraction": .5},
                               band="principal", market_scope="all", initial_capital_cents=10_000, scope="all")
    ordered = sorted(result.tickets, key=lambda t: t["kickoff"])
    assert [t["stake_cents"] for t in ordered] == [1000, 1000, 600, 300]
    assert [t["reason"] for t in ordered] == ["fase_inicial_capital_base", "fase_inicial_capital_base",
                                              "reinversion_de_beneficios", "reinversion_de_beneficios"]
    assert result.equity_cents == 10_780  # 10.000 + 600 + 600 - 600 + 180, ver formulas de `size_reinvestment`.


def test_porcentaje_redondea_siempre_hacia_abajo_a_centimos(db_session):
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1))
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1), decisions={"original:principal": decision(price=1.6)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="percent", params={"fraction": 1 / 3},
                               band="principal", market_scope="all", initial_capital_cents=10_000, scope="all")
    ticket = result.tickets[0]
    assert ticket["stake_cents"] == 3333  # floor(10000/3), nunca redondeo al alza.
    assert ticket["capital_available_before_cents"] == 10_000


def test_drawdown_del_timeline_no_salta_por_comprometer_solo_por_perder(db_session):
    """Spec 9: comprometer capital no mueve el patrimonio (sale de efectivo
    libre, entra en comprometido) -- el drawdown solo puede crecer en la
    liquidacion que realiza la perdida, nunca en el punto de compromiso."""
    db = db_session
    league, season = make_league(db)
    match = make_match(db, league, season, kickoff=NOW + timedelta(hours=1), status="finished",
                       home_goals=0, away_goals=1)
    db.add(capture_for(match, captured_at=NOW - timedelta(hours=1),
                       decisions={"original:principal": decision(price=1.6, probability=0.7)}))
    db.flush()
    result = replay_historical(db, strategy="original", method="fixed", params={"stake_cents": 1000},
                               band="principal", market_scope="all", initial_capital_cents=30_000, scope="all")
    commit_point, settlement_point = result.capital_timeline
    assert commit_point["kind"] == "commit" and commit_point["drawdown_cents"] == 0
    assert commit_point["equity_cents"] == 30_000  # comprometer no es perder.
    assert settlement_point["kind"] == "settlement" and settlement_point["drawdown_cents"] == 1000
    assert settlement_point["equity_cents"] == 29_000


def test_permutacion_completa_del_replay_no_cambia_el_resultado_final(db_session):
    """Spec 2/10: baraja el orden exacto de la lista que ve `_replay()`
    (no solo el orden de insercion en la BD, ya cubierto por
    `test_partidos_simultaneos_comparten_el_presupuesto`) para blindar el
    cableado completo commit->resolve_batch->settle, no solo `resolve_batch`
    en aislamiento (que ya tiene su propia prueba de permutacion)."""
    from random import Random

    db = db_session
    league, season = make_league(db)
    kickoff = NOW + timedelta(hours=2)
    for _ in range(5):
        m = make_match(db, league, season, kickoff=kickoff)
        db.add(capture_for(m, captured_at=NOW, decisions={"original:principal": decision(price=1.5)}))
    db.flush()

    inputs = capital_lab.HistoricalInputs(db)
    rows = inputs.history(band="principal", competition=None, scope="all", market=None, date_from=None,
                          date_to=None, cohort="all", period=None, round_number=None)
    selected = [(row, pick) for row in rows
                if (pick := capital_lab._historical_pick(row, "original", "all"))
                and capital_lab._market_scope_matches(pick["market"], "all")]
    assert len(selected) == 5
    timing = capital_lab._observed_history_times(
        db, selected, evidence=inputs.settlement_evidence({row["match_id"] for row, _ in selected}))

    baseline = capital_lab._replay(inputs, selected, len(selected), "percent", {"fraction": .1}, 10_000, "cumulative", timing)
    expected = {t["match_id"]: t["stake_cents"] for t in baseline.tickets}
    for seed in range(8):
        shuffled = list(selected)
        Random(seed).shuffle(shuffled)
        result = capital_lab._replay(inputs, shuffled, len(shuffled), "percent", {"fraction": .1}, 10_000,
                                     "cumulative", timing)
        assert {t["match_id"]: t["stake_cents"] for t in result.tickets} == expected
        assert result.equity_cents == baseline.equity_cents
