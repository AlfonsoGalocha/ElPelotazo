"""Timestamped market observations for experimental learning cuts."""

from collections import defaultdict
from math import isfinite
from statistics import median, pstdev

from backend.app.market.prematch_reference import no_vig_reference, snapshot_markets
from backend.app.prediction.market_labels import DOUBLE_CHANCE_COMPONENTS
from backend.app.prediction.opportunities import valid_probability
from backend.app.services.corner_tracking import probability_scores
from backend.app.services.prediction_service import ALL_MARKET_TO_ODDS_LOOKUP
from backend.app.services.publication_service import selection_outcome
from backend.app.services.strategy_shadow import probabilities_for


def market_observation(snapshot, market, cutoff):
    kind, line, selection = ALL_MARKET_TO_ODDS_LOOKUP[market]
    if market in DOUBLE_CHANCE_COMPONENTS:
        kind, line = "match_result", None
        wanted = {ALL_MARKET_TO_ODDS_LOOKUP[key][2] for key in DOUBLE_CHANCE_COMPONENTS[market]}
    else:
        wanted = {selection}
    required = {"match_result": {"home", "draw", "away"}, "btts": {"yes", "no"}}.get(kind, {"over", "under"})
    groups = defaultdict(dict)
    for quote in snapshot.get((kind, line), ()):
        if quote.selection in required and isfinite(quote.price) and quote.price > 1:
            groups[quote.bookmaker][quote.selection] = quote
    books = [
        {side: 1 / quote.price for side, quote in group.items()}
        for group in groups.values() if group.keys() == required
    ]
    if not books:
        return None
    if len(wanted) == 1:
        probability = no_vig_reference(snapshot, (kind, line, selection))
    else:
        probability = median(sum(book[side] for side in wanted) / sum(book.values()) for book in books)
    if not valid_probability(probability):
        return None
    included = [q for group in groups.values() if group.keys() == required for q in group.values()]
    return {
        "probability": probability, "books": len(books),
        "implied": median(sum(book[side] for side in wanted) for book in books),
        "overround": median(sum(book.values()) - 1 for book in books),
        "dispersion": pstdev(sum(book[side] for side in wanted) / sum(book.values()) for book in books),
        "origin_age_minutes": (cutoff - max(q.provider_updated_at for q in included)).total_seconds() / 60,
        "quote_ids": sorted(q.id for q in included),
    }


def freeze_research_rows(rows, quotes, cutoff):
    snapshot = snapshot_markets(quotes, cutoff)
    frozen = []
    for row in rows:
        if row.market not in ALL_MARKET_TO_ODDS_LOOKUP or not valid_probability(row.model_probability):
            continue
        reference = market_observation(snapshot, row.market, cutoff)
        frozen.append({
            "market": row.market,
            "reference": reference,
            "probabilities": probabilities_for(row.model_probability, row.calibrated_probability, reference),
        })
    return frozen


def research_report(cuts):
    by_market = defaultdict(list)
    coverage = defaultdict(lambda: {"settled": 0, "paired": 0})
    for payload, match, corners in cuts:
        if match.status != "finished" or match.home_goals is None or match.away_goals is None:
            continue
        for row in payload["experimental_research"]:
            market = row["market"]
            outcome = selection_outcome(market, match.home_goals, match.away_goals, corners)
            if outcome is None:
                continue
            coverage[market]["settled"] += 1
            p = row["probabilities"]
            if not row["reference"] or not valid_probability(p.get("corregida")):
                continue
            coverage[market]["paired"] += 1
            by_market[market].append((outcome, p))
    return {
        market: {**counts, "scores": {
            name: probability_scores([outcome for outcome, _ in rows], [p[name] for _, p in rows])
            for name in rows[0][1]
        } if (rows := by_market[market]) else {}}
        for market, counts in coverage.items()
    }
