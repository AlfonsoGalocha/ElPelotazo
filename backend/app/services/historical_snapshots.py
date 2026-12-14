"""Materialize research results outside the interactive ranking request."""

from datetime import datetime, timezone
from fcntl import LOCK_EX, LOCK_NB, flock
from functools import lru_cache
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import text

from backend.app.db.database import SessionLocal
from backend.app.services import capital_ranking as rank, historical_equilibrium as eq

log = logging.getLogger(__name__)
DIRECTORY = Path(os.environ.get("ELPELOTAZO_RESEARCH_CACHE", "data/cache/historical-equilibrium"))
VERSION = 4
SCOPES = ("all", "primary", "experimental")
SCHEDULED_PERIODS = ("all", "season")


def path_for(params):
    digest = hashlib.sha256(rank._json(params).encode()).hexdigest()[:20]
    return DIRECTORY / f"v{VERSION}-{digest}.json.gz"


@lru_cache(maxsize=3)
def _load(path, inode, modified, size):
    # Atomic replacement changes this key even when workers share a volume.
    with gzip.open(path, "rt", encoding="utf-8") as file:
        return json.load(file)


def read(params):
    path = path_for(params)
    try:
        version = path.stat()
        return _load(path, version.st_ino, version.st_mtime_ns, version.st_size)
    except (OSError, EOFError, ValueError):
        return None


def parameters(scope="all", period="all", competition=None, lower=None, upper=None, round_number=None):
    return dict(scope=scope, period=period, competition=competition,
                lower=lower.isoformat() if lower else None, upper=upper.isoformat() if upper else None,
                round_number=round_number)


def _revision(db, now, period):
    # Captures are immutable. Result edits on captured matches, settlement
    # updates, and capital configuration retirement invalidate the snapshot.
    row = db.execute(text("""
        SELECT (SELECT max(captured_at) FROM strategy_captures),
               (SELECT max(settled_at) FROM prediction_results),
               (SELECT max(id) FROM corner_observations),
               (SELECT max(created_at) FROM capital_method_configs),
               (SELECT max(retired_at) FROM capital_method_configs),
               (SELECT sum(hashtext(concat_ws('|', m.id, m.status, m.kickoff_utc,
                                             m.home_goals, m.away_goals))::bigint)
                FROM strategy_captures c JOIN matches m ON m.id=c.match_id)
    """)).one()
    clock = now.replace(hour=0, minute=0) if period in ("all", "season") else now.replace(minute=0)
    return rank._json((*row, clock))


def materialize(params, *, force=False, now=None, strict_observed=False):
    from datetime import date

    now = now or datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    path = path_for(params)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            return
        with SessionLocal() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                revision = _revision(db, now, params["period"])
            else:
                revision = now.isoformat()
            saved = read(params)
            if not force and saved and saved.get("revision") == revision:
                return
            args = {**params, **{k: date.fromisoformat(params[k]) if params[k] else None for k in ("lower", "upper")}}
            data = rank._build(db, **args, market_scope="combined", accumulated=False, capital=30000,
                               now=now, compact=True, research=True, strict_observed=strict_observed)
        data["sensitivity"] = eq.sensitivity(data["rows"])
        data["revision"] = revision
        data["generated_at"] = datetime.now(timezone.utc).isoformat()
        temp = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as file:
                temp = Path(file.name)
                with gzip.open(file, "wt", encoding="utf-8") as target:
                    json.dump(data, target, allow_nan=False)
            temp.replace(path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        log.info("Materialized %s/%s with %s rows", params["scope"], params["period"], len(data["rows"]))


def refresh(params, *, force=False):
    try:
        materialize(params, force=force)
    except Exception:
        log.exception("Unable to materialize historical ranking %s", params)


def report(params, background, *, category, page, size, minimum, strategy, band, method, market,
           positive, drawdown, column_sort, direction, predictive=False, detail=None, refresh_token=0):
    data = read(params)
    now = datetime.now(timezone.utc)
    age = (now - eq.stamp(data["generated_at"])).total_seconds() if data else None
    forced = bool(data and refresh_token > eq.stamp(data["generated_at"]).timestamp()*1000)
    if age is None or age >= 900 or forced:
        background.add_task(refresh, params, force=forced)
    if data is None:
        stamp = now.isoformat()
        return dict(rows=[], top=[], start=stamp, end=stamp, detail=None, evaluated=0, eligible=0,
                    pages=1, page=1, total=0, min_settled=minimum, below_min_settled=0, refreshing=True,
                    pending_settlements=[], provisional=True)

    if predictive:
        rows = [r for r in data["rows"] if r["method"] == "fijo_10" and r.get("prediction_quality")]
        data = {**data, "rows": [dict(
            r, eligible=True, classification_sample=r["prediction_quality"]["sample"],
            predictive={**r["prediction_quality"], "settled": r["prediction_quality"]["sample"]},
        ) for r in rows]}
        category = "predictive" if category == "equilibrium" else category
        method = None
    if detail:
        data = {**data, "rows": [r for r in data["rows"] if r["id"] == detail]}
        minimum = 0

    result = rank._format_compact(data, category, page, size, minimum, strategy, band, method,
                                  market, positive, drawdown, column_sort, direction)
    result.pop("revision", None)
    if data.get("generated_at"):
        result["generated_at"] = data["generated_at"]
    return {**result, "refreshing": bool(age >= 900 or forced), "provisional": True}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    for period in SCHEDULED_PERIODS:
        for scope in SCOPES:
            refresh(parameters(scope, period))
