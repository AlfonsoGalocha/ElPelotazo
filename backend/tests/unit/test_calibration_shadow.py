import hashlib
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.calibration_shadow.coherence import asian_distribution, asian_result, partial, project
from backend.app.calibration_shadow.estimators import apply
from backend.app.calibration_shadow.protocol import MIN_EVALUATION_MATCHES, at, day, train_and_evaluate
from backend.app.calibration_shadow.service import economics, model_key, sufficient_new_settlements
from backend.app.services.prematch import evaluate


def test_joint_calibration_keeps_probability_contracts():
    raw = {"home_win": .65, "draw": .24, "away_win": .20, "double_chance_1x": .94,
           "double_chance_x2": .80, "double_chance_12": .75, "btts": .65, "btts_no": .45,
           "over_1_5": .60, "under_1_5": .50, "over_2_5": .75, "under_2_5": .30,
           "corners_over_8_5": .50, "corners_over_9_5": .70, "over_2_25": .60}
    p, trained = apply(raw, "temperature", {"result": 1.4})
    assert sum(p[m] for m in ("home_win", "draw", "away_win")) == pytest.approx(1)
    assert p["double_chance_1x"] == pytest.approx(p["home_win"] + p["draw"])
    assert p["double_chance_x2"] == pytest.approx(p["draw"] + p["away_win"])
    assert p["double_chance_12"] == pytest.approx(p["home_win"] + p["away_win"])
    assert p["btts"] + p["btts_no"] == pytest.approx(1)
    assert p["over_1_5"] + p["under_1_5"] == pytest.approx(1)
    assert p["over_1_5"] >= p["over_2_5"]
    assert p["corners_over_8_5"] >= p["corners_over_9_5"]
    assert "over_2_25" not in p
    assert "double_chance_1x" in trained
    assert partial(raw, p, 0) == raw
    with pytest.raises(ValueError):
        partial(raw, p, .5)
    with pytest.raises(ValueError):
        project({"btts": 1.1})


def test_asian_total_returns_distinct_settlement_states():
    assert asian_result(2, 2, "over") == 0
    assert asian_result(2, 2.25, "over") == -.5
    assert asian_result(2, 2.25, "under") == .5
    assert asian_result(2, 1.75, "over") == .5
    assert asian_distribution([.2, .3, .4, .1], 2.25, "over") == pytest.approx(
        {"lost": .5, "half_lost": .4, "push": 0, "half_won": 0, "won": .1})


def test_temporal_blocks_exclude_late_labels_and_keep_matches_disjoint():
    base = datetime(2026, 9, 1, 16)
    rows = []
    for offset in range(24):
        kickoff = base + timedelta(days=offset)
        for index in range(3):
            i = offset * 3 + index
            settled = kickoff + timedelta(hours=2) if i else kickoff + timedelta(days=14)
            rows.append(dict(match_id=i, prediction_id=i, p=.65, y=i % 2, market="btts",
                             predicted_at=(kickoff - timedelta(hours=1)).isoformat(), kickoff=kickoff.isoformat(),
                             settled_at=settled.isoformat(), day=day(kickoff)))
    report = train_and_evaluate(rows, base + timedelta(days=26))
    assert report
    assert 0 not in report["fit_match_ids"]
    assert not set(report["fit_match_ids"]) & set(report["test_match_ids"])
    assert not set(report["validation_match_ids"]) & set(report["test_match_ids"])
    assert all(fold["latest_result"][:10] < fold["day"] for fold in report["walk_forward"])
    assert at("2026-09-01T10:00:00") == at("2026-09-01T12:00:00+02:00")


def test_exact_provenance_and_descriptive_economics():
    p = SimpleNamespace(model_version_id=7, feature_set_version="batch", features_used={"model_artifact_sha256": "a" * 64})
    assert model_key(p) == (7, "a" * 64, "batch")
    p.feature_set_version = None
    assert model_key(p) is None
    pairs = [({"beta": {"market": "over_1_5", "price": 1.6}, "original": None}, {"over_1_5": (1, datetime.now())})]
    assert economics(pairs, "beta")["roi"] == pytest.approx(.6)
    assert economics(pairs, "beta")["appeared"] == 1
    assert evaluate([], {}, datetime.now(), {"minimum": .5}, strategies=("beta",))["beta:principal:all"]["preferred"] is None


def test_hits_and_misses_split_out_of_settled_selections():
    pairs = [({"beta": {"market": "over_1_5", "price": 1.6}}, {"over_1_5": (1, datetime.now())}),
             ({"beta": {"market": "over_1_5", "price": 1.6}}, {"over_1_5": (0, datetime.now())})]
    result = economics(pairs, "beta")
    assert result["settled"] == 2 and result["hits"] == 1 and result["misses"] == 1


def test_sufficient_new_settlements_requires_fresh_matches_past_previous_artifact():
    previous = {"latest_result": "2026-01-10T00:00:00Z"}
    stale = [dict(match_id=i, settled_at=f"2026-01-0{i+1}T00:00:00Z") for i in range(5)]
    assert sufficient_new_settlements(None, stale) is True
    assert sufficient_new_settlements(previous, stale) is False
    few_new = stale + [dict(match_id=100 + i, settled_at=f"2026-01-{11+i}T00:00:00Z") for i in range(MIN_EVALUATION_MATCHES - 1)]
    assert sufficient_new_settlements(previous, few_new) is False
    enough_new = stale + [dict(match_id=100 + i, settled_at=f"2026-01-{11+i}T00:00:00Z") for i in range(MIN_EVALUATION_MATCHES)]
    assert sufficient_new_settlements(previous, enough_new) is True


def _shadow_fixture(db, tmp_path):
    """Minimal competition/season/teams/model version wired so `train()` can
    settle real `btts` predictions through `settlement_query`."""
    from backend.app.db.models.core import Competition, Season, Team
    from backend.app.db.models.modeling import ModelVersion

    competition = Competition(code="shadow-train-test", name="Shadow Train Test", country="Testland")
    db.add(competition)
    db.flush()
    season = Season(competition_id=competition.id, label="2026")
    home, away = Team(canonical_name="Shadow Home"), Team(canonical_name="Shadow Away")
    db.add_all([season, home, away])
    db.flush()
    artifact_path = str(tmp_path / "shadow-train-test.joblib")
    with open(artifact_path, "wb") as stream:
        stream.write(b"fake-artifact")
    with open(artifact_path, "rb") as stream:
        sha = hashlib.sha256(stream.read()).hexdigest()
    version = ModelVersion(name="m", version="shadow", market_family="goals", training_end=datetime(2025, 1, 1).date(),
                           features=[], hyperparameters={}, metrics={}, dataset_version="shadow-train-test:1_matches",
                           artifact_path=artifact_path, is_active=False, created_at=datetime(2026, 1, 1))
    db.add(version)
    db.flush()
    return competition, season, home, away, version, sha


def _settle_btts_matches(db, competition, season, home, away, version, sha, base_day, count, *, offset=0):
    from backend.app.db.models.matches import Match
    from backend.app.db.models.modeling import Prediction, PredictionResult

    rows = []
    for index in range(count):
        kickoff = base_day + timedelta(days=offset + index)
        y = bool(index % 2)
        match = Match(provider="test", provider_id=f"shadow-{offset + index}", competition_id=competition.id,
                      season_id=season.id, home_team_id=home.id, away_team_id=away.id, status="finished",
                      kickoff_utc=kickoff, home_goals=1, away_goals=1 if y else 0)
        db.add(match)
        db.flush()
        prediction = Prediction(match_id=match.id, market="btts", selection="btts_yes", model_version_id=version.id,
                                created_at=kickoff - timedelta(hours=1), model_probability=.6 if y else .4,
                                fair_odds=1.9, confidence=.7, data_quality=.8, explanation={},
                                features_used={"model_artifact_sha256": sha}, feature_set_version="shadow-batch")
        db.add(prediction)
        db.flush()
        db.add(PredictionResult(prediction_id=prediction.id, outcome=y, settled_at=kickoff + timedelta(hours=2)))
        rows.append(match)
    db.flush()
    return rows


def test_train_skips_redundant_retraining_without_enough_new_settlements(db_session, tmp_path, monkeypatch):
    from backend.app.calibration_shadow import service
    from backend.app.calibration_shadow.service import train
    from backend.app.db.models.calibration_shadow import CalibrationArtifact

    db = db_session
    competition, season, home, away, version, sha = _shadow_fixture(db, tmp_path)
    # `hashlib.file_digest` solo existe desde Python 3.11 (el backend corre
    # en 3.12 via Docker, ver backend/Dockerfile); aislar `file_hash` evita
    # que este test dependa del interprete local usado por pytest.
    monkeypatch.setattr(service, "file_hash", lambda filename: sha if filename == version.artifact_path else None)
    base_day = datetime(2026, 2, 1)
    _settle_btts_matches(db, competition, season, home, away, version, sha, base_day, 12)

    as_of = base_day + timedelta(days=20)
    first = train(db, as_of)
    db.flush()
    assert len(first["artifacts"]) == 1
    assert db.query(CalibrationArtifact).count() == 1

    # Reentrenar de inmediato sin liquidaciones nuevas: no debe crear un
    # segundo artefacto casi idéntico ni gastar ciclo de ajuste.
    second = train(db, as_of + timedelta(minutes=30))
    db.flush()
    assert second["artifacts"] == []
    assert second["skipped"]
    assert second["exclusions"].get("awaiting_new_settlements")
    assert db.query(CalibrationArtifact).count() == 1

    # Unas pocas liquidaciones nuevas (por debajo del minimo) tampoco deben
    # disparar un reentrenamiento.
    _settle_btts_matches(db, competition, season, home, away, version, sha, base_day, MIN_EVALUATION_MATCHES - 1, offset=12)
    third = train(db, as_of + timedelta(days=1))
    db.flush()
    assert third["artifacts"] == []
    assert db.query(CalibrationArtifact).count() == 1

    # Suficientes liquidaciones nuevas desde el ultimo entrenamiento si
    # deben producir un nuevo artefacto.
    _settle_btts_matches(db, competition, season, home, away, version, sha, base_day, MIN_EVALUATION_MATCHES,
                         offset=12 + MIN_EVALUATION_MATCHES - 1)
    fourth = train(db, as_of + timedelta(days=2))
    db.flush()
    assert len(fourth["artifacts"]) == 1
    assert db.query(CalibrationArtifact).count() == 2
