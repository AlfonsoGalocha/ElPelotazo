"""Descriptive and confirmatory statistics over paired football evidence."""
from collections import defaultdict
from math import log
from statistics import mean

import numpy as np
from scipy.stats import binomtest, rankdata

CHECKPOINTS = (30, 50, 100, 150, 200, 300, 500, 1000)
PROBABILITY_BANDS = ((.5, .6), (.6, .7), (.7, .8), (.8, .9), (.9, .95), (.95, 1.))


def match_values(rows, metric):
    matches = defaultdict(list)
    for row in rows:
        matches[row["match_id"], row["day"]].append(metric(row))
    return [(day, mean(values)) for (_, day), values in sorted(matches.items(), key=lambda item: item[0][::-1])]


def block_interval(values):
    days = defaultdict(list)
    for day, value in values:
        days[day].append(value)
    if len(days) < 5:
        return None
    sums = np.array([sum(v) for v in days.values()])
    counts = np.array([len(v) for v in days.values()])
    draw = np.random.default_rng(128).integers(0, len(days), (1000, len(days)))
    return np.quantile(sums[draw].sum(axis=1) / counts[draw].sum(axis=1), [.025, .975]).tolist()


def holm(p_values):
    adjusted = {}
    bound = 0.
    for index, (key, p) in enumerate(sorted(p_values.items(), key=lambda item: item[1])):
        bound = max(bound, min(1., (len(p_values) - index) * p))
        adjusted[key] = bound
    return adjusted


def log_loss(p, won):
    return -log(max(1e-12, p if won else 1 - p))


def predictive(rows, strategy):
    if not rows:
        return dict(events=0, matches=0, days=0)
    p = lambda r: r["probabilities"][strategy]
    market = lambda r: r["probabilities"]["mercado"]
    brier = lambda r: (p(r) - r["won"]) ** 2
    loss = lambda r: log_loss(p(r), r["won"])
    paired = match_values(rows, lambda r: brier(r) - (market(r) - r["won"]) ** 2)
    losses = match_values(rows, lambda r: loss(r) - log_loss(market(r), r["won"]))
    truth = np.array([r["won"] for r in rows], dtype=bool)
    wins = int(truth.sum())
    auc = None
    if 0 < wins < len(rows):
        ranks = rankdata([p(r) for r in rows])
        auc = float((ranks[truth].sum() - wins * (wins + 1) / 2) / (wins * (len(rows) - wins)))
    return dict(events=len(rows), matches=len(paired), days=len({day for day, _ in paired}),
                brier=mean(v for _, v in match_values(rows, brier)),
                log_loss=mean(v for _, v in match_values(rows, loss)),
                bias=mean(v for _, v in match_values(rows, lambda r: p(r) - r["won"])),
                auc=auc, brier_delta=mean(v for _, v in paired), log_loss_delta=mean(v for _, v in losses),
                brier_interval=block_interval(paired), log_loss_interval=block_interval(losses))


def calibration(rows, strategy):
    result = []
    for low, high in PROBABILITY_BANDS:
        bucket = [r for r in rows if low <= r["probabilities"][strategy] < high
                  or high == 1 and r["probabilities"][strategy] == 1]
        if bucket:
            probability = match_values(bucket, lambda r: r["probabilities"][strategy])
            observed = match_values(bucket, lambda r: r["won"])
            p, frequency = mean(v for _, v in probability), mean(v for _, v in observed)
            result.append(dict(low=low, high=high, events=len(bucket), matches=len(observed),
                               days=len({day for day, _ in observed}), probability=p, observed=frequency,
                               calibration_gap=p-frequency, interval=block_interval(observed)))
    return result


def selection(rows):
    if not rows:
        return dict(events=0, matches=0, days=0, state="exploración")
    # Each strategy selects at most one market per fixture in this universe.
    values = match_values(rows, lambda r: r["price"] - 1 if r["economic_won"] else -1)
    groups = defaultdict(list)
    for day, value in values:
        groups[day].append(value)
    best = max(groups, key=lambda day: sum(groups[day]))
    remainder = [value for day, value in values if day != best]
    roi = mean(value for _, value in values)
    without = mean(remainder) if remainder else None
    estimate = block_interval(values) if len(values) >= 30 else None
    midpoint = len(values) // 2
    halves = [mean(value for _, value in part) if part else None for part in (values[:midpoint], values[midpoint:])]
    # Fixed positive return and temporal stability are discovery gates only.
    favorable = (len(values) >= 100 and estimate and estimate[0] > 0
                 and without is not None and without > 0 and min(halves) > 0)
    state = "candidato" if favorable else "observación" if len(values) >= 30 else "exploración"
    return dict(events=len(rows), matches=len(values), days=len(groups), roi=roi, roi_interval=estimate,
                best_day=best, without_best_day=without, halves=halves, state=state)


def confirmatory(rows, strategy, minimum_matches, minimum_days):
    by_day = defaultdict(list)
    for day, value in match_values(rows, lambda r: ((r["probabilities"][strategy] - r["won"]) ** 2
                                                     - (r["probabilities"]["mercado"] - r["won"]) ** 2)):
        by_day[day].append(value)
    day_effects = [mean(v) for v in by_day.values()]
    n = sum(map(len, by_day.values()))
    effect = mean(day_effects) if day_effects else None
    if n < minimum_matches or len(day_effects) < minimum_days:
        return dict(matches=n, days=len(day_effects), effect=effect, p=None)
    nonzero = [v for v in day_effects if v]
    test = binomtest(sum(v < 0 for v in nonzero), len(nonzero)) if nonzero else None
    return dict(matches=n, days=len(day_effects), effect=effect, p=float(test.pvalue) if test else 1.)
