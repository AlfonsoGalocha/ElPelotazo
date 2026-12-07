from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app.services import bot_research_matrix as matrix, bot_research_protocol as protocol
from backend.app.services.bot_research_provenance import decision_provenance


def test_registration_clock_and_first_settled_prefix():
    start = datetime(2026, 12, 8)
    end = start + timedelta(days=2)
    rows = [dict(match_id=i, market="home_win", capture=at.isoformat(), recorded_settlement=settled)
            for i, at, settled in [(1,start,end), (2,start-timedelta(seconds=1),end),
                                  (3,start,None), (4,start,end+timedelta(seconds=1)), (5,start,start)]]
    assert [r["match_id"] for r in protocol.recorded_prefix(rows, start, end)] == [5, 1]
    assert protocol.JANUARY.isoformat() == "2026-12-31T23:00:00"


def test_repeated_outcomes_are_not_independent_and_uncertain_halves_fail():
    one_date = [("2026-12-08", 0.1)] * 300
    result = protocol.paired_test(one_date, 8, advantage=.005)
    assert result["effective_days"] == 1
    assert result["p"] is None
    assert not result["stable"]
    revised = protocol.paired_test([(f"2026-12-{i:02d}", .1 if i <= 8 else -.05) for i in range(1,17)],
                                  8, advantage=.005)
    assert revised["effective_days"] == 16 and not revised["stable"]


def test_matrix_reports_missing_and_returns_overlap_conditionally():
    a = dict(id="1", label="a", configs=1, initial=1000,
             events=[["1:home", 15, 20, "2026-12-08"], ["2:home", -10, 30, "2026-12-09"],
                     ["3:home", 17, 25, "2026-12-10"], ["4:home", None, 45, "2026-12-11"]])
    b = dict(id="2", label="b", configs=2, initial=2000,
             events=[["1:home", 30, 40, "2026-12-08"], ["2:home", -20, 60, "2026-12-09"],
                     ["3:home", 34, 50, "2026-12-10"]])
    cell = matrix.page("rev", [a,b], "1", 0, 1)["rows"][0]
    assert cell["selections"] == .75 and cell["shared_settled"] == 3
    assert cell["returns"] == pytest.approx(1) and cell["exposure"] == pytest.approx(1)
    assert matrix.correlation([1, 1, 1], [1, 2, 3]) is None


def test_provenance_is_deterministic_and_binds_the_original_quote():
    now = datetime(2026, 12, 8)
    cut = SimpleNamespace(captured_at=now, payload={"selection_policy_version":"v1"})
    pick = {"market":"home_win", "quote_id":1, "reference":{"quote_ids":[3,2]}, "prediction_id":5}
    proof = decision_provenance(cut, 7, now + timedelta(hours=4), pick)
    assert proof["reference_ids"] == [2,3]
    assert proof == decision_provenance(cut, 7, now + timedelta(hours=4), pick)
    assert proof["sha256"] != decision_provenance(cut, 7, now + timedelta(hours=4), {**pick,"quote_id":4})["sha256"]


def test_prospective_replay_commits_pending_cash_without_inventing_settlement():
    now = datetime(2026, 12, 8)
    start, cutoff = now - timedelta(hours=1), now + timedelta(hours=3)
    fixture = dict(match_id=1, match="A - B", capture=now.isoformat()+"Z", league="laliga",
                   kickoff=(now+timedelta(hours=1)).isoformat()+"Z",
                   decisions={"original":dict(price=1.6, market="home_win", probability=.7,
                                              outcome="won",economic_outcome="won")})
    inputs = SimpleNamespace(db=None, history=lambda **_: [fixture])
    spec = dict(band="principal", scope="primary", competitions=["laliga"], strategy="original", cohort="all",
                initial_capital_cents=30000, methods={"fijo_10":{"method":"fixed","params":{"stake_cents":1000}}})
    results, profits = protocol.capital_trajectory(inputs, spec, start, cutoff, [])
    assert profits == {"fijo_10": {}}
    assert results["fijo_10"]["pending"] == 1
    assert results["fijo_10"]["committed_cents"] == 1000
    assert results["fijo_10"]["final_capital_cents"] == 30000


def test_nonverified_promotion_keeps_the_sports_loss_in_capital_validation():
    now = datetime(2026, 12, 8)
    cutoff = now + timedelta(hours=4)
    pick = dict(price=1.6, market="home_win", probability=.7, outcome="lost",
                economic_outcome="won", early_payout_evidence="hypothetical")
    row = dict(match_id=1, match="A - B", capture=now.isoformat()+"Z", league="laliga",
               kickoff=(now+timedelta(hours=1)).isoformat()+"Z", decisions={"original":pick})
    witness = dict(match_id=1, market="home_win", price=1.6, won=False, recorded_settlement=now+timedelta(hours=3))
    spec = dict(band="principal", scope="primary", competitions=["laliga"], strategy="original", cohort="all",
                initial_capital_cents=30000, methods={"fijo_10":{"method":"fixed","params":{"stake_cents":1000}}})
    results, profits = protocol.capital_trajectory(SimpleNamespace(db=None, history=lambda **_: [row]),
                                                    spec, now, cutoff, [witness])
    assert results["fijo_10"]["final_capital_cents"] == 29000
    assert profits == {"fijo_10": {1:-1000}}


def test_confirmatory_prefix_is_recorded_once_and_small_effective_sample_stays_inconclusive(db_session):
    from sqlalchemy import select
    start = datetime(2026, 12, 8)
    end = start + timedelta(days=1)
    spec = dict(checkpoints=[30,50,100,150,200,300,500,1000], confirmatory=[150],
                strategies=["original"], minimum_effective_days=8, minimum_brier_advantage=.005,
                look_alpha=.00625, prediction_anchor="mercado", strategy="original", band="principal",
                scope="primary", cohort="no_corners", settlement="auto", competitions=["laliga"], methods={})
    db_session.execute(protocol.PROTOCOLS.insert().values(id=protocol.ID, starts_at=start, spec=spec))
    selected = [dict(match_id=i, market="home_win", competition="laliga", capture=start.isoformat(),
                     recorded_settlement=end, day="2026-12-09", probabilities={"original":.8,"mercado":.6},
                     model=1, paired=True, won=True) for i in range(1,151)]
    universe = {("mercado","principal","no_corners","primary","auto"):selected}
    state = protocol.evaluate(db_session, dict(spec=spec,starts_at=start), universe, end)
    original, = state["looks"]
    assert original["tests"]["original"]["state"] == "inconcluso"
    later = protocol.evaluate(db_session, dict(spec=spec,starts_at=start), universe, end + timedelta(hours=5))
    assert later["looks"] == [original]
    assert len(db_session.execute(select(protocol.LOOKS)).all()) == 1
