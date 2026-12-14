from datetime import datetime
from types import SimpleNamespace

from backend.app.db.models.core import ProviderResponse
from backend.app.normalization.competitions import PRIMARY_COMPETITIONS
from backend.app.services import capital_lab, lab_settlement, strategy_shadow


def fixture(score, goals, status="FT"):
    return {
        "fixture": {"status": {"short": status}},
        "teams": {"home": {"id": 1}, "away": {"id": 2}},
        "score": {"fulltime": dict(zip(("home", "away"), score))},
        "events": [{"type": "Goal", "detail": detail, "team": {"id": team},
                    "time": {"elapsed": minute, "extra": None}} for minute, team, detail in goals],
    }


def test_two_goal_lead_always_counts_as_a_win_but_keeps_traditional_detail():
    """Pedido explicito del usuario: la ventaja de 2 goles es SIEMPRE acierto
    -- nunca una vista alternativa/"early payout" seleccionable -- en
    `economics()` (accuracy/wins) y en el replay de Capital Lab (`status`).
    `traditional_outcome` sigue disponible como detalle informativo por
    ticket, nunca como una segunda nocion de resultado."""
    payload = fixture((2, 2), [(10, 1, "Normal Goal"), (16, 1, "Penalty"),
                                (58, 2, "Normal Goal"), (74, 2, "Normal Goal")])
    leads = lab_settlement.goal_leads(payload, (2, 2))
    home = lab_settlement.settlement_details("home_win", "lost", leads, (2, 2))
    away = lab_settlement.settlement_details("away_win", "lost", leads, (2, 2))
    assert home["early_payout_evidence"] == "hypothetical"
    assert away["early_payout_evidence"] == "not_triggered"
    assert lab_settlement.settlement_details("draw", "won", leads, (2, 2)) == {}
    pick = {"market": "home_win", "probability": .65, "price": 1.5, "outcome": "lost",
            "ev": -.025, "kickoff": "2026-12-01T14:00:00Z", **home}
    stats = strategy_shadow.economics([pick])
    assert stats["accuracy"] == 1
    assert stats["wins"] == 1 and stats["losses"] == 0
    row = {"match_id": 1, "match": "Local – Visitante", "league": PRIMARY_COMPETITIONS[0],
           "capture": "2026-12-01T13:00:00Z", "kickoff": pick["kickoff"]}
    selected = [(row, pick)]
    standard = datetime(2026, 12, 1, 16, 8)
    timing = capital_lab._observed_history_times(None, selected, evidence={(1, "home_win", False): standard})
    replay = capital_lab._replay(None, selected, 1, "fixed", {"stake_cents": 1000}, 30000, "cumulative", timing)
    ticket, = replay.tickets
    assert timing[1] == standard
    assert ticket["settled_at"] == "2026-12-01T16:08:00Z"
    assert ticket["traditional_outcome"] == "lost"
    assert ticket["status"] == "won"


def test_incomplete_ambiguous_and_extra_time_events_do_not_create_payments():
    assert lab_settlement.goal_leads(fixture((2, 0), [(10, 1, "Normal Goal")]), (2, 0)) is None
    tied_clock = fixture((2, 1), [(10, 1, "Normal Goal"), (44, 1, "Normal Goal"), (44, 2, "Normal Goal")])
    assert lab_settlement.goal_leads(tied_clock, (2, 1)) == set()
    extra_time = fixture((0, 0), [(102, 2, "Normal Goal"), (116, 2, "Penalty")], status="AET")
    assert lab_settlement.goal_leads(extra_time, (0, 0)) == set()
    assert lab_settlement.settlement_details("home_win", "lost", None, (2, 2))["economic_outcome"] == "lost"


def test_verified_archived_offer_uses_receipt_clock_only_for_exact_quote(db_session):
    match = SimpleNamespace(id=12, kickoff_utc=datetime(2026, 12, 1, 14))
    capture = SimpleNamespace(match_id=12, captured_at=datetime(2026, 12, 1, 13))
    db_session.add(ProviderResponse(
        provider="bookmaker", operation="verified_early_payout", path="/lab/early-payout",
        params={"match_id": 12, "captured_at": "2026-12-01T13:00:00Z", "market": "away_win", "price": "1.50"},
        response={"goal_lead": 2, "source": "terms reference", "receipt_reference": "receipt reference",
                  "credited_at": "2026-12-01T15:00:00Z"},
        fetched_at=datetime(2026, 12, 2),
    ))
    db_session.flush()
    offers = lab_settlement.archived_promotions(db_session, [(capture, match)])
    promotion, = offers.values()
    assert list(offers)[0][:3] == (12, "away_win", "bookmaker")
    settled = lab_settlement.settlement_details("away_win", "lost", {-1}, (2, 2), promotion)
    assert settled["early_payout_evidence"] == "verified"
    row = {"match_id": 12, "kickoff": "2026-12-01T14:00:00Z"}
    timing = capital_lab._observed_history_times(
        None, [(row, {"outcome": "lost", "market": "away_win", **settled})], evidence={},
    )
    assert timing[12] == datetime(2026, 12, 1, 15)
    assert timing.sports_at[12] == datetime(2026, 12, 1, 16)
