"""Transactional publication to the existing shared research-data volume."""
from datetime import date, timedelta
from fcntl import LOCK_EX, LOCK_NB, flock
from functools import lru_cache
import gzip
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import text

from backend.app.db.database import SessionLocal
from backend.app.services import adaptive_selector as selector, adaptive_selector_progressive as progressive, capital_lab as lab

log = logging.getLogger(__name__)
DIRECTORY = Path(os.environ.get("ELPELOTAZO_SELECTOR_DATA", "data/adaptive-selector")) / selector.VERSION
V2_DIRECTORY = DIRECTORY.with_name(progressive.VERSION)
REFERENCES = ("selector", "fixed", "equilibrium", "previous", "same_picks_fixed", "fixed_alternative")


def read(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return None


def write(path, data):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            with gzip.open(file, "wt", encoding="utf-8") as target:
                json.dump(data, target, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def decision_path(mode, kind, day):
    return DIRECTORY / f"decision-{mode}-{kind}-{day}.json.gz"


def persist_decision(mode, result, selected_at, version=selector.VERSION):
    path = decision_path(mode, result["kind"], result["day"])
    if path.exists():
        return read(path)
    if mode == "prospective" and selected_at and selected_at >= selector.rank._stamp(result["start"]):
        raise ValueError("La elección prospectiva ya no puede publicarse")
    result = {**result, "mode": mode, "selected_at": selector.stamp(selected_at) if selected_at else None,
              "version": version, "engine": f"capital-batch-v1/replay-{lab.MATH_VERSION}"}
    write(path, result)
    return result


def missed(kind, day):
    start, end = selector.period(kind, day)
    return dict(kind=kind, day=day.isoformat(), start=selector.stamp(start), end=selector.stamp(end),
                cutoff=selector.stamp(start), choice=None, references={}, alternatives=[], status="missed",
                reason="No quedó registrada una elección antes del inicio del periodo.")


def records():
    return [read(path) for path in sorted(DIRECTORY.glob("decision-*.json.gz"))]


def revision(db):
    row = db.execute(text("""
        SELECT (SELECT max(captured_at) FROM strategy_captures),
               (SELECT max(settled_at) FROM prediction_results),
               (SELECT count(*) FROM prediction_results),
               (SELECT max(created_at) FROM capital_method_configs),
               (SELECT max(retired_at) FROM capital_method_configs),
               (SELECT max(fetched_at) FROM provider_responses WHERE operation = 'verified_early_payout')
    """)).one()
    return [str(value) for value in row]


def run(archive, first, now, clock=selector.utcnow, *, algorithm=selector):
    today = selector.madrid_day(now)
    state_path = DIRECTORY / "activation.json.gz"
    activation = read(state_path)
    if activation is None:
        for kind in selector.KINDS:
            for day in selector.period_starts(kind, first, today):
                start, end = selector.period(kind, day)
                path = decision_path("walk_forward", kind, day)
                if end > now or path.exists():
                    continue
                cutoff = start - timedelta(hours=1)
                result = algorithm.select(archive, kind, day, cutoff, first)
                persist_decision("walk_forward", result, None, algorithm.VERSION)
                print(f"[selector] {kind} {day}: {result['status']}, {result['scored']} con evidencia", flush=True)
                archive.clear_replays()
        return None

    enabled_at = selector.rank._stamp(activation["at"])
    for kind in selector.KINDS:
        for day in selector.period_starts(kind, selector.madrid_day(enabled_at), today + timedelta(days=1)):
            start, _ = selector.period(kind, day)
            path = decision_path("prospective", kind, day)
            if path.exists() or start <= enabled_at:
                continue
            current = clock()
            if current >= start:
                persist_decision("prospective", missed(kind, day), None, algorithm.VERSION)
            elif current >= start - timedelta(hours=1):
                result = algorithm.select(archive, kind, day, now, first)
                if algorithm is progressive:
                    result["references"]["fixed_alternative"] = activation.get("fixed_alternative")
                selected_at = clock()
                if selected_at < start:
                    persist_decision("prospective", result, selected_at, algorithm.VERSION)
                else:
                    persist_decision("prospective", missed(kind, day), None, algorithm.VERSION)
                archive.clear_replays()
    return activation


def materialize(archive, now, choices, previous):
    entries = []
    summaries = {}
    saved = {(r["mode"], r["kind"], r["day"]): r for r in (previous or {}).get("entries", [])
             if (previous or {}).get("revision", [0])[0] == 2}
    for mode in ("walk_forward", "prospective"):
        for kind in selector.KINDS:
            banks = dict.fromkeys(REFERENCES, selector.BANK)
            curves = {key: [] for key in REFERENCES}
            deltas = {key: [] for key in REFERENCES if key != "selector"}
            comparable = {key: [] for key in deltas}
            unresolved = {}
            positive = 0
            periods = 0
            for record in sorted((r for r in choices if r["mode"] == mode and r["kind"] == kind), key=lambda r: r["day"]):
                end = selector.rank._stamp(record["end"])
                # Older results already published retain the bank context of their predecessor.
                key = (mode, kind, record["day"])
                start = selector.rank._stamp(record["start"])
                for name, (candidate, prior_start, prior_end, opening) in list(unresolved.items()):
                    if start > now:
                        continue
                    pending = archive.run(candidate, prior_start, prior_end, start, bank=opening)["metrics"]
                    if not pending["pending"]:
                        banks[name] = pending["final_capital_cents"]
                        del unresolved[name]
                old = saved.get(key)
                if old and old.get("final") and old.get("opening_banks") == banks:
                    evaluation = old["evaluation"]
                else:
                    evaluation = selector.evaluate(archive, record, now, banks)
                    if record.get("variants") and now > start:
                        fixed = evaluation["comparison"].get("fixed")
                        evaluation["variants"] = {}
                        for label, variant in record["variants"].items():
                            candidate = variant["candidate"]
                            if not candidate:
                                continue
                            result = selector.public_metrics(archive.run(candidate, start, end, now))
                            result["delta_fixed_cents"] = (result["metrics"]["net_profit_cents"] -
                                fixed["metrics"]["net_profit_cents"]) if fixed else None
                            evaluation["variants"][label] = result
                comparison = evaluation["comparison"]
                final = end <= now and all(not row["metrics"]["pending"] for row in comparison.values())
                entries.append({**record, "evaluation": evaluation, "final": final, "opening_banks": banks.copy()})
                if final and (chosen := comparison.get("selector")) and chosen["metrics"]["volume_cents"]:
                    periods += 1
                    gain = chosen["metrics"]["net_profit_cents"]
                    positive += gain > 0
                    for name in deltas:
                        control = comparison.get(name)
                        if control:
                            pair = (record["day"], gain - control["metrics"]["net_profit_cents"])
                            deltas[name].append(pair)
                            x, y = chosen["metrics"]["peak_exposure_pct"], control["metrics"]["peak_exposure_pct"]
                            if x is not None and y is not None and abs(x - y) <= .05:
                                comparable[name].append(pair)
                for name, row in comparison.items():
                    value = row["cumulative"]
                    if value is not None:
                        closing = value["metrics"]["final_capital_cents"]
                        curves[name].append({"at": record["start"], "equity_cents": closing})
                        # Keep funded capital reserved if timely evidence is missing.
                        if selector.rank._stamp(record["start"]) <= now:
                            next_day = date.fromisoformat(record["day"]) + timedelta(days=7)
                            local_end = selector.period(kind, next_day)[0]
                            roll_cutoff = min(now, local_end)
                            roll = archive.run(row["candidate"], selector.rank._stamp(record["start"]),
                                               end, roll_cutoff, bank=banks[name])
                            if roll["metrics"]["pending"]:
                                unresolved[name] = (row["candidate"], start, end, banks[name])
                                banks[name] = None
                            else:
                                banks[name] = roll["metrics"]["final_capital_cents"]
                archive.clear_replays()
            summaries[f"{mode}:{kind}"] = dict(curves=curves, paired={k: selector.paired_summary(v) for k, v in deltas.items()},
                                              comparable_exposure={k: selector.paired_summary(v) for k, v in comparable.items()},
                                              periods=periods, positive_periods=positive)
    return entries, summaries


def next_previews(archive, first, now):
    today = selector.madrid_day(now)
    previews = []
    for kind in selector.KINDS:
        day = next(d for d in selector.period_starts(kind, today, today + timedelta(days=7))
                   if selector.period(kind, d)[0] > now)
        result = progressive.select(archive, kind, day, now, first)
        previews.append({k: result[k] for k in ("kind", "day", "start", "end", "cutoff", "choice", "evidence", "reason", "variants")})
        archive.clear_replays()
    return previews


def refresh(algorithm=selector):
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with (DIRECTORY / "job.lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            return
        now = selector.utcnow()
        with SessionLocal() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            first = lab.first_capture_at(db)
            if first is None:
                return
            data_revision = revision(db)
            archive = selector.Archive(db)
            activation = run(archive, selector.madrid_day(first), now, algorithm=algorithm)
            listing = records()
            previous = read(DIRECTORY / "report.json.gz")
            key = [2, data_revision, len(listing), selector.madrid_day(now).isoformat()]
            if activation and previous and previous.get("revision") == key:
                return
            entries, summaries = materialize(archive, now, listing, previous)
            previews = next_previews(archive, selector.madrid_day(first), now) if algorithm is progressive else []
            if activation is None:
                activation = {"at": selector.stamp(selector.utcnow())}
                candidate = next((p["choice"] for p in sorted(previews, key=lambda p: p["start"]) if p["choice"]), None)
                if candidate:
                    activation["fixed_alternative"] = candidate
                    activation["alternative_cutoff"] = selector.stamp(now)
            write(DIRECTORY / "report.json.gz", dict(
                version=algorithm.VERSION, previews=previews, engine=f"capital-batch-v1/replay-{lab.MATH_VERSION}", activation=activation,
                first_capture=selector.stamp(first), generated_at=selector.stamp(now), revision=key, entries=entries,
                summaries=summaries, weights=selector.WEIGHTS, context_enabled=False,
            ))
            if not (DIRECTORY / "activation.json.gz").exists():
                write(DIRECTORY / "activation.json.gz", activation)
            log.info("Materialized %s adaptive selector periods", len(entries))


@lru_cache(maxsize=2)
def _public_report(path, modified, inode):
    data = read(path)
    if data is None:
        return dict(version=selector.VERSION, entries=[], summaries={}, generated_at=None)
    entries = [
        {**{k: v for k, v in record.items() if k not in ("ranking_evidence", "evaluation")},
         "evaluation": {k: v for k, v in record["evaluation"].items() if k != "universe_results"}}
        for record in data["entries"]
    ]
    return {**data, "entries": entries}


def _report(directory):
    path = directory / "report.json.gz"
    try:
        version = path.stat()
    except FileNotFoundError:
        return dict(version=directory.name, entries=[], summaries={}, generated_at=None)
    return _public_report(path, version.st_mtime_ns, version.st_ino)


def report():
    return {**_report(V2_DIRECTORY), "legacy": _report(DIRECTORY)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if "--progressive" in sys.argv:
        DIRECTORY = V2_DIRECTORY
        refresh(progressive)
    else:
        refresh()
