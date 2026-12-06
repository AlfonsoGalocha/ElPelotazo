"""Read-only evidence collection and append-only Senate research sessions."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from json import dumps
from statistics import mean

from sqlalchemy import JSON, Column, DateTime, Integer, String, Table, func, select, text

from backend.app.db.database import Base, session_scope
from backend.app.db.models.bot_center import BotCenterDecision as D, BotSettlement as S
from backend.app.db.models.core import Competition
from backend.app.db.models.matches import Match
from backend.app.db.models.publication import StrategyCapture
from backend.app.services.senate_candidates import available_reports, independent_verdicts, nominate, representatives, score_controls
from backend.app.services.senate_debate import debate
from backend.app.services.senate_research import evaluate_hypothesis, hypotheses, paired_comparisons
from backend.app.services.strategy_consensus import MADRID
from backend.app.services.strategy_shadow import WEIGHTS

VERSION = "senate-evidence-v3"
SESSIONS = Table(
    "senate_sessions", Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("revision", String(64), nullable=False, unique=True),
    Column("cutoff", DateTime, nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("payload", JSON, nullable=False),
)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def evidence_rows(db, cutoff):
    """Stream unique recorded decisions and check temporal provenance."""
    return db.execute(
        select(D.id, D.strategy, D.band, D.market_scope, D.match_id, D.market, D.kickoff_utc,
               D.probability, D.odds_price, S.status, D.decision_at, S.settled_at, StrategyCapture.captured_at,
               Competition.code.label("competition"),
               StrategyCapture.payload["selection_policy_version"].as_string().label("policy"))
        .join(S, S.decision_id == D.id)
        .join(StrategyCapture, StrategyCapture.match_id == D.strategy_capture_match_id)
        .join(Match, Match.id == D.match_id)
        .join(Competition, Competition.id == Match.competition_id)
        .where(
            D.strategy.in_(WEIGHTS), D.decision == "selected", D.market.is_not(None),
            D.probability.between(0, 1), D.odds_price > 1, S.status.in_(("won", "lost")),
            StrategyCapture.match_id == D.match_id, StrategyCapture.captured_at <= D.decision_at,
            D.decision_at < D.kickoff_utc,
            D.kickoff_utc <= S.settled_at, S.settled_at <= cutoff,
        ).order_by(D.id).execution_options(yield_per=1000)
    )


def deliberate(rows, *, prior=()):
    # A decision row is evidence of execution. Identical event forecasts replicated
    # by bots provide one predictive observation within their strategy and segment.
    groups = defaultdict(dict)
    observations = set()
    timeline = {}
    for row in rows:
        day = row.kickoff_utc.replace(tzinfo=timezone.utc).astimezone(MADRID).date().isoformat()
        event = (row.match_id, row.market)
        decision_at = getattr(row, "decision_at", None)
        capture_at = getattr(row, "captured_at", None)
        timeline[row.id] = (decision_at, getattr(row, "settled_at", None))
        segment = groups[row.strategy, row.band, row.market_scope]
        observation = (row.id, row.probability, row.odds_price, row.status == "won", day, capture_at,
                       getattr(row, "competition", None) or "sin identificar",
                       getattr(row, "policy", None) or "sin identificar")
        if event not in segment:
            segment[event] = observation
        elif segment[event] is not None and segment[event][1:] != observation[1:]:
            segment[event] = None

    delegations = {strategy: {"strategy": strategy, "evidence": [], "interventions": []} for strategy in WEIGHTS}
    for (strategy, band, market_scope), events in sorted(groups.items()):
        valid = {event: observation for event, observation in events.items() if observation is not None}
        if not valid:
            continue
        observations.update(valid)
        by_day = defaultdict(Decimal)
        for _, _, price, won, day, _, _, _ in valid.values():
            by_day[day] += 10 * (Decimal(str(price)) - 1) if won else -10
        total = sum(by_day.values())
        best_day = max(by_day, key=by_day.get)
        identifier = f"{strategy}:{band}:{market_scope}"
        evidence = {
            "id": identifier, "band": band, "market_scope": market_scope,
            "sample": len(valid), "matches": len({match for match, _ in valid}),
            "days": len(by_day), "wins": sum(won for _, _, _, won, _, _, _, _ in valid.values()),
            "average_probability": mean(p for _, p, _, _, _, _, _, _ in valid.values()),
            "average_odds": mean(price for _, _, price, _, _, _, _, _ in valid.values()),
            "brier": mean((p - won) ** 2 for _, p, _, won, _, _, _, _ in valid.values()),
            "fixed_result_eur": float(round(total, 2)), "best_day": best_day,
            "without_best_day_eur": float(round(total - by_day[best_day], 2)) if len(by_day) > 1 else None,
            "decision_ids": [row[0] for row in valid.values()], "conflicts_excluded": len(events) - len(valid),
        }
        delegation = delegations[strategy]
        delegation["evidence"].append(evidence)
        if total > 0 and evidence["without_best_day_eur"] is not None and evidence["without_best_day_eur"] <= 0:
            delegation["interventions"].extend([
                {"kind": "defensa", "role": "Estratega", "evidence_id": identifier,
                 "text": "El control descriptivo con importe fijo obtuvo un resultado positivo en este segmento."},
                {"kind": "crítica", "role": "Crítico", "evidence_id": identifier,
                 "text": "¿El resultado depende de la jornada más favorable?"},
                {"kind": "réplica", "role": "Auditor", "evidence_id": identifier,
                 "text": "Al retirar la jornada más favorable, el resultado del control deja de ser positivo. La sensibilidad es retrospectiva."},
            ])
    paired = paired_comparisons(groups)
    seen = set()
    evaluations = []
    proposals = hypotheses(paired)
    for session in prior:
        for hypothesis in session["payload"].get("hypotheses", []):
            key = hypothesis["id"]
            if key in seen:
                continue
            seen.add(key)
            comparison = next((row for row in paired if row["id"] == key), None)
            if comparison is None:
                continue
            after = session["cutoff"]
            eligible = {identifier for identifier, (decision, settled) in timeline.items()
                        if decision is not None and settled is not None and after < decision <= settled}
            result = evaluate_hypothesis(hypothesis, comparison, eligible)
            if result:
                evaluations.append({"session_id": session["id"], **result})
    return {
        "version": VERSION, "comparisons": paired,
        "hypotheses": [proposal for proposal in proposals if proposal["id"] not in seen],
        "hypothesis_evaluations": evaluations, "effective_events": len(observations),
        "effective_matches": len({match_id for match_id, _ in observations}),
        "delegations": list(delegations.values()),
        "limitations": [
            "Muestra de selecciones ejecutadas y liquidadas. Puede estar condicionada por elegibilidad y abstenciones.",
            "Importe fijo de 10 € por evento como control descriptivo. Resultado virtual y sin gestión de liquidez.",
            "Brier y log loss emparejados son descriptivos. El filtro de riesgo usa estimaciones ya publicadas.",
        ],
    }


def run(db, cutoff=None, *, weekly=False):
    if db.get_bind().dialect.name == "postgresql":
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(391780419)")):
            return None
    now = utcnow()
    cutoff = cutoff or now
    if cutoff > now:
        raise ValueError("El corte no puede estar en el futuro")
    if weekly:
        last = db.scalar(select(func.max(SESSIONS.c.created_at)))
        if last is not None and last > now - timedelta(days=7):
            return None
    evidence = list(evidence_rows(db, cutoff))
    supervisor_revision, supervisor_rows = available_reports(db, cutoff)
    revision = sha256(dumps([VERSION, [row.id for row in evidence], supervisor_revision]).encode()).hexdigest()
    existing = db.scalar(select(SESSIONS.c.id).where(SESSIONS.c.revision == revision))
    if existing is not None:
        return existing
    prior = db.execute(select(SESSIONS.c.id, SESSIONS.c.cutoff, SESSIONS.c.payload)
                       .where(SESSIONS.c.cutoff < cutoff).order_by(SESSIONS.c.cutoff, SESSIONS.c.id)).mappings().all()
    payload = deliberate(evidence, prior=prior)
    payload["representatives"] = representatives(supervisor_rows)
    payload["debates"] = debate(payload["comparisons"], payload["representatives"])
    for proposal in payload["hypotheses"]:
        agents = payload["representatives"].get(proposal["target"], [])
        proposal["author_bot_id"] = agents[0]["bot_id"] if agents else None
    payload["reputation"] = reputation(prior, payload["hypothesis_evaluations"], cutoff)
    payload["nominations"] = nominate(supervisor_rows, supervisor_revision)
    independent_verdicts(db, payload["nominations"], cutoff)
    payload["control_evaluations"] = follow_controls(db, cutoff, prior)
    return db.scalar(SESSIONS.insert().values(revision=revision, cutoff=cutoff, created_at=now,
                                              payload=payload).returning(SESSIONS.c.id))


def reputation(prior, evaluations, cutoff):
    """Bounded descriptive score with neutral shrinkage and 180-day half-life."""
    authors = {(session["id"], proposal["id"]): (proposal.get("author_bot_id"), session["cutoff"])
               for session in prior for proposal in session["payload"].get("hypotheses", [])}
    counts = defaultdict(lambda: {"supported": 0, "refuted": 0, "inconclusive": 0,
                                  "weighted_positive": 0., "weighted_negative": 0.})
    for result in evaluations:
        author, opened = authors.get((result["session_id"], result["hypothesis"]), (None, None))
        category = {"respaldada provisionalmente": "supported", "refutada": "refuted",
                    "inconclusa": "inconclusive"}.get(result["state"])
        if author is None or category is None or result["checkpoint"] is None:
            continue
        values = counts[author]
        values[category] += 1
        age = max(0, (cutoff - opened).total_seconds() / 86_400)
        weight = 2 ** (-age / 180) * min(1., result["matches"] / 100)
        if category != "inconclusive":
            values["weighted_positive" if category == "supported" else "weighted_negative"] += weight
    return [{"bot_id": bot_id, **values,
             "score": (values["weighted_positive"] - values["weighted_negative"]) /
                      (4 + values["weighted_positive"] + values["weighted_negative"])}
            for bot_id, values in sorted(counts.items())]


def follow_controls(db, cutoff, prior):
    controls = []
    seen = set()
    for session in prior:
        for nomination in session["payload"].get("nominations", []):
            key = (nomination["strategy"], nomination["category"], nomination["universe"])
            if key not in seen:
                seen.add(key)
                controls.append((session["id"], session["cutoff"], nomination))
    grouped = defaultdict(list)
    for session_id, opened, nomination in controls:
        grouped[session_id, opened].append(nomination)
    evaluations = []
    for (session_id, opened), nominations in grouped.items():
        ids = {identifier for nomination in nominations for identifier in nomination["controls"].values()
               if identifier is not None}
        results = score_controls(db.execute(select(D.bot_id, D.match_id, S.profit_cents)
            .join(S, S.decision_id == D.id).where(
                D.bot_id.in_(ids), D.decision_at > opened, D.decision_at < D.kickoff_utc,
                D.kickoff_utc <= S.settled_at, S.settled_at <= cutoff, S.status.in_(("won", "lost")),
            )))
        for nomination in nominations:
            evaluations.append(dict(session_id=session_id, bot_id=nomination["bot_id"], strategy=nomination["strategy"],
                controls={arm: {"bot_id": bot_id, "result": results.get(bot_id)} if bot_id is not None else None
                          for arm, bot_id in nomination["controls"].items()}))
    return evaluations


def list_sessions(db, *, page, size):
    total = db.scalar(select(func.count()).select_from(SESSIONS))
    rows = db.execute(select(SESSIONS.c.id, SESSIONS.c.cutoff, SESSIONS.c.created_at)
                      .order_by(SESSIONS.c.cutoff.desc(), SESSIONS.c.id.desc())
                      .offset((page-1)*size).limit(size)).mappings()
    return {"total": total, "page": page, "size": size, "sessions": [dict(row) for row in rows]}


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description="Ejecutar una sesión de investigación del Senado")
    parser.add_argument("--weekly", action="store_true", help="Esperar siete días desde la última sesión registrada")
    with session_scope() as database:
        print(f"Sesión del Senado: {run(database, weekly=parser.parse_args().weekly)}")
