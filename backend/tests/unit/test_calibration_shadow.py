from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.calibration_shadow.coherence import asian_distribution, asian_result, partial, project
from backend.app.calibration_shadow.estimators import apply
from backend.app.calibration_shadow.protocol import at, day, train_and_evaluate
from backend.app.calibration_shadow.service import economics, model_key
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
