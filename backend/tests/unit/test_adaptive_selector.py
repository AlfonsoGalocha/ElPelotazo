from datetime import date, datetime, timedelta

import pytest

from backend.app.services import adaptive_selector as selector, adaptive_selector_job as job


def test_periods_use_madrid_midnight_across_dst():
    week_start, week_end = selector.period("week", date(2026, 3, 24))
    weekend_start, weekend_end = selector.period("weekend", date(2026, 3, 27))
    assert week_start == datetime(2026, 3, 23, 23)
    assert weekend_start == datetime(2026, 3, 26, 23)
    assert week_end == weekend_end == datetime(2026, 3, 30, 22)


def test_quote_and_models_must_predate_cut():
    cut = datetime(2026, 12, 12, 12)
    earlier = selector.stamp(cut - timedelta(hours=1))
    pick = dict(model_version_id=1, corrected_model_version_id=2, prediction_at=earlier,
                recorded_at=earlier, fetched_at=earlier, origin_at=earlier)
    assert selector.frozen_pick(pick, {1: cut, 2: cut}, cut, cut + timedelta(hours=5))
    assert not selector.frozen_pick(pick, {1: cut}, cut, cut + timedelta(hours=5))
    assert not selector.frozen_pick({**pick, "recorded_at": selector.stamp(cut + timedelta(seconds=1))},
                                    {1: cut, 2: cut}, cut, cut + timedelta(hours=5))


def test_settlement_after_cut_and_conflicting_evidence_remain_pending():
    kickoff = datetime(2026, 12, 12, 12)
    cut = kickoff + timedelta(hours=3)
    fixture = dict(kickoff=selector.stamp(kickoff), match_id=1)
    pick = dict(market="home_win")
    win = (1, "home_win", True)
    loss = (1, "home_win", False)
    assert selector.strict_outcome(pick, fixture, {win: cut}, cut) == ("pending", None)
    observed = kickoff + timedelta(hours=2)
    assert selector.strict_outcome(pick, fixture, {win: observed}, cut) == ("won", observed)
    assert selector.strict_outcome(pick, fixture, {win: observed, loss: observed}, cut) == ("pending", None)


def test_config_after_cut_is_embargoed():
    cut = datetime(2026, 12, 12)
    config = dict(name="fixed", family="fixed", version=1, created_at=cut - timedelta(days=1), retired_at=None)
    assert selector.methods_at([config, {**config, "version": 2, "created_at": cut}], cut) == [config]
    assert not selector.methods_at([{**config, "family": "optimal_fraction", "params": {}}], cut)


def test_decision_is_idempotent_and_late_publication_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(job, "DIRECTORY", tmp_path)
    start = datetime(2026, 12, 17, 23)
    record = dict(kind="weekend", day="2026-12-18", start=selector.stamp(start), choice={"id": "first"})
    with pytest.raises(ValueError):
        job.persist_decision("prospective", record, start)
    assert not list(tmp_path.iterdir())
    first = job.persist_decision("prospective", record, start - timedelta(seconds=1))
    assert job.persist_decision("prospective", {**record, "choice": {"id": "replacement"}}, start) == first
    assert job.records() == [first]


def test_pairs_do_not_borrow_bank_between_tracks(monkeypatch):
    start, end = selector.period("weekend", date(2026, 12, 18))
    record = dict(start=selector.stamp(start), end=selector.stamp(end), cutoff=selector.stamp(start),
                  choice={"id": "adaptive"}, references={"fixed": None, "equilibrium": {"id": "eq"}, "previous": None},
                  status="selected")
    calls = []

    class Archive:
        configs = []
        def run(self, candidate, start, end, cutoff, bank=selector.BANK):
            calls.append((candidate["id"], bank))
            return {}

        def universe(self, cutoff):
            return []

    selector.evaluate(Archive(), record, start + timedelta(days=1), {"selector": 31_000, "equilibrium": None})
    assert calls == [("adaptive", 30_000), ("adaptive", 31_000), ("eq", 30_000)]


def test_replay_preserves_simultaneous_commitment():
    kickoff = datetime(2026, 12, 19, 18)
    cut = kickoff - timedelta(hours=5)
    settled = kickoff + timedelta(hours=2)
    rows = [(dict(match_id=i, kickoff=selector.stamp(kickoff), capture=selector.stamp(cut), league="laliga", match=str(i)),
             dict(market="home_win", probability=.8, price=1.5, outcome="won", model_version_id=1))
            for i in [1, 2]]
    timing = selector.lab.SettlementTimes()
    for i in [1, 2]:
        timing[i] = timing.sports_at[i] = settled
        timing.observed.add(i)
    archive = selector.Archive(None)
    archive.picks = lambda *args: (rows, timing, 0)
    candidate = {"method": {"id": 1, "family": "fixed", "params": {"stake_cents": 10_000}}}
    run = archive.run(candidate, cut, settled + timedelta(hours=1), settled + timedelta(hours=1), bank=15_000)
    assert run["metrics"]["peak_exposure_cents"] <= 15_000
    assert run["metrics"]["volume_cents"] <= 15_000
    assert run["metrics"]["pending"] == 0


def test_walk_forward_never_replays_current_period_to_choose():
    first = date(2026, 12, 4)
    day = date(2026, 12, 18)
    start, _ = selector.period("weekend", day)
    cutoff = start - timedelta(hours=1)
    candidate = {"id": "test", "method": {"id": 1, "created_at": "2026-12-01T00:00:00Z"}}
    calls = []

    class Archive:
        configs = []
        def universe(self, available):
            assert available == cutoff
            return [candidate]

        def run(self, selected, lower, upper, available):
            calls.append((lower, upper, available))
            return {"metrics": {"volume_cents": 0}}

    output = selector.select(Archive(), "weekend", day, cutoff, first)
    assert len(calls) == 2 and all(lower < upper <= cutoff for lower, upper, _ in calls)
    assert all(available == cutoff for _, _, available in calls)
    assert output["status"] == "insufficient" and output["choice"] is None


def test_overlapping_markets_are_one_family():
    a = {"footprint": {(1, "btts"), (2, "over_2_5")}, "daily": {"2026-12-15": 200}}
    b = {**a}
    c = {**a, "footprint": {(1, "under_2_5"), (2, "btts")}}
    assert selector.correlated(a, b)
    assert not selector.correlated(a, c)
