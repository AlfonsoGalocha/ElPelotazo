"""Metrics common to retrospective capital evaluation and prospective supervision."""

import math
import statistics

VERSION = "capital-quality-v1"
DEFAULT_WEIGHTS = (25, 20, 20, 15, 10, 5, 5)
COMPONENTS = ("growth", "efficiency", "protection", "robustness", "opportunities", "consistency", "liquidity")


def observation_quality(observations):
    if not observations:
        return {"brier": None, "brier_baseline": None, "isolated_dependency": False}
    hit_rate = statistics.fmean(row.won for row in observations)
    net = sum(row.profit for row in observations)
    return {
        "brier": statistics.fmean((row.opportunity.probability - row.won) ** 2 for row in observations),
        "brier_baseline": statistics.fmean((hit_rate - row.won) ** 2 for row in observations),
        "isolated_dependency": net > 0 and max(row.profit for row in observations) > net / 2,
    }


def interval(wins, total):
    """Nominal Wilson interval. Dependence and selection are reported separately."""
    if not total:
        return None
    p, z = wins / total, 1.96
    center = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return [max(0., center - half), min(1., center + half)]


def growth_score(opening, final, daily_profits):
    if not opening:
        return None, None
    if not final:
        return None, 0.
    growth = math.log(final / opening)
    dispersion = math.sqrt(sum((value / opening) ** 2 for value in daily_profits))
    return growth, 50 + 50 * math.tanh(growth / (.15 + dispersion))


def bounded(value):
    return min(100., max(0., value))


def grade(scores, weights):
    lower = sum(weight * scores[key] / 100 for key, weight in zip(COMPONENTS, weights)
                if scores[key] is not None)
    missing = sum(weight for key, weight in zip(COMPONENTS, weights) if scores[key] is None)
    return {"lower": round(lower, 4), "upper": round(lower + missing, 4), "coverage": 100 - missing}
