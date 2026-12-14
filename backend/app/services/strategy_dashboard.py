"""Read-only views over the Laboratory's frozen selections."""

import csv
import io
import unicodedata
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP


from backend.app.services.lab_settlement import economic_outcome


def ticket_profit(row, stake_cents):
    if economic_outcome(row) == "won":
        returned = (Decimal(str(row["price"])) * stake_cents).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return int(returned) - stake_cents
    if economic_outcome(row) == "lost":
        return -stake_cents
    return 0 if row["outcome"] == "void" else None


def _search_key(value):
    return "".join(char for char in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(char))


def ticket_amounts(row, stake_cents, ticket_for):
    if ticket_for is None:
        return stake_cents, ticket_profit(row, stake_cents)
    ticket = ticket_for(row)
    if ticket is None:
        return None, None
    return ticket["stake_cents"], ticket["profit_cents"]


def current_streak(rows_most_recent_first, status_of):
    """Consecutive wins at the end of an already most-recent-first ordered
    sequence; stops at the first loss, same rule regardless of what `status_of`
    reads the outcome from (shared by `selection_history` below and by
    `capital_ranking`'s per-combination funded streak)."""
    streak = 0
    for row in rows_most_recent_first:
        status = status_of(row)
        if status == "lost":
            break
        if status == "won":
            streak += 1
    return streak


HISTORY_FIELDS = ("match_id", "match", "league", "competition", "kickoff", "capture", "market",
                  "probability", "price", "bookmaker", "ev", "outcome", "stake_cents", "profit_cents", "economic_outcome", "traditional_outcome", "final_score",
                  "early_payout_evidence")


def selection_history(rows, stake_cents, options, *, export=False, ticket_for=None):
    needle = _search_key(options.get("search", "")).split()
    outcome = options.get("outcome")
    market = options.get("market")
    sort = options.get("sort", "kickoff")
    page_size = options.get("page_size", 25)
    kickoff_until = options.get("kickoff_until")
    results = []
    for row in rows:
        if kickoff_until and row["kickoff"] > kickoff_until:
            continue
        if market and row["market"] != market:
            continue
        status = economic_outcome(row)
        if outcome and status != outcome and not (outcome == "pending" and status == "unverified"):
            continue
        if needle and not all(token in _search_key(row["match"]) for token in needle):
            continue
        result = {key: row.get(key) for key in HISTORY_FIELDS}
        result["outcome"] = status
        result["stake_cents"], result["profit_cents"] = ticket_amounts(row, stake_cents, ticket_for)
        result["teams"] = row.get("teams", [])
        result["observed_corners"] = row.get("observed_corners")
        results.append(result)
    results.sort(key=lambda row: (row["kickoff"], row["match_id"]), reverse=True)
    win_streak = current_streak(results, lambda row: row["economic_outcome"] or row["outcome"])
    results.sort(key=lambda row: (row[sort] is None, 0 if row[sort] is None else row[sort]))
    if options.get("direction", "desc") == "desc":
        present = [row for row in results if row[sort] is not None]
        present.sort(key=lambda row: row[sort], reverse=True)
        results = present + [row for row in results if row[sort] is None]
    total = len(results)
    page = min(options.get("page", 1), max(1, (total + page_size - 1) // page_size))
    start = (page - 1) * page_size
    return {"rows": results if export else results[start:start + page_size],
            "total": total, "page": page, "page_size": page_size, "win_streak": win_streak}


def history_csv(rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HISTORY_FIELDS)
    for row in rows:
        # External team, competition and bookmaker names may begin with a spreadsheet formula.
        writer.writerow([f"'{value}" if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for key in HISTORY_FIELDS for value in (row[key],)])
    return "\ufeff" + buffer.getvalue()


CALIBRATION_BANDS = ((.0, .5), (.5, .6), (.6, .7), (.7, .8), (.8, .9), (.9, .95), (.95, .99), (.99, 1.))


def selection_calibration(rows, probability_metrics):
    settled = [(row["probability"], row["outcome"] == "won", row["kickoff"]) for row in rows
               if row["outcome"] in ("won", "lost")]
    bins = []
    error = 0.
    for low, high in CALIBRATION_BANDS:
        observations = [(p, win) for p, win, _ in settled if low <= p < high or high == 1. and p == 1.]
        n = len(observations)
        mean = sum(p for p, _ in observations) / n if n else None
        wins = sum(win for _, win in observations)
        frequency = wins / n if n else None
        if n:
            error += n * abs(mean - frequency)
        bins.append({"low": low, "high": high, "n": n, "wins": wins, "mean": mean, "frequency": frequency})
    return {**probability_metrics(settled), "bins": bins, "ece": error / len(settled) if settled else None}


def round_performance(rows, stake_cents, economics):
    groups = defaultdict(list)
    for row in rows:
        if row.get("round") is not None:
            groups[row["competition"], row["season"], row["round"]].append(row)
    result = []
    for (competition, season, round_number), group in groups.items():
        stats = economics(group, stake_cents=stake_cents)
        result.append({"competition": competition, "season": season, "round": round_number,
                       "first_kickoff": min(row["kickoff"] for row in group),
                       **{key: stats[key] for key in ("selections", "settled", "accuracy", "roi", "profit_cents", "drawdown_cents")}})
    return sorted(result, key=lambda row: (row["first_kickoff"], row["competition"]), reverse=True)
