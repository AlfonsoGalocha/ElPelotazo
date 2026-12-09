import csv
import io

from backend.app.services.strategy_dashboard import history_csv, selection_calibration, selection_history
from backend.app.services.strategy_shadow import _probability_metrics, economics


def ticket(match_id, *, probability=.65, outcome="won", ev=.04, market="home_win"):
    return {"match_id": match_id, "match": "Atlético – Girona" if match_id == 1 else f"Club {match_id}",
            "kickoff": f"2026-10-{1 + (match_id - 1) // 24:02}T{(match_id - 1) % 24:02}:00:00Z",
            "capture": "2026-09-01T10:00:00Z", "market": market,
            "probability": probability, "outcome": outcome, "ev": ev, "price": 1.4555}


def test_full_history_pagination_and_export():
    tickets = [ticket(number) for number in range(1, 528)]
    seen = []
    for page in range(1, 23):
        result = selection_history(tickets, 1000, {"page": page})
        assert result["total"] == 527
        seen.extend(row["match_id"] for row in result["rows"])
    assert seen == list(range(527, 0, -1))
    oldest = selection_history(tickets, 1000, {"search": "girona atletico"})
    assert oldest["total"] == 1
    assert oldest["rows"][0]["match_id"] == 1
    assert oldest["rows"][0]["profit_cents"] == 456
    details = selection_history(tickets, 1000, {"page": 5, "page_size": 25}, export=True)
    records = list(csv.DictReader(io.StringIO(history_csv(details["rows"]).lstrip("\ufeff"))))
    assert len(records) == 527
    assert economics(tickets)["profit_cents"] == sum(row["profit_cents"] for row in details["rows"])


def test_internal_filters_apply_before_pagination_and_sort_leaves_missing_last():
    tickets = [ticket(1, outcome="unverified", ev=None), ticket(2, outcome="pending", ev=.05),
               ticket(3, outcome="pending", ev=.02, market="corners_over_8_5"), ticket(4, outcome="void", ev=.20)]
    for direction, ids in (("asc", [3, 2, 1]), ("desc", [2, 3, 1])):
        result = selection_history(tickets, 1000, {"outcome": "pending", "sort": "ev", "direction": direction})
        assert [row["match_id"] for row in result["rows"]] == ids
        assert all(row["profit_cents"] is None for row in result["rows"])
    result = selection_history(tickets, 1000, {"outcome": "pending", "market": "home_win", "page": 9}, export=True)
    assert result["page"] == 1
    assert [row["match_id"] for row in result["rows"]] == [2, 1]
    assert selection_history(tickets, 1000, {"search": "missing"})["total"] == 0


def test_reliability_uses_each_settled_ticket_once_at_band_boundaries():
    probabilities = [.49, .50, .60, .70, .80, .90, .95, .99, 1.]
    tickets = [ticket(i, probability=p, outcome="lost" if i == 1 else "won") for i, p in enumerate(probabilities, 1)]
    report = selection_calibration(tickets + [ticket(10, probability=.99, outcome="pending")], _probability_metrics)
    assert report["n"] == 9
    assert [row["n"] for row in report["bins"]] == [1, 1, 1, 1, 1, 1, 1, 2]
    assert report["bins"][-1]["wins"] == 2
    assert 0 < report["ece"] < 1
    assert selection_calibration([], _probability_metrics)["ece"] is None


def test_win_streak_is_chronological_and_independent_of_sort_and_pagination():
    tickets = [ticket(1), ticket(2, outcome="lost"), ticket(3), ticket(4, outcome="void"),
               ticket(5), ticket(6, outcome="pending"), ticket(7, outcome="unverified")]
    options = {"sort": "kickoff", "direction": "asc", "page_size": 1}
    assert selection_history(tickets, 1000, options)["win_streak"] == 2
    assert selection_history(tickets + [ticket(8, outcome="lost")], 1000, options)["win_streak"] == 0


def test_preview_pages_only_started_matches():
    tickets = [ticket(number) for number in range(1, 13)]
    options = {"kickoff_until": tickets[10]["kickoff"], "page_size": 5}
    pages = [selection_history(tickets, 1000, {**options, "page": page}) for page in (1, 2, 3)]
    assert [page["total"] for page in pages] == [11, 11, 11]
    assert [row["match_id"] for page in pages for row in page["rows"]] == list(range(11, 0, -1))


def test_plus_two_payout_wins_history_and_streak_but_keeps_sports_loss():
    paid = {**ticket(2, outcome="lost"), "economic_outcome": "won", "traditional_outcome": "lost",
            "early_payout_evidence": "hypothetical", "final_score": [5, 6], "price": 1.50}
    rows = [ticket(1), paid]
    winners = selection_history(rows, 1000, {"outcome": "won"})
    assert winners["win_streak"] == 2
    assert winners["rows"][0]["profit_cents"] == 500
    assert winners["rows"][0]["traditional_outcome"] == "lost"
    assert selection_history(rows, 1000, {"outcome": "lost"})["total"] == 0
    assert economics(rows)["accuracy"] == .5


def test_variable_stake_matches_flat_accounting_when_constant():
    tickets = [ticket(number, outcome="won" if number % 3 else "lost") for number in range(1, 20)]
    flat = economics(tickets, stake_cents=1000)
    constant = economics(tickets, stake_cents=1000, stake_for=lambda row: 1000)
    assert constant == flat


def test_variable_stake_rescales_profit_and_roi_per_ticket():
    rows = [ticket(1, outcome="won"), ticket(2, outcome="lost")]
    result = economics(rows, stake_for=lambda row: 500 if row["match_id"] == 1 else 2000)
    won_profit = round(1.4555 * 500) - 500
    assert result["profit_cents"] == won_profit - 2000
    assert result["roi"] == (won_profit - 2000) / 2500
    # El acierto deportivo nunca depende del importe arriesgado.
    assert result["accuracy"] == economics(rows)["accuracy"] == .5


def test_selection_history_reports_variable_stake_and_recomputed_net():
    rows = [ticket(1, outcome="won"), ticket(2, outcome="lost")]
    page = selection_history(rows, 1000, {}, stake_for=lambda row: 500 if row["match_id"] == 1 else 2000)
    by_id = {row["match_id"]: row for row in page["rows"]}
    assert by_id[1]["stake_cents"] == 500 and by_id[1]["profit_cents"] == round(1.4555 * 500) - 500
    assert by_id[2]["stake_cents"] == 2000 and by_id[2]["profit_cents"] == -2000
