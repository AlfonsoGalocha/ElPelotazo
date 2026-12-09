"""Reconstruct archived configurations with Capital Lab, never updating bot ledgers."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from threading import Lock
from types import SimpleNamespace

from sqlalchemy import func

from backend.app.db.models.bot_center import Bot, BotConfig
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture
from backend.app.services import bot_center_winners as winners, capital_lab as lab, coliseum
from backend.app.services.capital_methods import METHOD_SIZERS

_lock = Lock()
_cached = {}


def stamp(value):
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return date.astimezone(timezone.utc).replace(tzinfo=None) if date.tzinfo else date


def admissible(row, pick, cutoff):
    """Frozen quote/prediction references and their archived availability times."""
    if not pick.get("prediction_id") or not pick.get("quote_id"):
        return False
    try:
        capture = stamp(row["capture"])
        return (capture < stamp(row["kickoff"]) <= cutoff
                and all(stamp(pick[key]) <= capture for key in ("prediction_at","recorded_at","fetched_at")))
    except (TypeError, ValueError, KeyError, AttributeError):
        return False


def verified_clock(inputs, selected, now):
    timing = lab._observed_history_times(inputs.db, selected, evidence=inputs.settlement_evidence(
        {row["match_id"] for row, _ in selected}))
    usable = []
    observed = 0
    for row, pick in selected:
        match = row["match_id"]
        if match in timing.observed and timing[match] <= now and pick["outcome"] in ("won","lost"):
            observed += 1
        else:
            # Unknown or late availability cannot release cash or enter the CAI history.
            timing[match] = now + timedelta(days=1)
            pick = {**pick, "outcome":"pending", "economic_outcome":"pending"}
        usable.append((row,pick))
    return usable,timing,observed


def replay_rows(db, now, *, no_corners=False):
    inputs = lab.HistoricalInputs(db, settlement_mode="traditional")
    configs = (db.query(Bot,BotConfig).join(BotConfig,BotConfig.bot_id==Bot.id)
               .filter(BotConfig.created_at<=now).order_by(Bot.id,BotConfig.version).all())
    sources, replays = {}, {}
    archive = db.query(func.min(Match.kickoff_utc),func.count(StrategyCapture.match_id)).join(
        StrategyCapture,StrategyCapture.match_id==Match.id).filter(
            StrategyCapture.captured_at<Match.kickoff_utc,Match.kickoff_utc<=now).one()
    first = None
    prepared = []
    excluded = defaultdict(int)
    supported = set(METHOD_SIZERS) | {"cai","six_percent"}
    for bot,cfg in configs:
        if (cfg.capital_method not in supported or cfg.exposure_rules or cfg.decision_timestamp_offset_minutes
                or cfg.adaptive_policy or cfg.strategy not in lab.strategy_shadow.WEIGHTS
                or cfg.band not in lab.strategy_shadow.BANDS):
            excluded["unsupported_configuration"] += 1
            continue
        scope = {"main":"primary","individual":"all"}.get(cfg.competition_scope,cfg.competition_scope)
        source = (cfg.strategy,cfg.band,cfg.market_scope,scope,tuple(sorted(cfg.competition_codes or [])),
                  tuple(sorted(cfg.allowed_markets or [])))
        if source not in sources:
            raw = inputs.history(band=cfg.band,competition=None,scope=scope,date_from=None,date_to=None,
                                 cohort="all",period=None,round_number=None)
            selected = []
            for row in raw:
                pick = lab._historical_pick(row,cfg.strategy,cfg.market_scope)
                if (pick and (not no_corners or lab._market_scope_matches(pick["market"],"no_corners"))
                        and admissible(row,pick,now) and lab._market_scope_matches(pick["market"],cfg.market_scope)
                        and (not source[4] or row["league"] in source[4])
                        and (not source[5] or pick["market"] in source[5])):
                    selected.append((row,pick))
            sources[source] = verified_clock(inputs,selected,now)
        selected,timing,known = sources[source]
        if not known:
            excluded["no_verified_settlements"] += 1
            continue
        config_key = winners._configuration(cfg)
        # Multiple bots can share the same selection and capital policy.
        if config_key not in replays:
            active = selected
            freeze = cfg.capital_method_params.get("computed_at") if cfg.capital_method=="optimal_fraction" else None
            if freeze:
                active = [(row,pick) for row,pick in active if stamp(row["capture"])>=stamp(freeze)]
            if cfg.capital_method=="cai":
                inputs.load_predictions({p["prediction_id"] for _,p in active if not p.get("research_quality")})
                active = [(r,lab._adaptive_prediction(r,p,inputs.predictions)) for r,p in active]
            restored = lab._replay(inputs,active,len(active),cfg.capital_method,cfg.capital_method_params,
                                   cfg.initial_capital_cents,"cumulative",timing,cutoff=now+timedelta(microseconds=1))
            records = [winners.Decision(t["match_id"],bot.id,cfg.id,stamp(t["decision_at"]),stamp(t["kickoff"]),
                                       t["match_id"],t["market"],t["stake_cents"],t["probability"],t["price"],
                                       stamp(t["settled_at"]) if t.get("settled_at") else None,t["status"],
                                       t["profit_cents"],t["league"]) for t in restored.tickets if t["stake_cents"]]
            replays[config_key] = records, restored.protected_reserve_cents, len(active)
        records,reserve,available = replays[config_key]
        funded = [r for r in records if r.settled_at is not None]
        if not funded:
            excluded["no_funded_settlements"] += 1
            continue
        date = min(r.kickoff_utc for r in funded)
        first = date if first is None else min(first,date)
        prepared.append((bot,cfg,records,reserve,available))
    rows = []
    window = winners.periods(now,first)["historical"]
    policy = coliseum.rules()
    stats = {}
    for bot,cfg,records,reserve,available in prepared:
        records = [r._replace(bot_id=bot.id,bot_config_id=cfg.id,settlement_status=None)
                   if r.settled_at is None else r._replace(bot_id=bot.id,bot_config_id=cfg.id) for r in records]
        observations = [r for r in records if r.settlement_status in ("won","lost")]
        by_operation = {r.id:o for r,o in zip(observations,winners._observations(observations))}
        ledger = SimpleNamespace(initial_capital_cents=cfg.initial_capital_cents,protected_reserve_cents=reserve,
                                 created_at=min(r.decision_at for r in records))
        value = winners._period_row("historical",window,now,bot,ledger,records,sorted(winners._events(records)),
                                    by_operation,{cfg.id:cfg},{cfg.id:winners._configuration(cfg)},
                                    None,None,None,policy,stats,reconstructed=True,no_corners=no_corners)
        if value is not None:
            rows.append(dict(value, replay_config_id=cfg.id, replay_config_version=cfg.version,
                             replay_config_created_at=winners.iso(cfg.created_at), replay_opportunities=available))
    coverage = dict(archive_start=winners.iso(archive[0]), archive_captures=archive[1],
                    reconstruction_start=winners.iso(first), configurations_considered=len(configs), excluded=dict(excluded),
                    engine=f"Capital Lab replay-{lab.MATH_VERSION}")
    return {"historical":window},{"historical":rows},coverage


def snapshot(db, now, *, no_corners=False):
    with _lock:
        caps = db.query(func.count(StrategyCapture.match_id),func.max(StrategyCapture.captured_at)).one()
        configs = db.query(func.count(BotConfig.id),func.max(BotConfig.id)).one()
        key = (db.get_bind().engine,tuple(caps),tuple(configs))
        cached = _cached.get(no_corners)
        if cached and cached[0]==key and timedelta(0)<=now-cached[1]<timedelta(minutes=5):
            return cached[1:], True
        cached = (key,now,*replay_rows(db,now,no_corners=no_corners))
        _cached[no_corners] = cached
        return cached[1:], False
