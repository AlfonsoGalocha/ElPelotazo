"""Rutas de evaluacion de metodos de capital (Fase 6, Parte 6). Solo LEEN
`SupervisorReport` ya materializado (nunca llaman a `rank_capital_methods`/
`bootstrap_group` en caliente) -- las pruebas insertan reportes directamente,
igual que `test_bot_center_listing.py::test_elite_orders_all_matches_...`."""

from fastapi.testclient import TestClient

from backend.app.db.database import get_db
from backend.app.db.models.bot_center import SupervisorReport
from backend.app.main import app
from backend.tests.unit.test_bot_center import NOW, make_static_bot


def _ranking_report(bot_id, *, category="original:1.35-1.50:all", capital_method="fixed", exposure_tier="<5%",
                    rank=1, net_profit_cents=100, insufficient_sample=True, run_at=NOW):
    return SupervisorReport(
        scope=f"bot:{bot_id}", report_type="capital_ranking", run_at=run_at, created_at=NOW,
        payload={"bot_id": bot_id, "bot_name": f"Bot {bot_id}", "category": category, "capital_method": capital_method,
                 "exposure_tier": exposure_tier, "rank": rank, "net_profit_cents": net_profit_cents,
                 "mean_log_growth_per_bet": 0.01, "sample": {"settled_selections": 1, "distinct_jornadas": 1},
                 "insufficient_sample": insufficient_sample, "progression_after_loss": {"detected": False}},
    )


def test_categories_groups_and_flags_multiple_comparison(db_session):
    db = db_session
    bot_a, *_ = make_static_bot(db, "laliga")
    bot_b, *_ = make_static_bot(db, "laliga")
    bot_c, *_ = make_static_bot(db, "laliga")
    db.add(_ranking_report(bot_a.id, rank=1))
    db.add(_ranking_report(bot_b.id, rank=2))
    db.add(_ranking_report(bot_c.id, category="original:1.35-1.50:all", capital_method="kelly", rank=1))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        rows = TestClient(app).get("/bot-center/capital-methods/categories").json()["rows"]
    finally:
        app.dependency_overrides.pop(get_db)
    fixed_group = next(r for r in rows if r["capital_method"] == "fixed")
    kelly_group = next(r for r in rows if r["capital_method"] == "kelly")
    assert fixed_group["n_bots"] == 2
    assert fixed_group["multiple_comparison_warning"] is True
    app.dependency_overrides[get_db] = lambda: db
    try:
        filtered = TestClient(app).get("/bot-center/capital-methods/categories",
                                       params={"capital_method": "kelly"}).json()["rows"]
    finally:
        app.dependency_overrides.pop(get_db)
    assert [r["capital_method"] for r in filtered] == ["kelly"]
    assert fixed_group["bootstrap_applicable"] is True
    assert kelly_group["n_bots"] == 1
    assert kelly_group["multiple_comparison_warning"] is False
    assert kelly_group["bootstrap_applicable"] is False


def test_evaluation_orders_by_rank_and_attaches_bootstrap_only_when_applicable(db_session):
    db = db_session
    bot_a, *_ = make_static_bot(db, "laliga")
    bot_b, *_ = make_static_bot(db, "laliga")
    db.add(_ranking_report(bot_a.id, rank=2))
    db.add(_ranking_report(bot_b.id, rank=1))
    db.add(SupervisorReport(scope=f"bot:{bot_b.id}", report_type="capital_bootstrap", run_at=NOW, created_at=NOW,
                            payload={"applicable": True, "median_final_capital_cents": 31000, "p_ruin": 0.0}))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        body = TestClient(app).get(
            "/bot-center/capital-methods/evaluation",
            params={"category": "original:1.35-1.50:all", "capital_method": "fixed", "exposure_tier": "<5%"},
        ).json()
    finally:
        app.dependency_overrides.pop(get_db)
    assert [row["bot_id"] for row in body["rows"]] == [bot_b.id, bot_a.id]
    assert body["rows"][0]["bootstrap"]["median_final_capital_cents"] == 31000
    assert body["rows"][0]["warnings"] == ["Muestra insuficiente (1 liquidadas, 1 jornadas) -- resultados poco fiables todavia."]


def test_compare_returns_pairwise_probability_and_sentence(db_session):
    db = db_session
    bot_a, *_ = make_static_bot(db, "laliga")
    bot_b, *_ = make_static_bot(db, "laliga")
    db.add(_ranking_report(bot_a.id, net_profit_cents=1200))
    db.add(_ranking_report(bot_b.id, net_profit_cents=400))
    db.add(SupervisorReport(
        scope="category:original:1.35-1.50:all:fixed:<5%", report_type="capital_bootstrap_pairwise",
        run_at=NOW, created_at=NOW,
        payload={"n_bots": 2, "pairwise": {f"{bot_a.id}:{bot_b.id}": {"p_a_over_b": 0.58, "inconclusive": True}}},
    ))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        body = TestClient(app).get(
            "/bot-center/capital-methods/compare", params={"bot_a": bot_a.id, "bot_b": bot_b.id},
        ).json()
    finally:
        app.dependency_overrides.pop(get_db)
    assert body["p_a_over_b"] == 0.58
    assert "Diferencia no concluyente" in body["sentence"]
    assert "+8.00€" in body["sentence"]


def test_compare_rejects_bots_from_different_groups(db_session):
    db = db_session
    bot_a, *_ = make_static_bot(db, "laliga")
    bot_b, *_ = make_static_bot(db, "laliga")
    db.add(_ranking_report(bot_a.id, capital_method="fixed"))
    db.add(_ranking_report(bot_b.id, capital_method="percent"))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).get(
            "/bot-center/capital-methods/compare", params={"bot_a": bot_a.id, "bot_b": bot_b.id},
        )
    finally:
        app.dependency_overrides.pop(get_db)
    assert response.status_code == 422


def test_compare_404s_when_a_bot_has_no_capital_evaluation_yet(db_session):
    db = db_session
    bot_a, *_ = make_static_bot(db, "laliga")
    bot_b, *_ = make_static_bot(db, "laliga")
    db.add(_ranking_report(bot_a.id))
    db.flush()
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).get(
            "/bot-center/capital-methods/compare", params={"bot_a": bot_a.id, "bot_b": bot_b.id},
        )
    finally:
        app.dependency_overrides.pop(get_db)
    assert response.status_code == 404
