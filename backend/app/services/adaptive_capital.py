"""Experimental, deterministic virtual portfolio sizing, shared by both labs."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import math

VERSION = 1
# Kelly multiplier, per-ticket cap, total live cap, cash buffer.
PROFILES = ((.25, .035, .22, .20), (.40, .055, .35, .15), (.60, .08, .50, .10))
PROFILE_NAMES = ("prudente", "equilibrada", "intensiva")
SEEDS = [{"method": "cai", "name": f"cai_{name}", "params": {"profile": i}}
         for i, name in enumerate(PROFILE_NAMES)]
WINDOWS = (10, 20, 50, 100)
MILESTONES = (50, 100, 200, 300, 500, 1000)


@dataclass(frozen=True)
class Opportunity:
    match_id: int
    league: str
    market: str
    kickoff: datetime
    probability: float
    price: float
    uncertainty: float = .24

    @property
    def group(self):
        return self.league, self.kickoff.date()

    @property
    def price_band(self):
        return sum(self.price >= boundary for boundary in (1.35, 1.51, 1.71))


@dataclass(frozen=True)
class Observation:
    opportunity: Opportunity
    at: datetime
    won: bool
    stake: int
    profit: int


def opportunity(match_id, league, kickoff, decision):
    quality = decision.get("research_quality") or {}
    low, high = quality.get("uncertainty_low"), quality.get("uncertainty_high")
    width = high - low if low is not None and high is not None and 0 <= low <= high <= 1 else .24
    return Opportunity(match_id, league, decision["market"], kickoff, decision["probability"], decision["price"], width)


def profile_index(params):
    index = params.get("profile", 1)
    if type(index) is not int or index not in range(len(PROFILES)):
        raise ValueError("Perfil CAI inválido. Usa 0, 1 o 2.")
    return index


def _performance(rows):
    n = len(rows)
    wins = sum(r.won for r in rows)
    volume = sum(r.stake for r in rows)
    return {"n": n, "wins": wins, "accuracy": wins / n if n else None,
            "roi": sum(r.profit for r in rows) / volume if volume else None}


def performance_curve(observations):
    """General chronological performance curve over settled observations
    (already sorted by `.at`) -- independent of CAI, used by the Arena
    (Fase 3) for ANY bot, not only `cai` ones. Generalizes the trace/peak
    walk already inline in `allocate()`'s `historical_drawdown` and the
    aggregate counts in `_performance`, instead of a second implementation."""
    performance = _performance(observations)
    trace = peak = 0
    drawdown_cents = 0
    matchday_profit: dict = {}
    for row in observations:
        trace += row.profit
        peak = max(peak, trace)
        drawdown_cents = max(drawdown_cents, peak - trace)
        day = row.at.date()
        matchday_profit[day] = matchday_profit.get(day, 0) + row.profit
    profitable_days = sum(1 for profit in matchday_profit.values() if profit > 0)
    consistency = profitable_days / len(matchday_profit) if matchday_profit else None
    return {**performance, "max_drawdown_cents": drawdown_cents, "matchdays": len(matchday_profit),
            "consistency": consistency}


def _posterior(candidate, history, at):
    # Prior centered on this individual prediction. Learn residual calibration
    # rather than replacing every probability with the cohort hit rate.
    total = wins = expected = 0.
    for row in history:
        previous = row.opportunity
        similarity = (1 + (candidate.market == previous.market) + (candidate.league == previous.league)
                      + (candidate.price_band == previous.price_band)) / 4
        weight = similarity * .5 ** ((at - row.at).total_seconds() / (60 * 86400))
        wins += weight * row.won
        expected += weight * previous.probability
        total += weight
    reference = max(.01, min(.99, expected / total if total else candidate.probability))
    posterior = (24 * reference + wins) / (24 + total)
    own = max(.01, min(.99, candidate.probability))
    odds = own / (1 - own) * posterior / (1 - posterior) * (1 - reference) / reference
    p = max(.01, min(.99, odds / (1 + odds)))
    sigma = math.sqrt(p * (1 - p) / (25 + total))
    haircut = .35 * sigma + .15 * candidate.uncertainty
    edge = max(0., p - 1 / candidate.price)
    robust = max(.01, p - min(haircut, edge / 2))
    return p, robust, sigma, total


def allocate(params, ledger, candidates, observations, pending, at):
    """Allocate one known batch. Pending contains (opportunity, stake) pairs."""
    index = profile_index(params)
    multiplier, individual, live_cap, reserve = PROFILES[index]
    history = sorted((row for row in observations if row.at < at), key=lambda row: (row.at, row.opportunity.match_id))
    performance = _performance(history)
    recent = {n: _performance(history[-n:]) for n in WINDOWS}
    drawdown = max(0., 1 - ledger.equity_cents / max(1, ledger.peak_equity_cents))
    tail = history[-20:]
    residual = sum(row.won - row.opportunity.probability for row in tail) / (20 + len(tail))
    recent_roi = recent[20]["roi"] or 0.
    historical_roi = performance["roi"] or 0.
    roi_drop = max(0., min(.20, historical_roi - recent_roi)) * len(tail) / (20 + len(tail))
    deterioration = max(0., -residual) + .25 * roi_drop
    # Observed historical path starts at equity less realized P&L.
    trace = ledger.equity_cents - ledger.realized_profit_cents + ledger.realized_loss_cents
    peak = trace
    historical_drawdown = 0.
    for row in history:
        trace += row.profit
        peak = max(peak, trace)
        historical_drawdown = max(historical_drawdown, 1 - trace / max(1, peak))
    throttle = max(.25, 1 - 2 * drawdown - .25 * historical_drawdown - 2 * deterioration)
    cash_buffer = max(0, math.ceil(reserve * ledger.equity_cents) - ledger.protected_reserve_cents)
    live_limit = math.floor(live_cap * throttle * ledger.equity_cents)
    budget = max(0, min(ledger.available_cents - cash_buffer, live_limit - ledger.committed_cents))
    desired = {}
    audit = {}
    objective = params.get("objective", "robust")
    groups = {}
    for candidate in sorted(candidates, key=lambda x: x.match_id):
        p, robust, sigma, weight = _posterior(candidate, history, at)
        effective = p if objective == "log" else robust
        kelly = max(0., (effective * candidate.price - 1) / (candidate.price - 1))
        overlap = sum(other.group == candidate.group for other in candidates) - 1
        pending_group = sum(stake for other, stake in pending if other.group == candidate.group)
        penalty = 1 + .20 * overlap + 2 * pending_group / max(1, ledger.equity_cents)
        desired[candidate.match_id] = ledger.equity_cents * min(individual, multiplier * kelly) * throttle / penalty
        groups.setdefault(candidate.group, []).append(candidate.match_id)
        audit[candidate.match_id] = dict(
            version=VERSION, profile=PROFILE_NAMES[index], objective=objective, p_prediction=candidate.probability, p_adapted=p,
            p_robust=robust, uncertainty_width=candidate.uncertainty, posterior_sigma=sigma,
            evidence_weight=weight, history=performance, recent=recent, deterioration=deterioration,
            throttle=throttle, drawdown=drawdown, historical_drawdown=historical_drawdown,
            kelly=kelly, correlation_penalty=penalty,
            available_cents=ledger.available_cents, committed_cents=ledger.committed_cents,
            protected_reserve_cents=ledger.protected_reserve_cents, cash_buffer_cents=cash_buffer,
            equity_cents=ledger.equity_cents, live_limit_cents=live_limit, batch_budget_cents=budget,
            batch_size=len(candidates),
        )
    if objective == "tail":
        loss_budget = .08 * ledger.equity_cents * throttle
        for group, members in groups.items():
            existing = sum(stake for other, stake in pending if other.group == group)
            proposed = sum(desired[key] for key in members)
            if proposed:
                factor = min(1., max(0., loss_budget - existing) / proposed)
                for key in members:
                    desired[key] *= factor
    total = sum(desired.values())
    scale = min(1., budget / total) if total else 0.
    if objective == "tail" and scale:
        scale *= _tail_scale(candidates, desired, audit, pending, ledger.equity_cents, scale)
    allocations = {key: math.floor(amount * scale) for key, amount in desired.items()}
    for key, stake in allocations.items():
        audit[key].update(stake_cents=stake, fraction=stake / max(1, ledger.equity_cents))
    return allocations, audit


def _tail_scale(candidates, desired, audit, pending, equity, scale):
    """Compare feasible scales with sampled log growth and loss-tail penalty."""
    import numpy as np

    rng = np.random.default_rng(108)
    groups = {c.group for c in candidates} | {c.group for c, _ in pending}
    shocks = {group: rng.normal(0, .08, 256) for group in sorted(groups)}
    new_returns = np.zeros(256)
    positions = np.zeros(256)
    for candidate in sorted(candidates, key=lambda x: x.match_id):
        p = audit[candidate.match_id]["p_robust"]
        won = rng.random(256) < np.clip(p + shocks[candidate.group], .01, .99)
        new_returns += np.where(won, candidate.price - 1, -1) * desired[candidate.match_id] * scale
    for candidate, stake in sorted(pending, key=lambda item: item[0].match_id):
        won = rng.random(256) < np.clip(candidate.probability + shocks[candidate.group], .01, .99)
        positions += np.where(won, candidate.price - 1, -1) * stake

    def objective(fraction):
        returns = (positions + fraction * new_returns) / max(1, equity)
        tail_loss = max(0., -np.partition(returns, 11)[:12].mean())
        return np.log1p(np.maximum(-.99, returns)).mean() - .15 * tail_loss

    return max((0., .25, .50, .75, 1.), key=objective)


def historical_end(kickoff, registered=None):
    return registered if registered and registered > kickoff else kickoff + timedelta(hours=2)


def prospective_inputs(rows, cutoff):
    """Rows are (opportunity, stake, recorded settlement time, status, profit)."""
    pending, observations = [], []
    for candidate, stake, settled_at, status, profit in rows:
        if settled_at is None or settled_at >= cutoff:
            pending.append((candidate, stake))
        elif status in ("won", "lost"):
            observations.append(Observation(candidate, settled_at, status == "won", stake, profit))
    return pending, observations


def diagnostics(tickets, initial):
    rows = sorted((t for t in tickets if t.get("adaptive")), key=lambda t: (t["decision_at"], t["match_id"]))
    points = []
    committed = 0
    events = []
    for t in rows:
        a = t["adaptive"]
        points.append({"at": t["decision_at"], "match_id": t["match_id"], "fraction": a["fraction"],
                       "p_adapted": a["p_adapted"], "accuracy": a["history"]["accuracy"],
                       "committed_cents": a["committed_cents"], "stake_cents": t["stake_cents"]})
        if t["stake_cents"]:
            events.append((t["decision_at"], 0, t["stake_cents"]))
            if t.get("settled_at"):
                events.append((t["settled_at"], 1, -t["stake_cents"]))
    peak = 0
    for _, _, change in sorted(events):
        committed += change
        peak = max(peak, committed)
    settled = sorted((t for t in rows if t.get("settled_at") and t["status"] in ("won", "lost")),
                     key=lambda t: (t["settled_at"], t["match_id"]))
    milestones = []
    for target in MILESTONES:
        milestone = {"target": target, "reached": len(settled) >= target}
        if milestone["reached"]:
            subset = settled[:target]
            wins = sum(t["status"] == "won" for t in subset)
            net = sum(t["profit_cents"] for t in subset)
            volume = sum(t["stake_cents"] for t in subset)
            milestone.update(wins=wins, losses=target-wins, profit_cents=net, roi=net / volume,
                             at=subset[-1]["settled_at"])
        milestones.append(milestone)
    return {"points": points, "max_committed_cents": peak, "milestones": milestones,
            "initial_capital_cents": initial}



def simulate(tickets, capital, seed, n_paths):
    """Conditional risk on frozen allocations. No fitted future sizing policy."""
    import numpy as np

    tickets = sorted(tickets, key=lambda t: (t.get("settled_at") or t["kickoff"], t["match_id"]))
    rng = np.random.default_rng(seed)
    n = len(tickets)
    if not n:
        return {"seed": seed, "n_paths": n_paths, "n_settled": 0, "insufficient_data": True,
                "assumptions": "Sin operaciones CAI liquidadas."}
    groups = sorted({(t["league"], t["kickoff"][:10]) for t in tickets})
    dates = sorted({t["kickoff"][:10] for t in tickets})
    group_idx = {key: i for i, key in enumerate(groups)}
    date_idx = {key: i for i, key in enumerate(dates)}
    events = sorted((at, kind, i) for i, t in enumerate(tickets) for at, kind in (
        (t.get("decision_at") or t["kickoff"], 0), (t.get("settled_at") or t["kickoff"], 1),
    ))
    probabilities = np.array([t["adaptive"]["p_adapted"] for t in tickets])
    sigma = np.array([t["adaptive"]["posterior_sigma"] for t in tickets])
    rates = (.55, .60, .65, .70, .75, .80, .84)
    centers = [probabilities, *(np.full(n, rate) for rate in rates)]
    finals = [[] for _ in centers]
    drawdowns = []
    for start in range(0, n_paths, 256):
        count = min(256, n_paths - start)
        weather = rng.normal(size=(count, len(dates)))
        for i in range(1, len(dates)):
            weather[:, i] = .65 * weather[:, i - 1] + math.sqrt(1 - .65**2) * weather[:, i]
        shared = rng.normal(size=(count, len(groups)))
        noise = (.05 * weather[:, [date_idx[t["kickoff"][:10]] for t in tickets]]
                 + .05 * shared[:, [group_idx[t["league"], t["kickoff"][:10]] for t in tickets]]
                 + sigma * rng.normal(size=(count, n)))
        uniform = rng.random(size=(count, n))
        for i, center in enumerate(centers):
            outcomes = uniform < np.clip(center + noise, .01, .99)
            available = np.full(count, capital, dtype=np.int64)
            committed = np.zeros(count, dtype=np.int64)
            peak = available.copy()
            max_dd = committed.copy()
            assigned = {}
            for _, kind, j in events:
                ticket = tickets[j]
                if kind == 0:
                    stake = np.minimum(ticket["stake_cents"], available)
                    assigned[j] = stake
                    available -= stake
                    committed += stake
                else:
                    stake = assigned.pop(j)
                    net = np.where(outcomes[:, j], np.rint(stake * (ticket["price"] - 1)), -stake).astype(np.int64)
                    available += stake + net
                    committed -= stake
                    equity = available + committed
                    peak = np.maximum(peak, equity)
                    max_dd = np.maximum(max_dd, peak - equity)
            finals[i].extend(available.tolist())
            if i == 0:
                drawdowns.extend(max_dd.tolist())

    def stats(values):
        ordered = sorted(values)
        tail = ordered[:max(1, int(n_paths * .05))]
        return {"median_final_cents": ordered[(n_paths - 1) // 2],
                "probability_of_loss": sum(v < capital for v in values) / n_paths,
                "cvar_5pct_cents": sum(tail) / len(tail),
                **{f"p{p}_final_cents": ordered[int(p / 100 * (n_paths - 1))] for p in (5, 25, 75, 95)}}

    drawdowns.sort()
    return {"seed": seed, "n_paths": n_paths, "n_settled": n, **stats(finals[0]),
            "max_drawdown_median_cents": drawdowns[(n_paths - 1) // 2],
            "max_drawdown_p95_cents": drawdowns[int(.95 * (n_paths - 1))],
            "stress": {str(round(rate * 100)): stats(values) for rate, values in zip(rates, finals[1:])},
            "assumptions": "Importes del escenario limitados por el efectivo de cada trayectoria. Incertidumbre individual, perturbación común por competición y día, "
                           "y persistencia entre días de 0,65. Escenarios hipotéticos sin reoptimizar importes."}
