"""Paired predictive evidence and frozen prospective checks for the Senate."""
from collections import defaultdict
from itertools import combinations
from math import log
from statistics import mean

CHECKPOINTS = (20, 50, 100, 200, 500)
MIN_DAYS = 20
MIN_MATERIAL_DELTA = 0.01


def paired_comparisons(groups):
    by_segment = defaultdict(dict)
    for (strategy, band, market), events in groups.items():
        by_segment[band, market][strategy] = events
    comparisons = []
    for (band, market), strategies in sorted(by_segment.items()):
        for (left, first), (right, second) in combinations(sorted(strategies.items()), 2):
            rows = []
            for match, canonical_market in sorted(first.keys() & second.keys()):
                event = (match, canonical_market)
                a, b = first[event], second[event]
                if a is None or b is None or a[3] != b[3] or a[4:] != b[4:]:
                    continue
                rows.append(dict(match=match, market=canonical_market, day=a[4], a=a[0], b=b[0],
                                 competition=a[6], policy=a[7],
                                 brier_delta=(a[1]-a[3])**2-(b[1]-b[3])**2,
                                 loss_delta=_log_loss(a[1], a[3])-_log_loss(b[1], b[3])))
            if not rows:
                continue
            summary = summarize(rows)
            comparisons.append(dict(id=f"{left}:{right}:{band}:{market}", left=left, right=right,
                                    band=band, market_scope=market, rows=rows, **summary))
    return comparisons


def _log_loss(probability, won):
    observed_probability = probability if won else 1 - probability
    return -log(max(1e-12, observed_probability))


def summarize(rows):
    # Give one weight to each match, even when multiple markets match.
    by_match = defaultdict(list)
    for row in rows:
        by_match[row["match"]].append(row)
    days = defaultdict(list)
    for markets in by_match.values():
        days[markets[0]["day"]].append(mean(row["brier_delta"] for row in markets))
    ordered = [value for entries in days.values() for value in entries]
    effect = mean(ordered)
    strongest = max(days, key=lambda day: abs(sum(days[day])))
    rest = [value for day, entries in days.items() if day != strongest for value in entries]
    return dict(matches=len(by_match), events=len(rows), days=len(days), brier_delta=effect,
                log_loss_delta=mean(mean(row["loss_delta"] for row in markets) for markets in by_match.values()),
                strongest_day=strongest, without_day_delta=mean(rest) if rest else None)


def hypotheses(comparisons):
    proposals = []
    used_pairs = set()
    for row in sorted(comparisons, key=lambda r: (-r["matches"], r["id"])):
        pair = (row["left"], row["right"])
        effect = row["brier_delta"]
        if pair in used_pairs or row["days"] < 2 or abs(effect) < MIN_MATERIAL_DELTA:
            continue
        if row["without_day_delta"] is None or effect * row["without_day_delta"] <= 0:
            continue
        used_pairs.add(pair)
        proposals.append(dict(id=row["id"], target=row["left"] if effect < 0 else row["right"],
                              band=row["band"], market_scope=row["market_scope"], min_matches=100,
                              min_days=MIN_DAYS, delta=MIN_MATERIAL_DELTA,
                              checkpoints=list(CHECKPOINTS), state="pendiente de evidencia prospectiva"))
    return proposals


def evaluate_hypothesis(hypothesis, paired, future_rows):
    """Apply the registered direction and threshold to genuinely new fixtures."""
    rows = [row for row in paired["rows"] if row["a"] in future_rows and row["b"] in future_rows]
    if not rows:
        return None
    metrics = summarize(rows)
    milestone = max((value for value in hypothesis["checkpoints"] if metrics["matches"] >= value), default=None)
    state = "pendiente de evidencia prospectiva"
    if metrics["matches"] >= hypothesis["min_matches"] and metrics["days"] >= hypothesis["min_days"]:
        by_day = defaultdict(list)
        sign = -1 if hypothesis["target"] == paired["left"] else 1
        for row in rows:
            by_day[row["day"]].append(sign * row["brier_delta"])
        # A directional descriptive checkpoint. Formal validation needs an
        # independent inference protocol for clustered observations.
        day_effects = [mean(values) for values in by_day.values()]
        if all(value >= hypothesis["delta"] for value in day_effects):
            state = "respaldada provisionalmente"
        elif all(value <= -hypothesis["delta"] for value in day_effects):
            state = "refutada"
        else:
            state = "inconclusa"
    return dict(hypothesis=hypothesis["id"], checkpoint=milestone, state=state, **metrics)
