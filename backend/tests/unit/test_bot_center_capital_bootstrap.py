import datetime as dt
from itertools import product

from backend.app.db.models.bot_center import SupervisorReport
from backend.app.services import adaptive_capital as cai
from backend.app.services.bot_center_capital_bootstrap import (
    REPLAYABLE_METHODS, bootstrap_bot, bootstrap_group, category_seed, comparison_sentence, inconclusive,
    is_bootstrap_applicable, pairwise_probability, replay_path, resample_paths, run_capital_bootstrap,
)
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, settle_bot_center_due, start_bot
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match


def _obs(match_id, day, won, stake, profit, *, probability=.65, price=1.8):
    kickoff = dt.datetime(2026, 12, day, 17, 0)
    opportunity = cai.Opportunity(match_id, "laliga", "over_2_5", kickoff, probability, price)
    return cai.Observation(opportunity, kickoff + dt.timedelta(hours=2), won, stake, profit)


def test_is_bootstrap_applicable_excludes_kelly_and_cai():
    """Decision explicita del usuario (2026-12-04): kelly/cai dependen de
    un historial que se calcula en vivo contra la cronologia real, nunca
    congelado -- no se aproximan, se marcan no aplicables."""
    assert is_bootstrap_applicable("kelly") is False
    assert is_bootstrap_applicable("cai") is False
    assert is_bootstrap_applicable("fixed") is True
    assert is_bootstrap_applicable("percent") is True
    assert REPLAYABLE_METHODS == {"fixed", "percent", "reinvestment", "reserve", "optimal_fraction"}


def test_resample_paths_is_reproducible_with_a_fixed_seed():
    a = resample_paths(10, n_paths=200, seed=42)
    b = resample_paths(10, n_paths=200, seed=42)
    assert (a == b).all()
    c = resample_paths(10, n_paths=200, seed=43)
    assert not (a == c).all()


def test_category_seed_is_deterministic_and_differs_across_categories():
    assert category_seed("original:1.35-1.50:all:fixed") == category_seed("original:1.35-1.50:all:fixed")
    assert category_seed("original:1.35-1.50:all:fixed") != category_seed("original:1.35-1.50:all:percent")


def test_single_real_jornada_collapses_the_bootstrap_to_the_real_result():
    """Con una sola jornada real, cualquier remuestreo con reemplazo de
    longitud 1 solo puede devolver esa misma jornada -- el bootstrap debe
    reproducir EXACTAMENTE el resultado real en todos los caminos."""
    observations = [_obs(1, 4, True, 1000, 500)]
    real = replay_path([observations], [0], method="fixed", params={"stake_cents": 1000},
                       exposure_rules=None, initial_capital_cents=10_000)
    result = bootstrap_bot(observations, method="fixed", params={"stake_cents": 1000}, exposure_rules=None,
                           initial_capital_cents=10_000, seed=7, n_paths=50)
    assert result["n_jornadas_reales"] == 1
    assert set(result["paths"]["final_equity_cents"]) == {real["final_equity_cents"]}
    assert set(result["paths"]["max_drawdown_cents"]) == {real["max_drawdown_cents"]}


def test_bootstrap_never_produces_a_result_outside_the_exhaustive_real_combinations():
    """Con pocas jornadas reales se puede enumerar TODO lo que el
    remuestreo podria producir -- el bootstrap nunca debe salir de ese
    conjunto (nunca inventa un resultado de jornada ausente en los datos
    reales liquidados)."""
    win_day = [_obs(1, 4, True, 0, 0, probability=.6, price=2.0)]
    lose_day = [_obs(2, 5, False, 0, 0, probability=.6, price=2.0)]
    blocks = [win_day, lose_day]
    params = {"fraction": .1}
    possible = {
        replay_path(blocks, path, method="percent", params=params, exposure_rules=None,
                    initial_capital_cents=10_000)["final_equity_cents"]
        for path in product((0, 1), repeat=2)
    }
    result = bootstrap_bot([*win_day, *lose_day], method="percent", params=params, exposure_rules=None,
                           initial_capital_cents=10_000, seed=99, n_paths=400)
    assert result["n_jornadas_reales"] == 2
    assert set(result["paths"]["final_equity_cents"]) <= possible


def test_bootstrap_group_uses_the_same_resampled_sequence_for_paired_bots():
    """Dos bots con exactamente el mismo historial real (misma categoria,
    mismo metodo) deben recibir la MISMA secuencia remuestreada -- con
    datos identicos, sus caminos deben coincidir camino a camino."""
    observations = [_obs(1, 4, True, 0, 0), _obs(2, 5, False, 0, 0), _obs(3, 6, True, 0, 0)]
    group = bootstrap_group(
        {1: observations, 2: list(observations)}, category="original:1.35-1.50:all", method="fixed",
        initial_capitals={1: 10_000, 2: 10_000}, exposure_rules_by_bot={}, params_by_bot={1: {"stake_cents": 500},
                                                                                           2: {"stake_cents": 500}},
        n_paths=100,
    )
    assert group["bots"][1]["paths"]["final_equity_cents"] == group["bots"][2]["paths"]["final_equity_cents"]
    pairwise = group["pairwise"][(1, 2)]
    assert pairwise["p_a_over_b"] == 0.0  # identicos -> A nunca termina POR ENCIMA de B (empatan siempre)
    assert pairwise["inconclusive"] is False  # 0% es un resultado claro, no "cerca del 50%"


def test_pairwise_probability_requires_matching_path_counts():
    assert pairwise_probability({"final_equity_cents": [1, 2]}, {"final_equity_cents": [1, 2, 3]}) is None


def test_inconclusive_threshold():
    assert inconclusive(0.25) is True
    assert inconclusive(0.75) is True
    assert inconclusive(0.24) is False
    assert inconclusive(0.76) is False
    assert inconclusive(None) is False


def test_comparison_sentence_matches_the_template():
    sentence = comparison_sentence("Bot A", "Bot B", 1200, 0.58)
    assert sentence == "Bot A vs Bot B: +12.00€ reales. En combinaciones de jornadas reales, Bot A supera a Bot B el 58% de las veces. Diferencia no concluyente."


def test_run_capital_bootstrap_persists_a_report_per_bot_and_per_group(db_session):
    """Integracion real (motor real, BD real): dos bots 'fixed' con la
    misma categoria/tramo deben acabar con un SupervisorReport
    `capital_bootstrap` propio cada uno y una fila
    `capital_bootstrap_pairwise` compartida para el grupo."""
    db = db_session
    league, season = make_league(db)
    bots = []
    for name, stake in (("Fijo A", 1000), ("Fijo B", 1000)):
        bot, _, _ = create_bot(db, name=name, family="static", strategy="original", band="1.35-1.50",
                               capital_method="fixed", capital_method_params={"stake_cents": stake},
                               initial_capital_cents=100_000, now=NOW)
        start_bot(db, bot.id, now=NOW)
        bots.append(bot)

    kickoff = NOW + dt.timedelta(hours=2)
    match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + dt.timedelta(minutes=5)
    db.add(capture_for(match, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.7, price=1.5)}))
    db.flush()
    capture_bot_center_due(db, now=cut)
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    settle_bot_center_due(db, now=kickoff + dt.timedelta(hours=3))

    after = kickoff + dt.timedelta(hours=3)
    assert run_capital_bootstrap(db, now=after, n_paths=50) == 0
    # In this disposable database, mark the observations as originating
    # before the allocator upgrade to exercise the legacy report path.
    from backend.app.db.models.bot_center import BotCenterDecision

    for row in db.query(BotCenterDecision):
        row.capital_config_snapshot = {"stake_cents": 1000}
    db.flush()
    written = run_capital_bootstrap(db, now=after, n_paths=50)
    assert written == 2
    bot_reports = db.query(SupervisorReport).filter(
        SupervisorReport.report_type == "capital_bootstrap",
        SupervisorReport.scope.in_([f"bot:{bot.id}" for bot in bots]),
    ).all()
    assert len(bot_reports) == 2
    assert all(report.payload["applicable"] for report in bot_reports)
    assert all(report.payload["n_jornadas_reales"] == 1 for report in bot_reports)
    pairwise_reports = db.query(SupervisorReport).filter(
        SupervisorReport.report_type == "capital_bootstrap_pairwise").all()
    assert len(pairwise_reports) == 1
    assert pairwise_reports[0].payload["n_bots"] == 2
