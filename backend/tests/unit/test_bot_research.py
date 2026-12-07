from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app.services import bot_research as research, bot_research_statistics as stats


def event(i, p=.73, market=.65, won=True, *, day=None, selection="home_win"):
    return {"match_id": i, "day": day or f"2026-12-{i % 20 + 1:02d}", "market": selection,
            "won": won, "probabilities": {"original": p, "corregida": p, "mercado": market},
            "price": 1.50, "economic_won": won, "competition": "laliga", "scope": "primary",
            "payout_evidence": None}


def test_paired_scores_weight_each_match_and_keep_sports_result():
    win, loss = event(1), event(2, won=False)
    another_market = {**win, "market": "over_1_5", "economic_won": False}
    score = stats.predictive([win, another_market, loss], "original")
    assert score["events"] == 3 and score["matches"] == 2
    assert score["brier_delta"] == pytest.approx((.27**2 - .35**2 + .73**2 - .65**2) / 2)
    assert score["brier_interval"] is None
    assert stats.predictive([loss], "mercado")["brier_delta"] == 0


def test_extreme_calibration_and_block_count():
    rows = [event(i, p=.98, won=i % 2 == 0) for i in range(20)]
    bucket, = stats.calibration(rows, "original")
    assert bucket["low"] == .95
    assert bucket["observed"] == .5
    assert bucket["calibration_gap"] == pytest.approx(.48)
    assert bucket["interval"] is not None


def test_holm_and_frozen_horizon_guards():
    assert stats.holm({"one": .01, "two": .02, "three": .06}) == {"one": .03, "two": .04, "three": .06}
    repeated = [event(i, day="2026-12-01") for i in range(100)]
    assert stats.confirmatory(repeated, "original", 100, 10)["p"] is None


def test_prepublished_archive_match_and_timestamp():
    frozen = datetime(2026, 12, 3, 12)
    earlier = frozen - timedelta(minutes=10)
    pick = dict(prediction_id=1, quote_id=2, market="home_win", price=1.5, bookmaker="A", model_version_id=5,
                prediction_at=earlier.isoformat(), recorded_at=earlier.isoformat(), fetched_at=earlier.isoformat())
    predictions = {1: SimpleNamespace(match_id=3, created_at=earlier, model_version_id=5, market="home_win")}
    odds = {2: SimpleNamespace(match_id=3, recorded_at=earlier, price=1.5, bookmaker="A")}
    assert research.verified(pick, 3, frozen, predictions, odds)
    assert not research.verified(pick, 3, earlier - timedelta(seconds=1), predictions, odds)
    assert not research.verified(pick, 4, frozen, predictions, odds)


def test_overlapping_candidates_use_one_slot_and_small_samples_use_none():
    good = [event(i) for i in range(110)]
    keys = [("original", band, "all", "primary", "auto") for band in ("principal", "1.20-1.90")]
    _, group, equivalent, totals = research.selection_report(dict.fromkeys(keys, good), good)
    assert len(group) == len(equivalent) == 1
    assert totals["redundant"] == 1
    _, candidates, _, _ = research.selection_report({keys[0]: good[:3]}, good)
    assert not candidates
    _, candidates, _, _ = research.selection_report({keys[0]: good[:55] + [
        event(i, won=False) for i in range(55, 110)]}, good)
    assert not candidates


def test_prospective_records_are_frozen_and_reject_historical_evidence(db_session):
    now = datetime(2026, 12, 7, 12)
    row = {**event(100), "model": 4, "corrected_model": 7, "policy": "v", "scope": "primary"}
    research.register_experiments(db_session, now, [row])
    research.register_experiments(db_session, now + timedelta(days=1), [row])
    stored = db_session.execute(select(research.EXPERIMENTS)).mappings().all()
    assert len(stored) == 3 and all(item["starts_at"] == now for item in stored)
    old = {**row, "capture": (now - timedelta(minutes=1)).isoformat(), "kickoff": (now + timedelta(hours=1)).isoformat(),
           "recorded_settlement": now + timedelta(hours=3)}
    eligible = {**old, "capture": (now + timedelta(minutes=1)).isoformat()}
    data = {("mercado", "principal", "no_corners", "primary", "auto"): [old, eligible]}
    future = now + timedelta(days=91)
    evaluation = research.experiments(db_session, future, data)
    assert all(r["matches"] == 1 for r in evaluation)
    assert sum(r["state"] == "inconcluso" for r in evaluation) == 2
    research.experiments(db_session, future, data)
    assert len(db_session.execute(select(research.EVALUATIONS)).all()) == 3


def test_nomination_freezes_scope_policy_and_discovery_before_second_run(db_session):
    now = datetime(2026, 12, 7, 12)
    rows = [{**event(i), "model": 4, "corrected_model": 7, "policy": "v"} for i in range(110)]
    key = ("original", "principal", "all", "primary", "auto")
    _, candidates, _, _ = research.selection_report({key: rows}, rows)
    research.register_nominations(db_session, now, candidates, {key: rows})
    research.register_nominations(db_session, now + timedelta(days=1), candidates, {key: rows})
    stored, = db_session.execute(select(research.EXPERIMENTS)).mappings().all()
    assert stored["spec"]["model"] == 4 and stored["spec"]["settlement_mode"] == "auto"
    assert stored["spec"]["anchor"] == "original" and stored["spec"]["control"] == "mercado"
    assert stored["spec"]["discovery"]["matches"] == 110
