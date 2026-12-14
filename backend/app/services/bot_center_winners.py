"""Read-only, descriptive rankings over actual Bot Center ledger events."""

from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
import json
from math import tanh
from statistics import correlation
from typing import NamedTuple
from threading import Lock

from sqlalchemy import String, cast, func, literal

from backend.app.db.models.bot_center import (
    Bot, BotArenaSnapshot, BotCenterDecision as D, BotConfig, BotLedger,
    BotSettlement as S, BotStatusEvent, SupervisorReport as Report,
)
from backend.app.db.models.matches import Match
from backend.app.db.models import Competition
from backend.app.services import adaptive_capital as cai, bot_center_capital_metrics as metrics
from backend.app.services import bot_center_supervisor as supervisor, capital_quality, coliseum

PERIODS = ("weekend", "week", "last_week", "historical")
SORTS = ("general", "profit", "efficiency", "defensive", "risk", "strategy")
DEFAULT_WEIGHTS = dict(profit=15, growth=20, efficiency=10, protection=35, robustness=15, consistency=5)
DEFAULT_MIN_SETTLEMENTS = 10
CLOSE_SCORE = 0.25
CORRELATED = .98
COMPONENTS = tuple(DEFAULT_WEIGHTS)
_lock = Lock()
_cached = None
_cached_without_corners = None

class Decision(NamedTuple):
    id: int
    bot_id: int
    bot_config_id: int
    decision_at: datetime
    kickoff_utc: datetime
    match_id: int
    market: str
    stake_cents: int
    probability: float
    odds_price: float
    settled_at: datetime | None
    settlement_status: str | None
    profit_cents: int | None
    league: str



def iso(date):
    return date.replace(tzinfo=timezone.utc).isoformat() if date is not None else None


def _madrid_date(value):
    return value.replace(tzinfo=timezone.utc).astimezone(metrics.MADRID).date()


def _midnight(day):
    return datetime.combine(day, time(), metrics.MADRID).astimezone(timezone.utc).replace(tzinfo=None)


def periods(now, first=None, *, week_start=None, weekend_start=None):
    local = _madrid_date(now)
    monday = local - timedelta(days=local.weekday())
    week = week_start or monday
    friday = weekend_start or local - timedelta(days=(local.weekday() - 4) % 7)
    previous = monday - timedelta(days=7)
    return {
        "weekend": (_midnight(friday), _midnight(friday + timedelta(days=4))),
        "week": (_midnight(week), _midnight(week + timedelta(days=7))),
        "last_week": (_midnight(previous), _midnight(monday)),
        "historical": (first, now),
    }


def _calendar_options(now, first):
    local = _madrid_date(now)
    options = {}
    for name, weekday, length in (("week", 0, 7), ("weekend", 4, 4)):
        start = local - timedelta(days=(local.weekday() - weekday) % 7)
        earliest = _madrid_date(first) if first else local - timedelta(days=7)
        options[name] = []
        # Offer the previous period even if it had no operations.
        minimum = min(earliest, start - timedelta(days=7))
        while start + timedelta(days=length) > minimum:
            options[name].append(dict(start=start.isoformat(), end=(start + timedelta(days=length - 1)).isoformat()))
            start -= timedelta(days=7)
    return options


def _report_join(query, kind, now):
    candidate = Report.__table__.alias("candidate")
    report_id = (candidate.select().with_only_columns(candidate.c.id).where(
        candidate.c.scope == literal("bot:") + cast(Bot.id, String),
        candidate.c.report_type == kind, candidate.c.run_at <= now,
    ).order_by(candidate.c.run_at.desc(), candidate.c.id.desc()).limit(1).scalar_subquery())
    return query.outerjoin(Report, Report.id == report_id)


def _events(rows):
    for row in rows:
        yield row.decision_at, 0, row.id, row
        if row.settled_at is not None:
            yield row.settled_at, 1, row.id, row


def _book(initial, reserve, created, events, opening, closing):
    equity = initial
    committed = opened = 0
    peak = 0
    max_exposure = area = 0.
    cursor = max(created, opening)
    open_balance = None

    for at, kind, _, row in events:
        if at >= closing:
            break
        if at >= opening:
            if open_balance is None:
                open_balance = (equity, committed, opened)
                peak = committed
                max_exposure = committed/equity if equity > 0 else 0.
            elapsed = max(0., (at - cursor).total_seconds())
            area += elapsed * (committed / equity if equity > 0 else 0.)
            cursor = max(cursor, at)
        if kind == 0:
            committed += row.stake_cents
            opened += 1
        else:
            committed -= row.stake_cents
            opened -= 1
            equity += row.profit_cents
        if at >= opening:
            peak = max(peak, committed)
            if equity > 0:
                max_exposure = max(max_exposure, committed / equity)

    if open_balance is None:
        open_balance = (equity, committed, opened)
        peak = committed
        max_exposure = committed/equity if equity > 0 else 0.
    # The Coliseum uses bankroll exposure over time. Include the final open interval.
    area += max(0., (closing - cursor).total_seconds()) * (committed / equity if equity > 0 else 0.)
    duration = max(0., (closing - max(created, opening)).total_seconds())
    start, opening_pending, carry = open_balance
    return dict(opening_cents=start, closing_cents=equity, cash_opening_cents=start-opening_pending-reserve,
                cash_closing_cents=equity-committed-reserve, pending_opening_cents=opening_pending,
                pending_closing_cents=committed, carried_open_count=carry, open_count=opened,
                reserve_cents=reserve, peak_committed_cents=peak, peak_exposure=max_exposure,
                mean_exposure=area/duration if duration else 0.)


def _observations(rows):
    return [cai.Observation(cai.Opportunity(r.match_id, r.league, r.market, r.kickoff_utc,
                                             r.probability, r.odds_price),
                            r.settled_at, r.settlement_status == "won", r.stake_cents, r.profit_cents)
            for r in rows if r.settlement_status in ("won", "lost")]


def _report_status(report, as_of):
    data = report.payload if report and report.run_at <= as_of else {}
    state = data.get("state")
    validated = state == "elite" and data.get("z_out_of_sample") is not None
    return state, validated


def _stored_risk(name, observations, row_end, cfg, versions, arena, bootstrap):
    if name != "historical" or not observations or len(versions) != 1:
        return None
    newest = observations[-1].at
    loss = None
    if arena and newest <= arena.computed_at <= row_end and arena.settled_count == len(observations) and arena.net_profit_cents == sum(o.profit for o in observations):
        loss = arena.simulated_loss_probability
    payload = bootstrap.payload if bootstrap else {}
    days = metrics.effective_sample_size(observations)["distinct_jornadas"]
    compatible = (bootstrap and cfg.created_at <= bootstrap.run_at <= row_end and newest <= bootstrap.run_at
                  and (cfg.superseded_at is None or cfg.superseded_at > bootstrap.run_at)
                  and payload.get("capital_method") == cfg.capital_method
                  and payload.get("applicable") and not payload.get("hypothetical")
                  and payload.get("n_jornadas_reales") == days)
    if loss is None and not compatible:
        return None
    return dict(loss_probability=loss, ruin_probability=payload.get("p_ruin") if compatible else None,
                heavy_drawdown_probability=payload.get("p_heavy_drawdown") if compatible else None,
                arena_at=iso(arena.computed_at) if loss is not None else None,
                bootstrap_at=iso(bootstrap.run_at) if compatible else None)


def _observed_stats(observations, cache):
    if observations not in cache:
        cache[observations] = (
            metrics.drawdown_series(observations, cutoff_hours=0),
            metrics.effective_sample_size(observations, cutoff_hours=0),
            capital_quality.observation_quality(observations),
            supervisor.edge_z_score(observations),
        )
    return cache[observations]


def _period_row(name, window, now, bot, ledger, rows, events, by_operation, configs, configurations,
                status, arena, bootstrap, policy, stats, *, reconstructed=False, no_corners=False):
    start, end = window
    if start is None or end <= start or ledger.created_at >= end:
        return None
    cohort = sorted((r for r in rows if start <= r.kickoff_utc < end and r.kickoff_utc <= now
                     and r.settled_at is not None), key=lambda r: (r.settled_at, r.id))
    if not cohort:
        return None
    weekend_open = _midnight(_madrid_date(start) + timedelta(days=4)) if name in ("week", "last_week") else None
    early = [r for r in cohort if weekend_open is not None and r.kickoff_utc < weekend_open and r.id in by_operation]
    observations = tuple(by_operation[r.id] for r in cohort if r.id in by_operation)
    cfg = configs[cohort[-1].bot_config_id]
    versions = {r.bot_config_id for r in cohort}
    book = _book(ledger.initial_capital_cents, ledger.protected_reserve_cents, ledger.created_at, events, start, min(end, now))
    opening = book["opening_cents"]
    profit = sum(r.profit_cents for r in cohort)
    late_profit = sum(r.profit_cents for r in cohort if r.settled_at >= end)
    carry_profit = sum(r.profit_cents for r in rows if r.settled_at is not None
                       and start <= r.settled_at < end and not start <= r.kickoff_utc < end)
    book_delta = book["closing_cents"] - opening
    curve, sample, quality, z = _observed_stats(observations, stats)
    days = defaultdict(int)
    for r in cohort:
        days[metrics.betting_day(r.kickoff_utc, 0)] += r.profit_cents
    day_best = max(0, *days.values())
    pct = lambda value: value / opening if opening > 0 and value is not None else None
    exposure = book["peak_exposure"]
    roi = curve["roi"]
    growth = capital_quality.growth_score(opening, max(0, opening+profit), days.values())[1] if opening > 0 else None
    risk = (.35 * min(1., pct(curve["max_drawdown_cents"]) or 0.)
            + .15 * min(1., pct(curve["current_drawdown_cents"]) or 0.) + .50 * min(1., exposure))
    protection = 100 * (1-risk) if observations and opening > 0 else None
    robustness = capital_quality.growth_score(opening, max(0, opening+profit-day_best), days.values())[1] if opening > 0 and len(days)>1 else None
    stability = 1/(1+(pct(curve["max_drawdown_cents"]) or 0.)) if opening > 0 and observations else None
    state, validated = _report_status(status, now)
    data = dict(id=bot.id, name=cfg.name, bot_status=bot.status, strategy=cfg.strategy, method=cfg.capital_method,
                stake_rule=coliseum.stake_rule(cfg), method_params=cfg.capital_method_params,
                source="replay" if reconstructed else "observed", band=cfg.band, market_scope=cfg.market_scope,
                competition_scope=cfg.competition_scope, competition_codes=cfg.competition_codes or [],
                initial_capital_cents=ledger.initial_capital_cents, config_versions=len(versions),
                coverage_start=iso(max(start,ledger.created_at)), first_match=iso(min(r.kickoff_utc for r in cohort)),
                last_match=iso(max(r.kickoff_utc for r in cohort)), last_settled=iso(cohort[-1].settled_at),
                profit_cents=profit, attributed_final_cents=opening+profit, growth=pct(profit), roi=roi,
                book_profit_cents=book_delta, book_growth=pct(book_delta), late_profit_cents=late_profit,
                carry_profit_cents=carry_profit, reconciliation_cents=book_delta-profit+late_profit-carry_profit,
                volume_cents=sum(o.stake for o in observations),
                wins=curve["wins"], losses=len(observations)-curve["wins"], voids=len(cohort)-len(observations),
                settled=len(cohort),
                valid_settlements=len({(o.opportunity.match_id, o.opportunity.market) for o in observations}),
                hit_rate=curve["accuracy"], max_drawdown_cents=curve["max_drawdown_cents"],
                max_drawdown=pct(curve["max_drawdown_cents"]), current_drawdown=pct(curve["current_drawdown_cents"]),
                stability=stability, consistency=curve["consistency"],
                matches=sample["distinct_matches"], days=sample["distinct_jornadas"],
                best_day_profit_cents=day_best, without_best_day_cents=profit-day_best, **quality,
                z_full=z, supervisor_state=state,
                supervisor_validated=validated, supervisor_at=iso(status.run_at) if status else None,
                confidence="simulated" if reconstructed else "validated" if validated else "observation" if sample["distinct_matches"] >= supervisor.MIN_OBSERVATION_N
                else "provisional" if observations else "observed",
                risk_category=coliseum.category(book["mean_exposure"], coliseum.progression(cfg), policy),
                estimated_risk=_stored_risk(name, observations, end, cfg, versions, arena, bootstrap),
                late_settlements=sum(r.settled_at >= end for r in cohort), no_corners=no_corners,
                early_week_settled=len(early), early_week_profit_cents=sum(r.profit_cents for r in early), **book)
    profit_component = 50+50*tanh(5*profit/max(opening,ledger.initial_capital_cents)) if opening > 0 else None
    components = dict(profit=profit_component,growth=growth, efficiency=50+50*tanh(roi) if roi is not None else None,
                      protection=protection, robustness=robustness,
                      consistency=100*curve["consistency"] if curve["consistency"] is not None and len(days)>1 else None)
    if not observations:
        components = dict.fromkeys(COMPONENTS)
    operations = tuple(sorted((r.match_id,r.market,r.stake_cents,r.settlement_status or "pending",
                               r.profit_cents or 0,r.odds_price)
                              for r in rows if start <= r.kickoff_utc < end))
    return dict(data, components=components, _operations=operations, _configuration=configurations[cfg.id],
                _early_week_matches={r.match_id for r in early})


def _configuration(cfg):
    settings = (cfg.strategy, cfg.band, cfg.market_scope, cfg.competition_scope, sorted(cfg.competition_codes or []),
                sorted(cfg.allowed_markets or []), cfg.capital_method, cfg.capital_method_params, cfg.exposure_rules,
                cfg.decision_timestamp_offset_minutes, cfg.adaptive_policy, cfg.initial_capital_cents)
    return json.dumps(settings, sort_keys=True)


def _revision(db, now):
    settlements = db.query(func.count(S.decision_id), func.max(S.settled_at)).filter(S.settled_at <= now).one()
    decisions = db.query(func.max(D.id)).filter(D.decision == "selected", D.decision_at <= now).scalar()
    report = db.query(Report.id).filter(Report.report_type.in_(("state_classification", "capital_bootstrap")),
                                       Report.run_at <= now).order_by(Report.id.desc()).limit(1).scalar()
    arena = db.query(func.max(BotArenaSnapshot.computed_at)).filter(BotArenaSnapshot.period == "cumulative").scalar()
    bots = db.query(func.max(Bot.status_changed_at), func.max(Bot.current_config_id)).one()
    return tuple(settlements), decisions, report, arena, tuple(bots)


def _build(db, now, *, no_corners=False, week_start=None, weekend_start=None):
    query = db.query(Bot, BotLedger, BotArenaSnapshot, Report).join(BotLedger, BotLedger.bot_id == Bot.id)
    query = query.outerjoin(BotArenaSnapshot, (BotArenaSnapshot.bot_id == Bot.id) & (BotArenaSnapshot.period=="cumulative"))
    bots = _report_join(query, "state_classification", now).all()
    bootstraps = dict(_report_join(db.query(Bot.id, Report).join(BotLedger, BotLedger.bot_id==Bot.id),
                                   "capital_bootstrap", now).all())
    entries = db.query(D.id, D.bot_id, D.bot_config_id, D.decision_at, D.kickoff_utc, D.match_id, D.market,
                       D.stake_cents, D.probability, D.odds_price, S.settled_at, S.status.label("settlement_status"),
                       S.profit_cents, Competition.code.label("league")).join(Match, Match.id==D.match_id).join(
        Competition, Competition.id==Match.competition_id).outerjoin(
        S, (S.decision_id==D.id) & (S.settled_at<=now) & (S.settled_at>=D.decision_at)
        & ((S.status=="void") | (S.settled_at>=D.kickoff_utc)),
    ).filter(D.decision=="selected", D.stake_cents>0, D.decision_at<=now, D.decision_at<D.kickoff_utc,
             D.sequence_label=="real_time", D.market.is_not(None), D.probability.is_not(None), D.odds_price>1)
    if no_corners:
        entries = entries.filter(~D.market.startswith("corners_", autoescape=True))
    grouped = defaultdict(list)
    first = None
    for entry in entries.yield_per(3000):
        row = Decision(*entry)
        grouped[row.bot_id].append(row)
        if row.settled_at is not None and row.kickoff_utc <= now:
            first = min(first, row.kickoff_utc) if first is not None else row.kickoff_utc
    configs = {cfg.id:cfg for cfg in db.query(BotConfig).filter(BotConfig.created_at <= now)}
    by_bot = defaultdict(list)
    for cfg in configs.values():
        by_bot[cfg.bot_id].append(cfg)
    activations = dict(db.query(BotStatusEvent.bot_id, func.min(BotStatusEvent.changed_at))
                       .filter(BotStatusEvent.state == "active", BotStatusEvent.changed_at <= now)
                       .group_by(BotStatusEvent.bot_id))
    starts = dict(db.query(D.bot_id, func.min(D.decision_at)).filter(D.sequence_label == "real_time",
                                                                   D.decision_at <= now).group_by(D.bot_id))
    configurations = {key:_configuration(cfg) for key,cfg in configs.items()}
    windows = periods(now, first, week_start=week_start, weekend_start=weekend_start)
    policy = coliseum.rules()
    result = {name:[] for name in PERIODS}
    stats = {}
    for bot, ledger, arena, status in bots:
        rows = grouped.get(bot.id, ())
        activity = [date for date in (activations.get(bot.id), starts.get(bot.id),
                                     bot.status_changed_at if bot.status == "active" else None)
                    if date is not None]
        first_activity = min(activity) if activity else None
        events = sorted(_events(rows))
        observed = [r for r in rows if r.settlement_status in ("won","lost")]
        by_operation = {r.id:o for r,o in zip(observed,_observations(observed))}
        for name in PERIODS:
            window = windows[name]
            value = _period_row(name, window, now, bot, ledger, rows, events, by_operation, configs, configurations,
                                status, None if no_corners else arena, None if no_corners else bootstraps[bot.id],
                                policy, stats, no_corners=no_corners)
            if value is not None:
                result[name].append(value)
            elif (first_activity is not None and first_activity < window[1]
                  and (window[0] is None or bot.archived_at is None or bot.archived_at >= window[0])):
                cfg = max((cfg for cfg in by_bot[bot.id] if cfg.created_at < window[1]),
                          key=lambda cfg: cfg.version, default=None)
                if cfg is not None and (not no_corners or cfg.market_scope != "corners_only"):
                    result[name].append(dict(id=bot.id, name=cfg.name, strategy=cfg.strategy, settled=0,
                                             valid_settlements=0, risk_category=None, _early_week_matches=set(),
                                             early_week_settled=0))
    return windows, result


def _snapshot(db, now, *, no_corners=False, week_start=None, weekend_start=None):
    global _cached, _cached_without_corners
    with _lock:
        revision = _revision(db, now)
        windows = periods(now, week_start=week_start, weekend_start=weekend_start)
        period_key = tuple((windows[name][0], now < windows[name][1]) for name in PERIODS if name != "historical")
        key = (db.get_bind().engine, period_key, revision)
        cached = _cached_without_corners if no_corners else _cached
        if cached and cached[0] == key and now >= cached[1] and now - cached[1] < timedelta(seconds=120):
            return cached[1:], True
        windows, rows = _build(db, now, no_corners=no_corners, week_start=week_start, weekend_start=weekend_start)
        cached = (key, now, windows, rows, revision[0][1])
        if no_corners:
            _cached_without_corners = cached
        else:
            _cached = cached
        return cached[1:], False


def score_breakdown(row, weights):
    coverage = sum(weights[k] for k, v in row["components"].items() if v is not None)
    if not coverage:
        return None, {}
    n = row["matches"]
    strength = n / (n + supervisor.MIN_OBSERVATION_N)
    participation = min(1., row["volume_cents"] / max(1, row["opening_cents"]))
    contributions = {}
    for key, value in row["components"].items():
        if value is None:
            continue
        signal = value - (100 if key == "protection" else 50)
        if key in ("efficiency", "consistency") and signal > 0:
            signal *= participation if row["profit_cents"] > 0 else 0
        contributions[key] = signal * weights[key] / coverage * strength
    return round(max(0., min(100., 50 + sum(contributions.values()))), 2), contributions


def _score(row, weights):
    return score_breakdown(row, weights)[0]


def _sort_value(row, mode):
    if mode == "profit":
        return row["profit_cents"]
    if mode == "efficiency":
        return row["roi"]
    if mode == "defensive":
        return row["components"]["protection"]
    return row["score"]


def _equivalents(rows, group):
    exact = defaultdict(list)
    for row in rows:
        exact[row["_operations"]].append(row)
    if not group:
        return [(r, []) for r in rows]
    return [(members[0], members[1:]) for members in exact.values()]


def _similar(rows):
    """Only compare P&L on identical contract sets. Avoid an all-bot pair scan."""
    universes = defaultdict(list)
    results = defaultdict(list)
    for row in rows:
        pnl = defaultdict(int)
        for match, market, _, outcome, profit, _ in row["_operations"]:
            if outcome in ("won","lost"):
                pnl[match,market] += profit
        key = tuple(pnl)
        if row["matches"] < 5 or len(set(pnl.values())) < 2:
            continue
        vector = tuple(pnl.values())
        representatives = universes[key]
        for lead, previous in representatives:
            value = correlation(previous,vector)
            if value >= CORRELATED:
                results[lead].append(dict(id=row["id"], name=row["name"], correlation=round(value,3)))
                break
        else:
            representatives.append((row["id"],vector))
    return results


def _public(row):
    return {key:value for key,value in row.items() if not key.startswith("_")}


def _ranking(rows, mode, weights, group, *, similarities=True):
    scored = [dict(r, score=value, score_contributions=detail) for r in rows
              for value, detail in [score_breakdown(r,weights)]]
    values = [(_sort_value(r,mode),r) for r in scored]
    values.sort(key=lambda t:(t[0] is None, -(t[0] or 0), -t[1]["matches"], t[1]["id"]))
    equivalent = _equivalents([r for _,r in values],group)
    similar = _similar([r for r,_ in equivalent]) if similarities else {}
    configurations = defaultdict(list)
    if similarities:
        for r in scored:
            configurations[r["_configuration"]].append(r)
    rendered = []
    previous = None
    rank = 0
    for index,(row, members) in enumerate(equivalent, 1):
        value = _sort_value(row,mode)
        if not rendered or value != previous:
            rank = index
        previous = value
        exact_ids = {r["id"] for r in members}
        configuration_peers = [dict(id=r["id"],name=r["name"]) for r in configurations[row["_configuration"]]
                               if r["id"] != row["id"] and r["id"] not in exact_ids]
        rendered.append(dict(**_public(row), position=rank, equivalent_count=len(members),
                             configuration_peers=configuration_peers,
                             equivalent_bots=[dict(id=r["id"],name=r["name"]) for r in members],
                             correlated_bots=similar.get(row["id"],[])))
    for index, row in enumerate(rendered):
        neighbors = rendered[max(0,index-1):index] + rendered[index+1:index+2]
        value = _sort_value(row,mode)
        threshold = 0 if mode=="profit" else .0025 if mode=="efficiency" else CLOSE_SCORE
        row["tied"] = value is not None and any(_sort_value(r,mode)==value for r in neighbors)
        row["near"] = value is not None and any((other:=_sort_value(r,mode)) is not None and 0<abs(other-value)<=threshold
                                                for r in neighbors)
    return rendered


def report(db, *, period=None, mode="general", strategy=None, category=None, page=1, size=25,
           group=True, weights=None, source="observed", no_corners=False,
           min_settlements=DEFAULT_MIN_SETTLEMENTS, insufficient_page=1, now=None, week_start=None, weekend_start=None):
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    weights = weights or DEFAULT_WEIGHTS
    coverage = None
    if source=="replay":
        from backend.app.services import bot_center_winners_replay
        (computed,windows,rows,coverage), cached = bot_center_winners_replay.snapshot(db,now,no_corners=no_corners)
        settlement = None
        selected = ("historical",)
    else:
        (computed, windows, rows, settlement), cached = _snapshot(db, now, no_corners=no_corners, week_start=week_start, weekend_start=weekend_start)
        selected = (period,) if period else ("weekend","week","historical")
    periods_data = {}
    for name in selected:
        all_rows = rows[name]
        filtered = [r for r in all_rows if (not strategy or r["strategy"]==strategy)
                    and (not category or r["risk_category"]==category)]
        eligible = [r for r in filtered if r["valid_settlements"] >= min_settlements]
        excluded = sorted((r for r in filtered if r["valid_settlements"] < min_settlements),
                          key=lambda row: (-row["valid_settlements"], row["id"]))
        sample_page = min(insufficient_page, max(1, (len(excluded)+size-1)//size))
        ranking = _ranking(eligible,mode,weights,group)
        winner = next((r for r in ranking if _sort_value(r,mode) is not None), None)
        total = len(ranking)
        page_number = min(page,max(1,(total+size-1)//size))
        start, end = windows[name]
        general = _ranking([r for r in all_rows if r["valid_settlements"] >= min_settlements],
                           "general",weights,False,similarities=False)
        leaders, strategies = {}, {}
        for r in general:
            if r["score"] is None:
                continue
            leaders.setdefault(r["risk_category"],r)
            strategies.setdefault(r["strategy"],r)
        periods_data[name] = dict(start=iso(start),end=iso(end),end_exclusive=True, in_progress=name != "historical" and start <= now < end, bots=len(all_rows),
                                  settlements=sum(r["valid_settlements"] for r in all_rows), winner=winner, category_leaders=leaders,
                                  strategy_leaders=strategies if mode=="strategy" else {},
                                  early_week_matches=len(set().union(*(r["_early_week_matches"] for r in all_rows))),
                                  early_week_settled=sum(r["early_week_settled"] for r in all_rows),
                                  eligible=len(eligible), insufficient=len(excluded), insufficient_page=sample_page,
                                  insufficient_rows=[{key:r[key] for key in ("id","name","strategy","valid_settlements")}
                                                     for r in excluded[(sample_page-1)*size:sample_page*size]],
                                  total=total,page=page_number,page_size=size,
                                  rows=ranking[(page_number-1)*size:page_number*size])
    calendar = _calendar_options(now, windows["historical"][0]) if source == "observed" else {}
    return dict(calendar=calendar, computed_at=iso(computed), last_settlement_at=iso(settlement), update_status="cached" if cached else "updated",
                weights=weights, min_settlements=min_settlements, periods=periods_data, categories=list(coliseum.CATEGORIES), source=source, coverage=coverage)
