"""Read-only comparisons over immutable prospective observations."""
from datetime import timedelta
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match, MatchOddsHistory
from backend.app.db.models.publication import PrematchEvent
from backend.app.services import capital_lab, capital_ranking, strategy_shadow
from backend.app.market.clv import compute_clv
from backend.app.services.prediction_service import ALL_MARKET_TO_ODDS_LOOKUP
from backend.app.services.prematch import PROTOCOLS, policy, utcnow
from backend.app.services.publication_service import selection_outcome
from backend.app.services.strategy_dashboard import selection_calibration


def _records(db, version, lower, upper, competition, protocol):
    kind = PrematchEvent.kind == "close" if protocol != "early_12h" else PrematchEvent.kind == "evaluation"
    query = (select(PrematchEvent, Match).join(Match, Match.id == PrematchEvent.match_id)
             .join(Competition, Match.competition_id == Competition.id)
             .where(PrematchEvent.version == version, kind)
             .options(joinedload(Match.home_team), joinedload(Match.away_team),
                      joinedload(Match.statistics), joinedload(Match.competition))
             .order_by(PrematchEvent.observed_at, PrematchEvent.match_id))
    if lower:
        query = query.where(PrematchEvent.scheduled_kickoff >= lower)
    if upper:
        query = query.where(PrematchEvent.scheduled_kickoff < upper)
    if competition:
        query = query.where(Competition.code == competition)
    return db.execute(query).yield_per(30)


def _outcome(match, kickoff, market):
    if match.status in ("cancelled", "postponed") or match.kickoff_utc != kickoff:
        return "void"
    if match.status != "finished":
        return "pending"
    corners = None
    stats = match.statistics
    if stats and stats.home_corners is not None and stats.away_corners is not None:
        corners = stats.home_corners + stats.away_corners
    outcome = selection_outcome(market, match.home_goals, match.away_goals, corners)
    return "unverified" if outcome is None else "won" if outcome else "lost"


def rows_for_protocol(db, protocol, strategy, band, cohort, competition, lower, upper, market=None, records=None):
    if protocol == "original_5h":
        rows = strategy_shadow.strategy_report(
            db, strategy=strategy, band=band, competition=competition, scope="all",
            market=market or (None if cohort == "all" else cohort), date_from=lower,
            date_to=upper - timedelta(days=1) if upper else None, capital_history=True,
        )["history"]
        return rows, [(row, row["decisions"][strategy]) for row in rows if row["decisions"].get(strategy)]

    key = f"{strategy}:{band}:{cohort}"
    fixtures = {}
    selected = {}
    if records is None:
        records = _records(db, policy()["version"], lower, upper, competition, protocol)
    for event, match in records:
        if match.id in selected:
            continue
        fixture = {"match_id": match.id, "match": f"{match.home_team.canonical_name} – {match.away_team.canonical_name}",
                   "league": match.competition.code, "kickoff": event.scheduled_kickoff.isoformat() + "Z",
                   "capital_round_key": (match.competition_id, match.round_name or match.matchday)}
        fixtures[match.id] = fixture
        state = event.payload["states"].get(key, {})
        pick = state.get("initial" if protocol == "early_12h" else "execution")
        if not pick:
            continue
        if market and pick["market"] != market:
            selected[match.id] = None  # The first eligible execution is immutable under a display filter.
            continue
        decision_at = event.observed_at.isoformat() if protocol == "early_12h" else pick["recorded_at_execution"]
        row = {**fixture, "capture": decision_at + "Z"}
        decision = {**row, **pick, "outcome": _outcome(match, event.scheduled_kickoff, pick["market"]),
                    "initial_price": state.get("initial", {}).get("price") if state.get("initial") else None,
                    "best_price": state.get("best", {}).get("price") if state.get("best") else None,
                    "execution_price": pick["price"], "changes": 0 if protocol == "early_12h" else state["changes"]}
        if protocol == "historical_best":
            if not decision["best_price"]:
                continue
            decision["price"] = decision["best_price"]
        selected[match.id] = (row, decision)
    return list(fixtures.values()), [item for item in selected.values() if item]


def _closing_values(db, selected):
    if not selected:
        return []
    tickets = {row["match_id"]: (row, pick) for row, pick in selected
               if pick["outcome"] in ("won", "lost") and pick.get("bookmaker")}
    if not tickets:
        return []
    lower_limit = Match.kickoff_utc - timedelta(minutes=30)
    query = select(MatchOddsHistory).join(Match, Match.id == MatchOddsHistory.match_id).where(
        MatchOddsHistory.match_id.in_(tickets), MatchOddsHistory.snapshot_type == "pre_match",
        MatchOddsHistory.recorded_at < Match.kickoff_utc,
        MatchOddsHistory.provider_updated_at <= MatchOddsHistory.fetched_at,
        MatchOddsHistory.fetched_at <= MatchOddsHistory.recorded_at,
    )
    if db.get_bind().dialect.name == "postgresql":
        query = query.where(MatchOddsHistory.provider_updated_at >= lower_limit)
    quotes = {}
    for quote in db.scalars(query.order_by(MatchOddsHistory.recorded_at.desc(), MatchOddsHistory.id.desc())):
        row, pick = tickets[quote.match_id]
        kickoff = capital_ranking._stamp(row["kickoff"])
        if not kickoff - timedelta(minutes=30) <= quote.provider_updated_at < kickoff:
            continue
        if ALL_MARKET_TO_ODDS_LOOKUP.get(pick["market"]) == (quote.market, quote.line, quote.selection) and quote.bookmaker == pick["bookmaker"]:
            quotes.setdefault(quote.match_id, quote.price)
    return [value for uid, price in quotes.items()
            if (value := compute_clv(tickets[uid][1]["price"], price)) is not None]


def ranking(db, protocol, cohort, competition, lower, upper, market, capital):
    if protocol not in ("early_12h", "dynamic_12h_3h30"):
        raise ValueError("Clasificación disponible para los dos protocolos nuevos ejecutables")
    config = policy()
    now = utcnow().replace(second=0, microsecond=0)
    cutoff = min(upper, now) if upper else now
    records = list(_records(db, config["version"], lower, upper, competition, protocol))
    if not records:
        return {"top": [], "evaluated": 0}
    start = lower or min(event.scheduled_kickoff for event, _ in records)
    inputs = capital_lab.HistoricalInputs(db)
    scenarios = {}
    ids = set()
    for strategy in strategy_shadow.WEIGHTS:
        for band in strategy_shadow.BANDS:
            fixtures, selected = rows_for_protocol(db, protocol, strategy, band, cohort, competition, lower, upper, market,
                                                    records=records)
            selected = [(row, pick) for row, pick in selected if capital_ranking._stamp(row["capture"]) < cutoff]
            ids.update(row["match_id"] for row, _ in selected)
            scenarios[strategy, band] = selected, {row["match_id"] for row in fixtures}
    inputs.load_reliability([item for selected, _ in scenarios.values() for item in selected])
    evidence = capital_lab._settlement_evidence(db, ids)
    methods = capital_ranking._catalog(db)
    results = []
    for (strategy, band), (selected, members) in scenarios.items():
        for name, cfg in methods.items():
            if getattr(cfg, "is_stress_test", False) or cfg.method == "optimal_fraction" and cfg.params.get("universe"):
                continue
            row, _ = capital_ranking._scenario(cfg, selected, members, inputs, evidence, start, cutoff, False, capital)
            row.update(id=f"{strategy}:{band}:{name}", strategy=strategy, band=band,
                       evidence={"status": "retrospective"})
            results.append(row)
    data = {"rows": results, "detail": None, "start": start.isoformat() + "Z",
            "end": cutoff.isoformat() + "Z", "mode": "independent"}
    return capital_ranking._format(data, capital_ranking.quality.DEFAULT_WEIGHTS, "general", None, True, 1, 3)


def report(db, protocol, strategy, band, cohort, competition, lower, upper, market, method, capital, page, size):
    fixtures, selected = rows_for_protocol(db, protocol, strategy, band, cohort, competition, lower, upper, market)
    tickets = [decision for _, decision in selected]
    settled = [ticket for ticket in tickets if ticket["outcome"] in ("won", "lost")]
    pairs = [(ticket["probability"], ticket["outcome"] == "won", ticket["kickoff"]) for ticket in settled]
    by_protocol = strategy_shadow.economics(tickets)
    wins = sum(outcome for _, outcome, _ in pairs)
    methods = capital_ranking._catalog(db)
    simulation = None
    if method:
        config = methods.get(method)
        if config is None or getattr(config, "is_stress_test", False):
            raise ValueError("Método de capital no disponible")
        if config.method == "optimal_fraction" and config.params.get("universe") and protocol != PROTOCOLS[0]:
            raise ValueError("Este escenario optimizado está vinculado a su protocolo original")
        timing = capital_lab._observed_history_times(db, selected)
        simulation = capital_lab._replay(capital_lab.HistoricalInputs(db), selected, len(fixtures),
                                         config.method, config.params, capital, "cumulative", timing).summary()
    def average(key, rows):
        values = [row[key] for row in rows if row.get(key) is not None]
        return mean(values) if values else None
    clv = _closing_values(db, selected) if protocol != "historical_best" else []
    return {"protocol": protocol, "theoretical": protocol == "historical_best",
            "version": policy()["version"] if protocol != PROTOCOLS[0] else strategy_shadow.SCHEMA_VERSION,
            "fixtures": len(fixtures), "total": len(tickets), "wins": wins, "losses": len(pairs) - wins,
            "probability": strategy_shadow._probability_metrics(pairs),
            "calibration": selection_calibration(settled, strategy_shadow._probability_metrics),
            "price": average("price", tickets), "ev": average("ev", tickets),
            "initial_price": average("initial_price", tickets), "best_price": average("best_price", tickets),
            "execution_price": average("execution_price", tickets),
            "changes": sum(ticket.get("changes", 0) for ticket in tickets),
            "stable": strategy_shadow.economics([t for t in tickets if not t.get("changes")]),
            "replaced": strategy_shadow.economics([t for t in tickets if t.get("changes")]),
            "economics": by_protocol, "clv": mean(clv) if clv else None, "clv_n": len(clv), "simulation": simulation,
            "methods": [name for name, cfg in methods.items() if not getattr(cfg, "is_stress_test", False)],
            "rows": sorted(tickets, key=lambda row: row["kickoff"], reverse=True)[(page-1)*size:page*size]}
