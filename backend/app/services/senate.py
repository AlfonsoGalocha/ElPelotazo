"""Read-only evidence collection and append-only Senate research sessions."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from json import dumps
from statistics import mean

from sqlalchemy import JSON, Column, DateTime, Integer, String, Table, func, select, text

from backend.app.db.database import Base, session_scope
from backend.app.db.models.bot_center import BotCenterDecision as D, BotSettlement as S
from backend.app.db.models.publication import StrategyCapture
from backend.app.services.strategy_consensus import MADRID
from backend.app.services.strategy_shadow import WEIGHTS

VERSION = "senate-evidence-v1"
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
               D.probability, D.odds_price, S.status)
        .join(S, S.decision_id == D.id)
        .join(StrategyCapture, StrategyCapture.match_id == D.strategy_capture_match_id)
        .where(
            D.strategy.in_(WEIGHTS), D.decision == "selected", D.market.is_not(None),
            D.probability.between(0, 1), D.odds_price > 1, S.status.in_(("won", "lost")),
            StrategyCapture.match_id == D.match_id, StrategyCapture.captured_at <= D.decision_at,
            D.decision_at < D.kickoff_utc,
            D.kickoff_utc <= S.settled_at, S.settled_at <= cutoff,
        ).order_by(D.id).execution_options(yield_per=1000)
    )


def deliberate(rows):
    # A decision row is evidence of execution. Identical event forecasts replicated
    # by bots provide one predictive observation within their strategy and segment.
    groups = defaultdict(dict)
    observations = set()
    for row in rows:
        day = row.kickoff_utc.replace(tzinfo=timezone.utc).astimezone(MADRID).date().isoformat()
        event = (row.match_id, row.market)
        segment = groups[row.strategy, row.band, row.market_scope]
        observation = (row.id, row.probability, row.odds_price, row.status == "won", day)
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
        for _, _, price, won, day in valid.values():
            by_day[day] += 10 * (Decimal(str(price)) - 1) if won else -10
        total = sum(by_day.values())
        best_day = max(by_day, key=by_day.get)
        identifier = f"{strategy}:{band}:{market_scope}"
        evidence = {
            "id": identifier, "band": band, "market_scope": market_scope,
            "sample": len(valid), "matches": len({match for match, _ in valid}),
            "days": len(by_day), "wins": sum(won for _, _, _, won, _ in valid.values()),
            "average_probability": mean(p for _, p, _, _, _ in valid.values()),
            "average_odds": mean(price for _, _, price, _, _ in valid.values()),
            "brier": mean((p - won) ** 2 for _, p, _, won, _ in valid.values()),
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
    return {
        "version": VERSION, "effective_events": len(observations),
        "effective_matches": len({match_id for match_id, _ in observations}),
        "delegations": list(delegations.values()),
        "limitations": [
            "Muestra de selecciones ejecutadas y liquidadas. Puede estar condicionada por elegibilidad y abstenciones.",
            "Importe fijo de 10 € por evento como control descriptivo. Resultado virtual y sin gestión de liquidez.",
            "Comparaciones inferenciales, nominaciones, veredictos independientes y reputación pendientes de implementación.",
        ],
    }


def run(db, cutoff=None):
    if db.get_bind().dialect.name == "postgresql":
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(391780419)")):
            return None
    now = utcnow()
    cutoff = cutoff or now
    if cutoff > now:
        raise ValueError("El corte no puede estar en el futuro")
    payload = deliberate(evidence_rows(db, cutoff))
    revision = sha256(dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    existing = db.scalar(select(SESSIONS.c.id).where(SESSIONS.c.revision == revision))
    if existing is not None:
        return existing
    return db.scalar(SESSIONS.insert().values(revision=revision, cutoff=cutoff, created_at=now,
                                              payload=payload).returning(SESSIONS.c.id))


def list_sessions(db, *, page, size):
    total = db.scalar(select(func.count()).select_from(SESSIONS))
    rows = db.execute(select(SESSIONS.c.id, SESSIONS.c.cutoff, SESSIONS.c.created_at)
                      .order_by(SESSIONS.c.cutoff.desc(), SESSIONS.c.id.desc())
                      .offset((page-1)*size).limit(size)).mappings()
    return {"total": total, "page": page, "size": size, "sessions": [dict(row) for row in rows]}


if __name__ == "__main__":
    with session_scope() as database:
        print(f"Sesión del Senado: {run(database)}")
