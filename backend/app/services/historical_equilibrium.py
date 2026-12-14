"""Research metrics for frozen selections and the existing Capital Lab replay."""

from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import math
from zoneinfo import ZoneInfo

import numpy as np
from scipy.stats import rankdata

from backend.app.services import bot_center_capital_bootstrap as supervisor
from backend.app.services import lab_settlement

MADRID = ZoneInfo("Europe/Madrid")
WEIGHTS = {"return_risk": 30, "consistency": 25, "efficiency": 15, "robustness": 15, "prediction": 10, "exposure": 5}
PATHS = 256


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def day(value):
    return stamp(value).astimezone(MADRID).date()


def evidence_level(n):
    if n < 30:
        return "Evidencia muy reducida"
    if n < 100:
        return "En observación"
    if n < 300:
        return "Candidata a validación"
    if n < 500:
        return "Evidencia más amplia"
    return "Evaluación avanzada"


def prediction_metrics(selected):
    records = [(pick, int(pick["outcome"] == "won")) for _, pick in selected
               if pick["outcome"] in ("won", "lost") and pick.get("probability") is not None]
    if not records:
        return None
    probabilities = np.array([pick["probability"] for pick, _ in records])
    observed = np.array([outcome for _, outcome in records])
    errors = (probabilities - observed) ** 2
    clipped = probabilities.clip(1e-12, 1 - 1e-12)
    implied = np.array([1 / pick["price"] for pick, _ in records])
    paired = [((pick["reference"]["probability"] - outcome) ** 2 - (pick["probability"] - outcome) ** 2)
              for pick, outcome in records if (pick.get("reference") or {}).get("probability") is not None]
    n = len(records)
    blocks = defaultdict(lambda: [0, 0, 0.])
    scored_fixtures = [fixture for fixture, pick in selected
                       if pick["outcome"] in ("won", "lost") and pick.get("probability") is not None]
    for fixture, outcome, gain in zip(scored_fixtures, observed, (implied-observed)**2-errors):
        totals = blocks[day(fixture["kickoff"])]
        totals[0] += 1
        totals[1] += outcome
        totals[2] += gain
    sample_paths = np.array([blocks[key] for key in sorted(blocks)])[paths(len(blocks))].sum(axis=1) if len(blocks) >= 5 else None
    return dict(sample=n, wins=int(observed.sum()), losses=n-int(observed.sum()), accuracy=float(observed.mean()),
                average_probability=float(probabilities.mean()), calibration_gap=float((probabilities-observed).mean()),
                brier=float(errors.mean()), log_loss=float(-np.mean(observed*np.log(clipped)+(1-observed)*np.log1p(-clipped))),
                market_sample=len(paired), market_brier_gain=float(np.mean(paired)) if paired else None,
                implied_brier_gain=float(np.mean((implied-observed)**2-errors)),
                hit_interval=_interval(sample_paths[:, 1]/sample_paths[:, 0]) if sample_paths is not None else None,
                brier_gain_interval=_interval(sample_paths[:, 2]/sample_paths[:, 0]) if sample_paths is not None else None,
                economic_wins=sum(lab_settlement.economic_outcome(pick) == "won" for pick, _ in records))


@lru_cache(maxsize=256)
def paths(n):
    return supervisor.resample_paths(n, n_paths=PATHS, seed=supervisor.category_seed("historical-equilibrium-v1"))


def _interval(values):
    finite = values[np.isfinite(values)]
    return [float(x) for x in np.quantile(finite, [0.025, 0.975])] if len(finite) else None


def _bootstrap(daily, opening):
    if len(daily) < 5 or opening <= 0:
        return {}
    blocks = np.array([(profit, stake) for profit, stake, _ in daily])
    sums = blocks[paths(len(daily))].sum(axis=1)
    pnl, stake = sums.T
    returns = pnl / opening
    log_growth = np.full(len(returns), np.nan)
    solvent = returns > -1
    log_growth[solvent] = np.log1p(returns[solvent])
    return dict(roi_interval=_interval(pnl[stake > 0] / stake[stake > 0]),
                growth_interval=_interval(returns), log_growth_interval=_interval(log_growth),
                large_loss_risk=float(np.mean(returns <= -.10)), insolvent_paths=int(np.sum(~solvent)))


def _path(curve, opening, start, cutoff):
    peak, recovery_start, recovered, weighted, max_pct = opening, None, [], 0., 0.
    previous, exposure = stamp(start), 0.
    for point in curve:
        at = stamp(point["at"])
        weighted += max(0, (at-previous).total_seconds()) * exposure
        equity = point["equity_cents"]
        exposure = point["committed_cents"] / equity if equity > 0 else None
        if exposure is not None:
            max_pct = max(max_pct, exposure)
        else:
            exposure = 0.
        if equity >= peak:
            if recovery_start:
                recovered.append((at-recovery_start).total_seconds()/86400)
                recovery_start = None
            peak = equity
        elif recovery_start is None:
            recovery_start = previous
        previous = at
    end = stamp(cutoff)
    weighted += max(0, (end-previous).total_seconds()) * exposure
    length = (end-stamp(start)).total_seconds()
    return dict(peak_exposure_pct=max_pct if curve else None, mean_exposure_pct=weighted/length if curve and length > 0 else None,
                longest_recovered_days=max(recovered, default=None),
                open_drawdown_days=(end-recovery_start).total_seconds()/86400 if recovery_start else None)


def capital_metrics(history, curve, metrics, start, cutoff, control, fixed_profit):
    n = len(history)
    if not n:
        return None
    days, weeks, leagues, markets, matches = (defaultdict(lambda: [0, 0, 0]) for _ in range(5))
    for ticket in history:
        date = day(ticket["kickoff"])
        iso_week = date.isocalendar()
        for book, key in [(days, date), (weeks, (iso_week.year, iso_week.week)),
                          (leagues, ticket["league"]), (markets, ticket["market"]), (matches, ticket["match_id"])]:
            block = book[key]
            block[0] += ticket["profit_cents"]
            block[1] += ticket["stake_cents"]
            block[2] += 1
    opening, closing = metrics["initial_capital_cents"], metrics["final_capital_cents"]
    profit, drawdown = metrics["net_profit_cents"], metrics["max_drawdown_cents"]
    daily = [days[d] for d in sorted(days)]
    weekly = [weeks[w] for w in sorted(weeks)]
    day_profits = sorted((p for p, _, _ in daily if p > 0), reverse=True)
    total = sum(p for p, _, _ in daily)
    recent = day(cutoff)
    favored = max(leagues, key=lambda league: leagues[league][0])
    leave_out = dict(best_day=total-sum(day_profits[:1]), best_three_days=total-sum(day_profits[:3]),
                     best_week=total-max(0, max(p for p, _, _ in weekly)),
                     best_league=total-max(0, leagues[favored][0]))
    sample = n*n/sum(count*count for _, _, count in daily)
    volume = metrics["volume_cents"]
    concentration = {key: max(p[1] for p in bucket.values()) / volume
                     for key, bucket in (("day", days), ("league", leagues), ("market", markets), ("match", matches))} if volume else {}
    return dict(unique_matches=len(matches), sample=n, days=len(days), weeks=len(weeks), effective_days=sample,
                evidence=evidence_level(n), initial_return=profit/opening if opening else None,
                recovery_factor=profit/drawdown if drawdown else None,
                log_growth=math.log(closing/opening) if closing > 0 and opening > 0 else None,
                risk_adjusted_growth=math.log(closing/opening) - metrics["max_drawdown_pct"]
                if closing > 0 and opening > 0 else None,
                positive_days=sum(p > 0 for p, _, _ in daily)/len(daily),
                positive_weeks=sum(p > 0 for p, _, _ in weekly)/len(weekly),
                daily_std_cents=float(np.std([p for p, _, _ in daily])),
                worst_day_cents=min(p for p, _, _ in daily), worst_week_cents=min(p for p, _, _ in weekly),
                weekly=[{"week": f"{year}-W{week:02d}", "profit_cents": weeks[year, week][0],
                         "roi": weeks[year, week][0]/weeks[year, week][1]} for year, week in sorted(weeks)],
                recent_profit_cents=sum(p for date, (p, _, _) in days.items() if 0 <= (recent-date).days < 7),
                most_profitable_league=favored, leave_out=leave_out, concentration=concentration,
                fixed_profit_cents=fixed_profit, fixed_roi=fixed_profit/(1000*n), matched_control=control,
                **_path(curve, opening, start, cutoff), **_bootstrap(daily, opening))


def _indicators(row):
    h, p, m = row["historical"], row.get("prediction_quality") or {}, row["metrics"]
    basis = m["initial_capital_cents"]
    loss_risk = h.get("large_loss_risk")
    # Drawdown contributes through one denominator, not as another ranked signal.
    growth = h["initial_return"]
    recovery = growth / max(.02, m["max_drawdown_pct"]) if growth is not None else None
    if growth is not None and growth < 0:
        recovery = growth * (1 + m["max_drawdown_pct"]) / .02
    leave = h["leave_out"]
    return {
        "return_risk": recovery,
        "consistency": (h["positive_days"] + h["positive_weeks"]) / 2
                       + min(0., min(leave.values()) / basis),
        "efficiency": h["matched_control"]["delta_roi"] if h["matched_control"] else
                      m["roi"] - h["fixed_roi"] if m["roi"] is not None else None,
        "robustness": -loss_risk if loss_risk is not None else None,
        "prediction": p.get("implied_brier_gain"),
        "exposure": -h["peak_exposure_pct"] if h["peak_exposure_pct"] is not None else None,
    }


def score_rows(rows):
    eligible = [r for r in rows if r.get("historical") and r["eligible"] and r["method"] != "optima_retrospectiva"]
    if not eligible:
        return
    indicators = [_indicators(row) for row in eligible]
    for row, values in zip(eligible, indicators):
        row["historical"]["indicators"] = values
        row["historical"]["dimensions"] = {}
    risk_population = [row for row in eligible if row["historical"]["indicators"]["return_risk"] is not None]
    risk_ranks = {
        row["id"]: rank for row, rank in zip(risk_population, rankdata([
            row["historical"]["indicators"]["return_risk"] for row in risk_population
        ]))
    }
    for key in WEIGHTS:
        known = [row for row in eligible if row["historical"]["indicators"][key] is not None]
        if not known:
            continue
        ranks = rankdata([row["historical"]["indicators"][key] for row in known], method="average")
        # In a short sample, positive periods and loss-bootstrap often measure
        # the same realized profit. If rank correlation is high, retain only
        # their incremental contribution over realized risk-adjusted return.
        if key in ("consistency", "robustness") and len(known) >= 30 and all(row["id"] in risk_ranks for row in known):
            reference = rankdata([risk_ranks[row["id"]] for row in known])
            x, y = reference - reference.mean(), ranks - ranks.mean()
            denominator = float(np.linalg.norm(x)*np.linalg.norm(y))
            if denominator and float(x @ y) / denominator >= .70:
                ranks = rankdata(y - x * float(x @ y)/float(x @ x), method="average")
                for row in known:
                    row["historical"].setdefault("adjusted_dimensions", []).append(key)
        for row, rank in zip(known, ranks):
            h = row["historical"]
            p = row.get("prediction_quality") or {}
            effective = h["effective_days"]
            n = p.get("sample", 0) if key == "prediction" else h["sample"]
            # Shrink extreme ranks when either tickets or independent days are scarce.
            reliability = (n / (n + 30)) * (effective / (effective + 5))
            h["dimensions"][key] = float(50 + (100*(rank-.5)/len(known)-50)*reliability)
    for row in eligible:
        h = row["historical"]
        h["score"] = weighted_score(h["dimensions"], WEIGHTS)
        h["coverage"] = sum(WEIGHTS[key] for key in h["dimensions"])
    mark_pareto(eligible)
    for criterion, selector in {
        "equilibrium": lambda row: row["historical"]["score"],
        "profit": lambda row: row["metrics"]["net_profit_cents"],
        "roi": lambda row: row["metrics"]["roi"],
        "recovery": lambda row: row["historical"].get("recovery_factor"),
        "risk_growth": lambda row: row["historical"].get("risk_adjusted_growth"),
    }.items():
        ordered = [r for r in eligible if r["historical"]["sample"] >= 10 and selector(r) is not None]
        ordered.sort(key=lambda r: (selector(r), r["historical"]["sample"], r["id"]), reverse=True)
        for position, row in enumerate(ordered, 1):
            row["historical"].setdefault("positions", {})[criterion] = position


def weighted_score(dimensions, weights):
    if not dimensions:
        return None
    # Missing dimensions remain explicitly null in the data. A neutral score
    # in the composite prevents rewarding a strategy for missing evidence.
    return sum(weight * dimensions.get(key, 50.) for key, weight in weights.items()) / sum(weights.values())


def mark_pareto(rows):
    candidates = [r for r in rows if r["historical"].get("large_loss_risk") is not None
                  and r["historical"]["peak_exposure_pct"] is not None]
    points = np.array([(r["historical"]["initial_return"], -r["metrics"]["max_drawdown_pct"],
                        -r["historical"]["peak_exposure_pct"], -r["historical"]["large_loss_risk"]) for r in candidates])
    for row, point in zip(candidates, points):
        row["historical"]["pareto"] = not bool(np.any(np.all(points >= point, axis=1) & np.any(points > point, axis=1)))


def sensitivity(rows):
    scored = [r for r in rows if r.get("historical") and "score" in r["historical"] and r["historical"]["sample"] >= 30]
    if not scored:
        return {}
    def top(weights):
        return {r["id"] for r in sorted(scored, key=lambda row: (
            weighted_score(row["historical"]["dimensions"], weights), row["id"]), reverse=True)[:10]}
    base = top(WEIGHTS)
    overlaps = {f"{key}:{factor}": len(base & top({**WEIGHTS, key: WEIGHTS[key]*factor}))
                for key in WEIGHTS for factor in (.8, 1.2)}
    return {"minimum_top10_overlap": min(overlaps.values()), "base_size": len(base), "overlaps": overlaps}
