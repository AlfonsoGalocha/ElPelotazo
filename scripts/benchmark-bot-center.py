"""Isolated PostgreSQL benchmark. Set DATABASE_URL to a fresh bot_center_synthetic DB."""

import json
import resource
from datetime import datetime, timedelta
from time import perf_counter

from fastapi.testclient import TestClient
from sqlalchemy import event, func, text

from backend.app.db.database import SessionLocal, engine, init_db
from backend.app.db.migrate import migrate_bot_center
from backend.app.db.models.bot_center import Bot, BotArenaSnapshot, BotCenterDecision, BotConfig, BotLedger, BotSettlement
from backend.app.main import app
from backend.app.services import bot_center_arena as arena, bot_center_constructor as catalog
from backend.app.services import bot_center_engine as bots, bot_center_supervisor as supervisor, strategy_shadow
from backend.app.db.models.core import Competition, Season, Team
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture

BANDS, WEIGHTS = strategy_shadow.BANDS, strategy_shadow.WEIGHTS
NOW = datetime(2026, 11, 25, 16)

def make_league(db, code="laliga"):
    league = Competition(code=code, name=code, country="Spain")
    db.add(league)
    db.flush()
    season = Season(competition_id=league.id, label="2026/27")
    db.add(season)
    db.flush()
    return league, season


_team_counter = iter(range(2_000_000))


def make_match(db, league, season, *, kickoff, status="scheduled", home_goals=None, away_goals=None, matchday=1):
    n = next(_team_counter)
    home, away = Team(canonical_name=f"Home{n}"), Team(canonical_name=f"Away{n}")
    db.add_all([home, away])
    db.flush()
    match = Match(provider="synthetic_bot_center", provider_id=f"m{home.id}-{away.id}", competition_id=league.id,
                 season_id=season.id, kickoff_utc=kickoff, home_team_id=home.id, away_team_id=away.id,
                 matchday=matchday, status=status, home_goals=home_goals, away_goals=away_goals)
    db.add(match)
    db.flush()
    return match


def decision(*, market="home_win", probability=0.7, price=1.4, bookmaker="Pinnacle"):
    return {"market": market, "line": None, "selection": "home", "price": price, "bookmaker": bookmaker,
           "quote_id": 1, "origin_at": NOW.isoformat(), "fetched_at": NOW.isoformat(), "recorded_at": NOW.isoformat(),
           "reference": {"probability": probability, "houses": 2}, "probabilities": {"original": probability},
           "scores": {"original": 0.5}, "corrected_source": "original", "corrected_model_version_id": None,
           "prediction_id": None, "prediction_source": "stored_prediction", "prediction_at": NOW.isoformat(),
           "model_version_id": None, "probability": probability, "ev": probability * price - 1, "score": 0.5}


def capture_for(match, *, captured_at, decisions):
    full = {f"{s}:{b}": None for s in WEIGHTS for b in BANDS}
    full.update(decisions)
    return StrategyCapture(match_id=match.id, captured_at=captured_at,
                           payload={"version": "test", "bands": BANDS, "common": [], "decisions": full,
                                   "decision_reasons": {}, "blocked_by_quality_gate": []})

assert engine.dialect.name == "postgresql" and engine.url.database.startswith("bot_center_synthetic")
with engine.connect() as conn:
    assert not conn.execute(text("SELECT to_regclass('bots') IS NOT NULL")).scalar_one(), "use an empty database"
init_db()
assert migrate_bot_center(engine) == []
now = datetime(2026, 11, 25, 16)
query_count = 0


@event.listens_for(engine, "before_cursor_execute")
def count(*args):
    global query_count
    query_count += 1


def measure(label, work):
    start, cpu, queries = perf_counter(), resource.getrusage(resource.RUSAGE_SELF), query_count
    value = work()
    after = resource.getrusage(resource.RUSAGE_SELF)
    print(json.dumps(dict(stage=label, seconds=round(perf_counter()-start, 4), queries=query_count-queries,
                          cpu_seconds=round(after.ru_utime+after.ru_stime-cpu.ru_utime-cpu.ru_stime, 3),
                          max_rss_mib=round(after.ru_maxrss/1024, 1), value=value)), flush=True)
    return value


with SessionLocal() as db:
    def seed():
        generated = catalog.ensure_catalog_bots(db, now=now)
        count = len(generated)
        for bot in generated[:2019]:
            bots.start_bot(db, bot.id, now=now)
        db.commit()
        return dict(generated=count, active=min(count, 2019))

    measure("catalog", seed)
    with SessionLocal() as retry:
        assert not catalog.ensure_catalog_bots(retry, now=now)
    league, season = make_league(db)
    db.commit()
    completed = 0
    for target in (10, 25, 50, 100):
        stage = now + timedelta(days=target)
        matches = []
        for i in range(completed, target):
            start = stage + timedelta(hours=2, minutes=(i % 3)*15)
            match = make_match(db, league, season, kickoff=start, matchday=i+1)
            matches.append(match)
            # Vary market, price, estimated edge and outcome across strategies and bands.
            quotes={"principal":1.55,"1.20-1.34":1.29,"1.35-1.50":1.43,"1.51-1.70":1.63,
                    "1.71-1.90":1.78,"1.20-1.90":1.65}
            payload={f"{strategy}:{band}":decision(market="home_win", probability=.66 + ((i+j)%7)*.03,
                                                    price=quotes[band])
                     for j,strategy in enumerate(strategy_shadow.WEIGHTS) for band in strategy_shadow.BANDS}
            db.add(capture_for(match,captured_at=stage-timedelta(minutes=2),decisions=payload))
        db.commit()

        def run(action, at):
            with SessionLocal() as session:
                value = action(session, now=at)
                session.commit()
                return value

        measure(f"{target}:capture", lambda:run(bots.capture_bot_center_due,stage))
        assert measure(f"{target}:capture_restart", lambda:run(bots.capture_bot_center_due,stage)) == 0
        for i, match in enumerate(matches, start=completed):
            match.status, match.home_goals, match.away_goals = "finished", int((i * 13) % 17 < 12)*2, 1
        db.commit()
        cutoff=stage+timedelta(hours=5)
        measure(f"{target}:settle", lambda:run(bots.settle_bot_center_due,cutoff))
        assert measure(f"{target}:settle_restart", lambda:run(bots.settle_bot_center_due,cutoff)) == 0
        measure(f"{target}:arena", lambda:run(arena.refresh_arena_snapshots,cutoff))
        measure(f"{target}:supervisor", lambda:run(supervisor.run_supervisor,cutoff))
        invalid = db.query(BotLedger).filter(
            BotLedger.available_cents + BotLedger.committed_cents + BotLedger.protected_reserve_cents
            != BotLedger.initial_capital_cents + BotLedger.realized_profit_cents - BotLedger.realized_loss_cents,
        ).count()
        assert invalid == 0 and db.query(BotLedger).filter(BotLedger.committed_cents != 0).count() == 0
        measure(f"{target}:db", lambda: {
            "bytes": db.execute(text("SELECT pg_database_size(current_database())")).scalar_one(),
            "decisions": db.query(BotCenterDecision).count(), "settlements": db.query(BotSettlement).count(),
        })
        completed = target

    client = TestClient(app)
    def endpoint(path):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        body = response.json()
        assert len(body["rows"]) <= 25
        return dict(total=body["total"], count=len(body["rows"]), bytes=len(response.content))

    for size in (db.query(Bot).count(), 5000, 10000):
        def expand():
            count=db.query(Bot).count()
            for i in range(count, size):
                bot, _, _ = bots.create_bot(db, name=f"Synthetic API load {i:05d}", family="static",
                    strategy="original", band="principal", capital_method="fixed",
                    capital_method_params={"stake_cents":1000}, initial_capital_cents=30000, now=now)
                db.add(BotArenaSnapshot(bot_id=bot.id, period="cumulative", period_start=arena.CUMULATIVE_PERIOD_START,
                    settled_count=0, net_profit_cents=0, final_capital_cents=30000, computed_at=now))
                if (i-count+1)%200==0:
                    db.flush()
            db.commit()
            return size
        measure(f"{size}:synthetic_catalog",expand)
        for path in ("/bots?page=40&sort_by=name", "/bots?q=Synthetic&sort_by=capital",
                     "/arena?page=40", "/supervisor?page=40&sort_by=evidence", "/decisions?page=40"):
            measure(f"{size}:{path}",lambda:endpoint("/bot-center"+path))
        plan = db.execute(text("""
            EXPLAIN (ANALYZE, BUFFERS) SELECT id FROM bot_center_decisions
            ORDER BY kickoff_utc DESC, id DESC LIMIT 25 OFFSET 975
        """)).scalars().all()
        print(json.dumps(dict(stage=f"{size}:decisions_explain", value=plan)),flush=True)
