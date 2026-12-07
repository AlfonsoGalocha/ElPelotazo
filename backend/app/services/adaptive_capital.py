"""Experimental, deterministic virtual portfolio sizing, shared by both labs."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from itertools import groupby
import math

VERSION = 2
V2_POLICIES = ("compuesta", "riesgo", "proteccion")
V2_SEEDS = [{"method": "cai", "name": f"cai_v2_{policy}", "params": {"profile": 1, "engine_version": 2, "policy": policy}}
            for policy in V2_POLICIES]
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


def engine_version(params):
    version = params.get("engine_version", 1)
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Versión CAI inválida.")
    if version == 2:
        if params.get("policy", "proteccion") not in V2_POLICIES:
            raise ValueError("Política CAI v2 inválida.")
        retention = params.get("retention_bps", 5000)
        if type(retention) is not int or not 0 <= retention <= 10000:
            raise ValueError("La retención CAI debe expresarse en puntos básicos entre 0 y 10.000.")
    return version


def reserve_target(initial, equity, fixed, retention_bps):
    return max(fixed, min(initial, equity) // 10 + max(0, equity - initial) * retention_bps // 10000)


def winning_profit(stake, price, version=1):
    if version == 1:
        return round(stake * (price - 1))
    return int((stake * (Decimal(str(price)) - 1)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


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


def allocate(params, ledger, candidates, observations, pending, at, *, historical_revision=False):
    """Allocate one known batch. Pending contains (opportunity, stake) pairs."""
    index = profile_index(params)
    version = engine_version(params)
    policy = params.get("policy", "proteccion") if version == 2 else "v1"
    realized = ledger.realized_profit_cents - ledger.realized_loss_cents
    initial = ledger.initial_capital_cents
    if initial is None:
        initial = ledger.equity_cents - realized
    equity = initial + realized if version == 2 else ledger.equity_cents
    if version == 2 and equity != ledger.equity_cents:
        raise ValueError("La banca CAI no concilia con el efectivo, los compromisos y las reservas.")
    multiplier, individual, live_cap, reserve = PROFILES[index]
    history = sorted((row for row in observations if row.at < at), key=lambda row: (row.at, row.opportunity.match_id))
    performance = _performance(history)
    recent = {n: _performance(history[-n:]) for n in WINDOWS}
    drawdown = max(0., 1 - equity / max(1, ledger.peak_equity_cents))
    tail = history[-20:]
    residual = sum(row.won - row.opportunity.probability for row in tail) / (20 + len(tail))
    recent_roi = recent[20]["roi"] or 0.
    historical_roi = performance["roi"] or 0.
    roi_drop = max(0., min(.20, historical_roi - recent_roi)) * len(tail) / (20 + len(tail))
    deterioration = max(0., -residual) + .25 * roi_drop
    # Observed historical path starts at equity less realized P&L.
    trace = equity - ledger.realized_profit_cents + ledger.realized_loss_cents
    peak = trace
    historical_drawdown = 0.
    for row in history:
        trace += row.profit
        peak = max(peak, trace)
        historical_drawdown = max(historical_drawdown, 1 - trace / max(1, peak))
    throttle = max(.25, 1 - 2 * drawdown - .25 * historical_drawdown - 2 * deterioration)
    aggregate_drag = uncertainty_drag = 0.
    if policy in ("riesgo", "proteccion"):
        for n in WINDOWS:
            window = history[-n:]
            count = len(window)
            calibration = sum(row.won - row.opportunity.probability for row in window) / (20 + count)
            if historical_revision and count == len(tail) and window == tail:
                # The exact same residual and denominator already enter deterioration.
                calibration = 0.
            roi = recent[n]["roi"] or 0.
            aggregate_drag += (max(0., -calibration) + .25 * max(0., -roi) * count / (20 + count)) / len(WINDOWS)
        aggregate_drag += .10 * max(0., -historical_roi) * len(history) / (24 + len(history))
        uncertainty_drag = .5 / math.sqrt(25 + len(history))
        throttle = max(.25, throttle - aggregate_drag - uncertainty_drag)
    protected_target = ledger.protected_reserve_cents
    retention = params.get("retention_bps", 5000) if policy == "proteccion" else None
    if retention is not None:
        protected_target = reserve_target(initial, equity, protected_target, retention)
    protected = min(protected_target, ledger.available_cents + ledger.protected_reserve_cents)
    earmark = protected - ledger.protected_reserve_cents
    buffer_base = equity - protected if version == 2 else equity
    cash_buffer = (math.ceil(reserve * buffer_base) if version == 2 else
                   max(0, math.ceil(reserve * equity) - ledger.protected_reserve_cents))
    live_limit = math.floor(live_cap * throttle * buffer_base)
    cash_limit = max(0, ledger.available_cents - earmark - cash_buffer)
    budget = max(0, min(cash_limit, live_limit - ledger.committed_cents))
    desired = {}
    audit = {}
    objective = params.get("objective", "robust")
    groups = {}
    posteriors = {candidate.match_id: _posterior(candidate, history, at) for candidate in candidates}
    fractions = {}
    for candidate in candidates:
        p, robust, _, _ = posteriors[candidate.match_id]
        effective = p if objective == "log" else robust
        fractions[candidate.match_id] = max(0., (effective * candidate.price - 1) / (candidate.price - 1))
    for candidate in sorted(candidates, key=lambda x: x.match_id):
        p, robust, sigma, weight = posteriors[candidate.match_id]
        kelly = fractions[candidate.match_id]
        overlap = sum(other.group == candidate.group and
                      (not historical_revision or fractions[other.match_id] > 0)
                      for other in candidates if other.match_id != candidate.match_id)
        pending_group = sum(stake for other, stake in pending if other.group == candidate.group)
        penalty = 1 + .20 * overlap + 2 * pending_group / max(1, equity)
        desired[candidate.match_id] = equity * min(individual, multiplier * kelly) * throttle / penalty
        groups.setdefault(candidate.group, []).append(candidate.match_id)
        audit[candidate.match_id] = dict(
            version=version, policy=policy, profile=PROFILE_NAMES[index], objective=objective, p_prediction=candidate.probability, p_adapted=p,
            p_robust=robust, uncertainty_width=candidate.uncertainty, posterior_sigma=sigma,
            evidence_weight=weight, history=performance, recent=recent, deterioration=deterioration,
            throttle=throttle, drawdown=drawdown, historical_drawdown=historical_drawdown,
            kelly=kelly, correlation_penalty=penalty,
            overlap_count=overlap, pending_group_cents=pending_group,
            theoretical_uncapped_cents=equity * multiplier * kelly,
            individual_cap_cents=equity * individual,
            sizing_revision="cai-replay-1" if historical_revision else "legacy",
            available_cents=ledger.available_cents, committed_cents=ledger.committed_cents,
            protected_reserve_cents=ledger.protected_reserve_cents, cash_buffer_cents=cash_buffer,
            equity_cents=equity, initial_capital_cents=initial, realized_net_cents=realized,
            realized_profit_cents=ledger.realized_profit_cents, realized_loss_cents=ledger.realized_loss_cents,
            effective_reserve_cents=protected, reserve_target_cents=protected_target, reserved_cash_cents=earmark,
            retention_bps=retention, remaining_principal_cents=min(initial, equity),
            simultaneous_worst_loss_cents=ledger.committed_cents + budget,
            spendable_cents=cash_limit, risk_drag=aggregate_drag, uncertainty_drag=uncertainty_drag,
            live_limit_cents=live_limit, batch_budget_cents=budget,
            batch_size=len(candidates),
        )
    theoretical = {key: math.floor(amount) for key, amount in desired.items()}
    if objective == "tail":
        loss_budget = .08 * equity * throttle
        for group, members in groups.items():
            existing = sum(stake for other, stake in pending if other.group == group)
            proposed = sum(desired[key] for key in members)
            if proposed:
                factor = min(1., max(0., loss_budget - existing) / proposed)
                for key in members:
                    desired[key] *= factor
    total = sum(desired.values())
    scale = min(1., budget / total) if total else 0.
    proration = scale
    if objective == "tail" and scale:
        scale *= _tail_scale(candidates, desired, audit, pending, equity, scale)
    allocations = {key: math.floor(amount * scale) for key, amount in desired.items()}
    batch_stake = sum(allocations.values())
    for key, stake in allocations.items():
        audit[key].update(stake_cents=stake, requested_cents=theoretical[key], fraction=stake / max(1, equity),
                          batch_stake_cents=batch_stake, simultaneous_worst_loss_cents=ledger.committed_cents + batch_stake,
                          proration_factor=proration, final_scale=scale, pre_round_cents=desired[key] * scale,
                          theoretical_cents=theoretical[key], pre_proration_cents=desired[key])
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
    events = []
    for t in rows:
        a = t["adaptive"]
        points.append({"at": t["decision_at"], "match_id": t["match_id"], "fraction": a["fraction"],
                       "p_adapted": a["p_adapted"], "accuracy": a["history"]["accuracy"],
                       "committed_cents": a["committed_cents"], "stake_cents": t["stake_cents"]})
        events.append((datetime.fromisoformat(t["decision_at"].rstrip("Z")), 0, t["match_id"], t))
        if t.get("settled_at") and t["stake_cents"]:
            events.append((datetime.fromisoformat(t["settled_at"].rstrip("Z")), 1, t["match_id"], t))
    committed = net = peak = 0
    timeline = []
    rules = {}
    for (at, kind), group in groupby(sorted(events, key=lambda e: e[:3]), key=lambda e: e[:2]):
        for _, _, _, ticket in group:
            if kind:
                committed -= ticket["stake_cents"]
                net += ticket["profit_cents"]
            else:
                committed += ticket["stake_cents"]
                rules = ticket["adaptive"]
        equity = initial + net
        cash = equity - committed
        fixed = rules.get("protected_reserve_cents", 0)
        retention = rules.get("retention_bps")
        target = fixed if retention is None else reserve_target(initial, equity, fixed, retention)
        protected = min(cash, target)
        peak = max(peak, committed)
        timeline.append(dict(at=at.isoformat() + "Z", kind="settlement" if kind else "batch",
                             equity_cents=equity, net_cents=net, committed_cents=committed,
                             available_cents=cash - protected, reserve_cents=protected,
                             reserve_target_cents=target))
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
    return {"points": points, "timeline": timeline, "max_committed_cents": peak, "milestones": milestones,
            "initial_capital_cents": initial}



def simulate(tickets, capital, seed, n_paths, *, include_stress=True):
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
    rates = (.55, .60, .65, .70, .75, .80, .84) if include_stress else ()
    coefficients = [(Decimal(str(t["price"])) - 1).as_integer_ratio() for t in tickets]
    buffer_percent = {name: round(profile[-1] * 100) for name, profile in zip(PROFILE_NAMES, PROFILES)}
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
                audit = ticket["adaptive"]
                v2 = audit.get("version") == 2
                if kind == 0:
                    cash = available
                    if v2:
                        equity = available + committed
                        retention = audit.get("retention_bps")
                        protected = (np.minimum(capital, equity) // 10
                                     + np.maximum(0, equity - capital) * retention // 10000
                                     if retention is not None else 0)
                        buffer = ((equity - protected) * buffer_percent[audit["profile"]] + 99) // 100
                        cash = np.maximum(0, available - protected - buffer)
                    stake = np.minimum(ticket["stake_cents"], cash)
                    assigned[j] = stake
                    available -= stake
                    committed += stake
                else:
                    stake = assigned.pop(j)
                    if v2:
                        numerator, denominator = coefficients[j]
                        limit = np.iinfo(np.int64).max
                        if denominator > limit // 2 or abs(numerator) > limit // max(1, int(stake.max())):
                            win = np.fromiter((winning_profit(int(amount), ticket["price"], 2) for amount in stake),
                                              dtype=np.int64, count=count)
                        else:
                            cents, remainder = np.divmod(stake * numerator, denominator)
                            win = cents + ((2 * remainder > denominator) |
                                           ((2 * remainder == denominator) & (cents % 2 == 1)))
                    else:
                        win = np.rint(stake * (ticket["price"] - 1)).astype(np.int64)
                    net = np.where(outcomes[:, j], win, -stake)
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
            "assumptions": "Importes congelados limitados por efectivo y, en CAI v2, por reserva y colchón de cada trayectoria. Incertidumbre individual, perturbación común por competición y día, "
                           "y persistencia entre días de 0,65. Escenarios hipotéticos sin reoptimizar importes."}
