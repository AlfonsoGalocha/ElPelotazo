"""Laboratorio de Capital: replay historico, captura/liquidacion prospectiva
y analisis de riesgo sobre las selecciones ya congeladas por
`strategy_shadow.capture_strategy_due` (`StrategyCapture`).

Principio rector (pedido explicito del usuario): este modulo NUNCA genera
selecciones nuevas ni reinterpreta las 8 estrategias/6 bandas existentes --
solo decide cuanto capital virtual arriesgar sobre una decision ya tomada, y
liquida con la MISMA funcion de verdad que usa el resto del sistema
(`publication_service.selection_outcome`). El filtro `market_scope` (todos /
sin corners / solo corners) es una lectura sobre el mercado YA elegido por la
estrategia, igual que `includes_market` en `strategy_shadow.strategy_report` --
nunca una eleccion de mercado alternativa.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from decimal import Decimal
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import joinedload

from backend.app.db.models.capital_lab import (
    BANKROLL_MODES, MARKET_SCOPES, CapitalLabLedger, CapitalLabSettlement, CapitalLabTicket, CapitalMethodConfig,
)
from backend.app.db.models.matches import Match
from backend.app.db.models.modeling import Prediction
from backend.app.db.models.publication import StrategyCapture
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.services import adaptive_capital as cai, capital_math, lab_settlement, six_percent, strategy_shadow
from backend.app.services.capital_cache import CapitalCache
from backend.app.services.capital_allocation import Request, resolve_batch
from backend.app.services.capital_methods import LedgerState, REFERENCE_METHOD_SEEDS, StakeDecision, build_stake_decision, request_stake
from backend.app.services.publication_service import selection_outcome

DEFAULT_INITIAL_CAPITAL_CENTS = 30_000
CAPITAL_LAB_ADVISORY_LOCK_ID = 391780241

# Capitalizacion Matematica Optimizada: identificador reservado para "calcula
# la fraccion optima ahora mismo, sobre los filtros activos" -- nunca una
# fila real de `CapitalMethodConfig` (esas se generan solo al congelar, ver
# `freeze_optimal_capitalization`, con nombres propios que SI resuelven por
# el camino normal de `resolve_method_config`).
OPTIMAL_RETROSPECTIVE_METHOD_NAME = "optima_retrospectiva"
SENSITIVITY_HYPOTHETICAL_RATES = (0.60, 0.65, 0.70, 0.72, 0.73, 0.735, 0.74, 0.75, 0.77, 0.80)


def _market_scope_matches(market, scope):
    """`scope` es uno de los 3 ambitos nombrados (`MARKET_SCOPES`) o, para el
    filtro "mercado especifico" (spec 2), el codigo exacto de un mercado --
    mismo patron que `includes_market` en `strategy_shadow.strategy_report`
    (`market="no_corners"` es especial, cualquier otro valor es coincidencia
    exacta), nunca una reinterpretacion nueva del mercado ya elegido."""
    if market is None:
        return False
    if scope in (None, "all"):
        return True
    if scope == "no_corners":
        return not market.startswith("corners_")
    if scope == "corners_only":
        return market.startswith("corners_")
    return market == scope


def _insert(db):
    return pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert


def _observed_corners(db, match):
    """Mismo criterio que `strategy_shadow.strategy_report`: prefiere la
    reconciliacion de `CornerObservation` (`observed_corner_total`) y, si no
    hay, cae a `MatchStatistics` -- nunca inventa un numero."""
    from sqlalchemy import select

    corners = db.execute(select(observed_corner_total()).select_from(Match).where(Match.id == match.id)).scalar()
    if corners is None and match.statistics and match.statistics.home_corners is not None \
            and match.statistics.away_corners is not None:
        corners = match.statistics.home_corners + match.statistics.away_corners
    return corners


# ---------------------------------------------------------------------------
# Escenarios de referencia (spec 12): 8 estrategias x 8 configuraciones x 6
# bandas x 3 market_scope = 1.152 ledgers acumulados fijos, sembrados una
# sola vez (idempotente via on_conflict_do_nothing -- una llamada repetida en
# cada tick del scheduler nunca duplica nada).
# ---------------------------------------------------------------------------

def _ensure_reference_configs(db, now=None):
    """Solo las 8 configuraciones de metodo (barato, apto para un camino de
    lectura) -- los 1.152 ledgers los siembra `ensure_reference_scenarios`,
    mas pesado, solo necesario para el seguimiento prospectivo."""
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    insert = _insert(db)
    for seed in REFERENCE_METHOD_SEEDS:
        db.execute(insert(CapitalMethodConfig).values(
            method=seed["method"], name=seed["name"], version=1, is_reference=True,
            is_stress_test=seed.get("is_stress_test", False), params=seed["params"], created_at=now,
        ).on_conflict_do_nothing(index_elements=["method", "name", "version"]))
    db.flush()
    return db.query(CapitalMethodConfig).filter(
        CapitalMethodConfig.is_reference.is_(True), CapitalMethodConfig.method.notin_(["cai", "six_percent"]),
    ).all()


def ensure_reference_scenarios(db, now=None):
    configs = _ensure_reference_configs(db, now)
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    insert = _insert(db)
    for strategy in strategy_shadow.WEIGHTS:
        for band in strategy_shadow.BANDS:
            for scope in MARKET_SCOPES:
                for config in configs:
                    reserve = int(config.params["reserve_fraction"] * DEFAULT_INITIAL_CAPITAL_CENTS) \
                        if config.method == "reserve" else 0
                    available = DEFAULT_INITIAL_CAPITAL_CENTS - reserve
                    db.execute(insert(CapitalLabLedger).values(
                        mode="prospective", bankroll_mode="cumulative", strategy=strategy, band=band,
                        market_scope=scope, method_config_id=config.id, scope_key="",
                        initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, protected_reserve_cents=reserve,
                        available_cents=available, committed_cents=0, realized_profit_cents=0, realized_loss_cents=0,
                        peak_equity_cents=DEFAULT_INITIAL_CAPITAL_CENTS, created_at=now, updated_at=now,
                    ).on_conflict_do_nothing(index_elements=[
                        "mode", "bankroll_mode", "strategy", "band", "market_scope", "method_config_id", "scope_key",
                    ]))
    db.flush()
    return len(configs)


def _ledger_state(ledger, settled_count=0):
    return LedgerState(
        available_cents=ledger.available_cents, committed_cents=ledger.committed_cents,
        protected_reserve_cents=ledger.protected_reserve_cents, realized_profit_cents=ledger.realized_profit_cents,
        realized_loss_cents=ledger.realized_loss_cents, peak_equity_cents=ledger.peak_equity_cents,
        settled_count=settled_count, initial_capital_cents=ledger.initial_capital_cents,
    )


def _kelly_inputs(db, decision, competition_code, decision_at, reliability_cache):
    """Adaptadores de solo lectura para `capital_methods.size_kelly` -- ver
    docstring de esa funcion. `None` cuando el dato ya no existe o nunca
    existio (nunca se inventa)."""
    prediction = None
    prediction_id = decision.get("prediction_id")
    if prediction_id:
        prediction = db.get(Prediction, prediction_id)
        if prediction is not None and decision_at is not None and prediction.created_at > decision_at:
            prediction = None
    key = competition_code, decision_at
    if key not in reliability_cache:
        from backend.app.services.evaluation_service import market_track_records_with_provenance

        reliability_cache[key] = market_track_records_with_provenance(
            db, competition_code, as_of=decision_at,
        )
    reliability = reliability_cache[key].get((competition_code, decision["market"]))
    return prediction, reliability


def _size(method, params, ledger_state, decision, *, db=None, competition_code=None, decision_at=None,
          reliability_cache=None, intent=False):
    """Adaptador de resolucion (lee `Prediction`/fiabilidad cuando hace
    falta) sobre el punto unico de dimensionamiento compartido con el Centro
    de Bots -- `capital_methods.build_stake_decision` (nunca reimplementa el
    despacho por metodo ni el adaptador de candidato)."""
    prediction, reliability = (None, None)
    if method == "kelly" and db is not None:
        prediction, reliability = _kelly_inputs(db, decision, competition_code, decision_at, reliability_cache if reliability_cache is not None else {})

    size = request_stake if intent else build_stake_decision
    return size(method, params, ledger_state, decision, prediction=prediction,
                reliability=reliability, decision_at=decision_at)


# ---------------------------------------------------------------------------
# Replay historico (modo "simulacion secuencial hipotetica"/"real_time" segun
# spec 5): lee EXCLUSIVAMENTE via `strategy_shadow.strategy_report`, nunca
# reimplementa su consulta/filtros -- garantiza paridad exacta con lo que el
# Laboratorio de Estrategias ya reporta (ver verificacion del caso de
# referencia).
# ---------------------------------------------------------------------------

@dataclass
class ReplayResult:
    tickets: list = field(default_factory=list)
    equity_curve: list = field(default_factory=list)
    accounting_curve: list = field(default_factory=list)
    capital_timeline: list = field(default_factory=list)
    initial_capital_cents: int = 0
    available_cents: int = 0
    committed_cents: int = 0
    protected_reserve_cents: int = 0
    realized_profit_cents: int = 0
    realized_loss_cents: int = 0
    peak_equity_cents: int = 0
    fixtures_considered: int = 0

    @property
    def equity_cents(self):
        return self.available_cents + self.committed_cents + self.protected_reserve_cents

    def summary(self):
        return summarize(self.tickets, self.equity_curve, self.initial_capital_cents, self.available_cents,
                         self.committed_cents, self.protected_reserve_cents)


def summarize(tickets, equity_curve, initial_capital_cents, available_cents, committed_cents, protected_reserve_cents):
    """Metricas de la pestaña Simulador (spec 8), a partir de una lista de
    tickets con la forma que produce `replay_historical` (o su equivalente
    leido de `CapitalLabTicket`/`CapitalLabSettlement` en modo prospectivo)."""
    settled = [t for t in tickets if t["decision"] == "selected" and t["status"] in ("won", "lost", "void")]
    wins = sum(t["status"] == "won" for t in settled)
    losses = sum(t["status"] == "lost" for t in settled)
    pending = sum(t["decision"] == "selected" and t["status"] == "pending" for t in tickets)
    abstained = sum(t["decision"] == "abstained" for t in tickets)
    volume = sum(t["stake_cents"] for t in settled)
    equity_cents = available_cents + committed_cents + protected_reserve_cents
    profit = equity_cents - initial_capital_cents
    peak = initial_capital_cents
    max_dd_cents = max_dd_pct = 0.0
    for point in equity_curve:
        peak = max(peak, point["equity_cents"])
        max_dd_cents = max(max_dd_cents, peak - point["equity_cents"])
        max_dd_pct = max(max_dd_pct, (peak - point["equity_cents"]) / peak if peak else 0.0)
    return {
        "initial_capital_cents": initial_capital_cents, "final_capital_cents": equity_cents,
        "available_cents": available_cents, "committed_cents": committed_cents,
        "protected_reserve_cents": protected_reserve_cents,
        "net_profit_cents": profit, "growth_pct": profit / initial_capital_cents if initial_capital_cents else None,
        "roi": profit / volume if volume else None, "volume_cents": volume,
        "operations": len(settled) + pending, "wins": wins, "losses": losses, "pending": pending,
        "abstained": abstained, "max_drawdown_cents": max_dd_cents, "max_drawdown_pct": max_dd_pct,
        "sample_size": len(settled),
    }


# Keys contain the actual frozen inputs, so edits, new matches and settlements
# select a fresh entry even when they originate outside the Capital Lab.
MATH_VERSION = 7
REPLAYS = CapitalCache(24, max_weight=24_000)
OPTIMAL_ANALYSES = CapitalCache(64)
RISK_RESULTS = CapitalCache(64)


def _data_revision(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).digest()


class HistoricalInputs:
    def __init__(self, db):
        self.db = db
        self.goal_evidence = {}
        self.promotion_evidence = {}
        self.loaded_promotion_captures = set()
        self.rows = {}
        self.capture_rows = {}
        self.reliability = {}
        self.predictions = {}
        self.settlements = {}

    def history(self, *, band, competition, scope, market=None, date_from, date_to, cohort, period, round_number,
                kickoff_before=None):
        key = (band, competition, scope, market, date_from, date_to, cohort, period, round_number, kickoff_before)
        if key not in self.rows:
            self.rows[key] = strategy_shadow.strategy_report(
                self.db, band=band, competition=competition, scope=scope, market=market,
                date_from=date_from, date_to=date_to, cohort=cohort, period=period,
                round_number=round_number, capital_history=True, kickoff_before=kickoff_before,
                goal_evidence=self.load_goal_evidence, promotion_evidence=self.load_promotion_evidence,
                capture_rows_cache=self.capture_rows,
            )["history"]
        return self.rows[key]

    def load_goal_evidence(self, matches):
        missing = [match for match in matches if match.id not in self.goal_evidence]
        self.goal_evidence.update((match.id, None) for match in missing)
        self.goal_evidence.update(lab_settlement.archived_goal_leads(self.db, missing))
        return self.goal_evidence

    def load_promotion_evidence(self, captures):
        missing = [(capture, match) for capture, match in captures
                   if capture.match_id not in self.loaded_promotion_captures]
        self.promotion_evidence.update(lab_settlement.archived_promotions(self.db, missing))
        self.loaded_promotion_captures.update(capture.match_id for capture, _ in missing)
        return self.promotion_evidence

    def load_reliability(self, selected):
        from backend.app.services.evaluation_service import historical_market_estimates

        keys = {(row["league"], decision["market"], dt.datetime.fromisoformat(row["capture"].rstrip("Z")))
                for row, decision in selected}
        self.reliability.update(historical_market_estimates(self.db, keys - self.reliability.keys()))

    def load_predictions(self, ids):
        missing = ids - self.predictions.keys()
        if missing:
            found = {row.id: row for row in self.db.query(Prediction).filter(Prediction.id.in_(missing))}
            self.predictions.update({key: found.get(key) for key in missing})

    def settlement_evidence(self, ids):
        missing = ids - self.settlements.keys()
        if missing:
            for identifier in missing:
                self.settlements[identifier] = {}
            for (identifier, market, won), observed in _settlement_evidence(self.db, missing).items():
                self.settlements[identifier][identifier, market, won] = observed
        return {key: value for identifier in ids for key, value in self.settlements[identifier].items()}



def _historical_pick(row, strategy, market_scope):
    cohorts = row.get("cohort_decisions")
    if cohorts:
        cohort = {"no_corners": "no_corners", "corners_only": "only_corners"}.get(market_scope, "all")
        return cohorts[cohort].get(strategy)
    return row["decisions"].get(strategy)


def first_capture_at(db):
    """Fecha de la primera captura histórica válida (cualquier estrategia) --
    solo para ETIQUETAR el inicio del periodo "histórico" en los rankings;
    el propio cálculo ya empieza "desde el principio" por defecto
    (`capital_ranking._window` sin tope inferior), esto no cambia eso."""
    return db.query(func.min(StrategyCapture.captured_at)).scalar()


def pending_settlements(db, *, scope="primary", competition=None, market_scope="all", band="principal",
                        period=None, round_number=None, date_from=None, date_to=None, cohort="all", inputs=None):
    """Selecciones cuyo partido ya ha finalizado pero cuyo resultado deportivo
    sigue sin asentarse (ninguna de las 8 estrategias resuelve a ganada/
    perdida/anulada todavía) -- solo visibilidad para un aviso en la UI.
    `strategy_shadow`/`capital_ranking` ya excluyen correctamente estas
    selecciones de aciertos y de fallos; esta función no cambia ese
    comportamiento, solo lo hace visible."""
    inputs = inputs or HistoricalInputs(db)
    rows = inputs.history(band=band, competition=competition, scope=scope, market=None,
                          date_from=date_from, date_to=date_to, cohort=cohort, period=period,
                          round_number=round_number)
    ids = {row["match_id"] for row in rows}
    if not ids:
        return []
    finished = {match_id for (match_id,) in db.query(Match.id).filter(Match.id.in_(ids), Match.status == "finished")}
    variant = {"no_corners": "no_corners", "corners_only": "only_corners"}.get(market_scope, "all")
    pending = []
    for row in rows:
        if row["match_id"] not in finished:
            continue
        pool = (row.get("cohort_decisions") or {}).get(variant) or row["decisions"]
        if any(decision and decision["outcome"] in ("pending", "unverified") for decision in pool.values()):
            pending.append({"match_id": row["match_id"], "match": row["match"], "kickoff": row["kickoff"],
                            "league": row["league"]})
    return pending


def replay_historical(db, *, strategy, method, params, band="principal", market_scope="all",
                       initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, scope="primary", market=None,
                       competition=None, period=None, round_number=None, cohort="all", date_from=None, date_to=None,
                       bankroll_mode="cumulative", inputs=None, matched_timing=False, fallback_hours=2):
    inputs = inputs or HistoricalInputs(db)
    rows = list(reversed(inputs.history(
        band=band, competition=competition, scope=scope, market=market, date_from=date_from,
        date_to=date_to, cohort=cohort, period=period, round_number=round_number,
    )))
    selected = [(row, decision) for row in rows
                if (decision := _historical_pick(row, strategy, market_scope))
                and _market_scope_matches(decision["market"], market_scope)]

    if method == "cai":
        missing = {decision["prediction_id"] for _, decision in selected
                   if decision.get("prediction_id") and not decision.get("research_quality")}
        inputs.load_predictions(missing)
        selected = [(row, _adaptive_prediction(row, decision, inputs.predictions)) for row, decision in selected]
    if method == "optimal_fraction" and params.get("computed_at"):
        frozen_at = dt.datetime.fromisoformat(params["computed_at"].rstrip("Z"))
        if frozen_at.tzinfo is not None:
            frozen_at = frozen_at.astimezone(dt.timezone.utc).replace(tzinfo=None)
        selected = [(row, pick) for row, pick in selected
                    if dt.datetime.fromisoformat(row["capture"].rstrip("Z")) >= frozen_at]
    timing = _observed_history_times(db, selected,
        evidence=inputs.settlement_evidence({row["match_id"] for row, _ in selected}), fallback_hours=fallback_hours)

    def calculate():
        return _replay(inputs, selected, len(rows), method, params, initial_capital_cents, bankroll_mode, timing)

    # Kelly also depends on historical model reliability and prediction provenance.
    if method == "kelly":
        return calculate()
    revision = _data_revision((len(rows), [
        (row["match_id"], row["match"], row["league"], row["capture"], row["kickoff"],
         row["capital_round_key"], decision,
         timing[row["match_id"]].isoformat(), row["match_id"] in timing.observed,
         timing.sports_at[row["match_id"]].isoformat()) for row, decision in selected
    ]))
    key = (MATH_VERSION, strategy, method, json.dumps(params, sort_keys=True), band, market_scope,
           initial_capital_cents, scope, market, competition, period, round_number, cohort, date_from,
           date_to, bankroll_mode, revision)
    return REPLAYS.get(key, calculate, weight=len(selected))


def _adaptive_prediction(row, decision, predictions):
    prediction = predictions.get(decision.get("prediction_id"))
    if (decision.get("research_quality") or prediction is None or prediction.match_id != row["match_id"]
            or prediction.market != decision["market"] or prediction.model_version_id != decision.get("model_version_id")
            or prediction.model_probability != decision.get("probabilities", {}).get("original")
            or prediction.created_at.isoformat() != decision.get("prediction_at")
            or prediction.created_at > dt.datetime.fromisoformat(row["capture"].rstrip("Z"))):
        return decision
    return {**decision, "research_quality": {"uncertainty_low": prediction.uncertainty_low,
                                           "uncertainty_high": prediction.uncertainty_high}}


class SettlementTimes(dict):
    def __init__(self):
        super().__init__()
        self.observed = set()
        self.sports_at = {}


def _observed_history_times(db, selected, *, evidence=None, fallback_hours=2):
    if evidence is None:
        evidence = _settlement_evidence(db, {row["match_id"] for row, _ in selected})
    timing = SettlementTimes()
    for row, decision in selected:
        identifier = row["match_id"]
        kickoff = dt.datetime.fromisoformat(row["kickoff"].rstrip("Z"))
        observed = evidence.get((identifier, decision["market"], decision["outcome"] == "won"))             if decision["outcome"] in ("won", "lost") else None
        timing.sports_at[identifier] = observed if observed and observed > kickoff else kickoff + dt.timedelta(hours=fallback_hours)
        if decision.get("verified_credit_at"):
            observed = dt.datetime.fromisoformat(decision["verified_credit_at"].rstrip("Z"))
        if observed is not None and observed > kickoff:
            timing.observed.add(identifier)
            timing[identifier] = observed
        else:
            timing[identifier] = kickoff + dt.timedelta(hours=fallback_hours)
    return timing


def _settlement_evidence(db, ids):
    from backend.app.db.models.modeling import PredictionResult

    evidence = {}
    if ids:
        from sqlalchemy import func

        for match_id, market, won, recorded in db.query(
            Prediction.match_id, Prediction.market, PredictionResult.outcome, func.min(PredictionResult.settled_at),
        ).join(PredictionResult, PredictionResult.prediction_id == Prediction.id).join(
            Match, Match.id == Prediction.match_id,
        ).filter(
            Match.id.in_(ids), Prediction.created_at < Match.kickoff_utc,
            PredictionResult.settled_at > Match.kickoff_utc, PredictionResult.settlement_status.is_distinct_from("void"),
        ).group_by(Prediction.match_id, Prediction.market, PredictionResult.outcome):
            evidence[match_id, market, won] = recorded
    return evidence


def _timeline_point(timeline, result, at, kind, round_key, before):
    point = dict(at=at.isoformat() + "Z", kind=kind, round=str(round_key) if round_key is not None else None,
                 before_cents=before, equity_cents=result.equity_cents,
                 available_cents=result.available_cents, committed_cents=result.committed_cents,
                 reserve_cents=result.protected_reserve_cents,
                 drawdown_cents=max(0, result.peak_equity_cents-result.equity_cents), count=1)
    if timeline and all(timeline[-1][field] == point[field] for field in ("at", "kind", "round")):
        point["count"] += timeline[-1]["count"]
        point["before_cents"] = timeline[-1]["before_cents"]
        timeline[-1] = point
    else:
        timeline.append(point)


def _replay(inputs, selected, fixture_count, method, params, initial_capital_cents, bankroll_mode, timing=None, *, cutoff=None):
    if method == "cai" and bankroll_mode != "cumulative":
        bankroll_mode = "cumulative"
    round_keys = {row["match_id"]: row["capital_round_key"] for row, _ in selected} if bankroll_mode == "per_round" else {}
    if method == "kelly":
        inputs.load_reliability(selected)
        inputs.load_predictions({decision["prediction_id"] for _, decision in selected if decision.get("prediction_id")})
    reserve = int(Decimal(str(params["reserve_fraction"])) * initial_capital_cents) if method == "reserve" else 0
    available = initial_capital_cents - reserve
    result = ReplayResult(
        initial_capital_cents=initial_capital_cents, available_cents=available, protected_reserve_cents=reserve,
        peak_equity_cents=initial_capital_cents,
    )

    events = []
    for row, decision in selected:
        decision_at = dt.datetime.fromisoformat(row["capture"].rstrip("Z"))
        kickoff = dt.datetime.fromisoformat(row["kickoff"].rstrip("Z"))
        events.append(dict(at=decision_at, kind="commit", match_id=row["match_id"], row=row, decision=decision))
        events.append(dict(at=timing[row["match_id"]] if timing is not None else kickoff + dt.timedelta(hours=2),
                           kind="settle", match_id=row["match_id"], row=row, decision=decision))
    # Orden determinista (spec 6): decisiones y liquidaciones intercaladas por
    # tiempo real; dentro del mismo instante, "commit" antes que "settle", y
    # despues por match_id -- nunca por el orden de iteracion incidental.
    events.sort(key=lambda e: (e["at"], 0 if e["kind"] == "commit" else 1, e["match_id"]))

    batches = defaultdict(list)
    opportunities = {}
    if method == "cai":
        for row, decision in selected:
            candidate = cai.opportunity(row["match_id"], row["league"],
                                        dt.datetime.fromisoformat(row["kickoff"].rstrip("Z")), decision)
            opportunities[row["match_id"]] = candidate
            batches[dt.datetime.fromisoformat(row["capture"].rstrip("Z"))].append(candidate)
    observations = []
    active = {}
    batch_at = None
    day_state = {}
    commit_groups = defaultdict(list)
    for e in events:
        if e["kind"] == "commit":
            commit_groups[e["at"], round_keys.get(e["match_id"])].append(e)
    sized = {}
    sizing_traces = {}

    pending = {}
    round_results = {}
    counts = defaultdict(int)
    last_round_key = None
    accounting_curve = result.accounting_curve
    equity_curve = result.equity_curve
    timeline = result.capital_timeline
    for event in events:
        if cutoff is not None and event["at"] >= cutoff:
            break
        key = round_keys.get(event["match_id"])
        if bankroll_mode == "per_round":
            if key not in round_results:
                round_results[key] = ReplayResult(
                    initial_capital_cents=initial_capital_cents, available_cents=available,
                    protected_reserve_cents=reserve, peak_equity_cents=initial_capital_cents,
                    accounting_curve=accounting_curve, equity_curve=equity_curve, capital_timeline=timeline,
                )
                if round_results and len(round_results) > 1:
                    accounting_curve.append({"at": event["at"].isoformat() + "Z", "kind": "reset",
                        "before_cents": initial_capital_cents, "equity_cents": initial_capital_cents,
                        "match": event["row"]["match"], "round": str(key) if key else None})
            result = round_results[key]
        if event["kind"] == "commit":
            last_round_key = key
            decision = event["decision"]
            ledger_state = LedgerState(
                available_cents=result.available_cents, committed_cents=result.committed_cents,
                protected_reserve_cents=result.protected_reserve_cents,
                realized_profit_cents=result.realized_profit_cents, realized_loss_cents=result.realized_loss_cents,
                peak_equity_cents=result.peak_equity_cents, settled_count=counts[key], initial_capital_cents=initial_capital_cents,
            )
            if method == "cai":
                if batch_at != event["at"]:
                    batch_at = event["at"]
                    allocations, audit = cai.allocate(params, ledger_state, batches[batch_at], observations,
                        [(opportunities[key], stake) for key, stake in active.items()], batch_at, historical_revision=True)
                stake = allocations[event["match_id"]]
                outcome = StakeDecision("selected" if stake else "abstained", stake,
                                        "cai_asignacion" if stake else "cai_sin_ventaja_o_presupuesto")
            elif method == "six_percent":
                if event["match_id"] not in sized:
                    batch = commit_groups[event["at"], round_keys.get(event["match_id"])]
                    jornada = six_percent.jornada_date(event["at"])
                    if day_state.get("jornada") != jornada:
                        day_state.clear()
                        day_state.update(jornada=jornada, known=0,
                                         bankroll_cents=six_percent.bankroll_reference_cents(ledger_state))
                    sizing = six_percent.size_batch(
                        params, ledger_state, bankroll_reference_cents=day_state["bankroll_cents"],
                        known_before=day_state["known"], batch_size=len(batch))
                    day_state["known"] += len(batch)
                    batch_outcome = StakeDecision(sizing.decision, sizing.stake_cents, sizing.reason)
                    batch_allocation = {**sizing.audit(), "available_cents": ledger_state.available_cents,
                                        "committed_cents": ledger_state.committed_cents}
                    for entry in batch:
                        sized[entry["match_id"]] = (batch_outcome, batch_allocation)
                outcome, allocation = sized.pop(event["match_id"])
            else:
                if event["match_id"] not in sized:
                    batch = commit_groups[event["at"], round_keys.get(event["match_id"])]
                    requests = []
                    for entry in batch:
                        pick = entry["decision"]
                        # Variable propia (nunca "key"): ese nombre ya designa la
                        # ronda/jornada del evento y se reutiliza mas abajo para
                        # `batch_id`/`batch_size` (linea ~522) -- reescribirlo aqui
                        # dejaba el ultimo valor de este bucle filtrado hacia esas
                        # lineas, dando `batch_size=0` a la primera operacion de
                        # cada lote (bug encontrado en la auditoria de 2026-12-06).
                        reliability_key = (entry["row"]["league"], pick["market"], event["at"])
                        sizing_traces[entry["match_id"]] = trace = {}
                        intention = request_stake(method, params, ledger_state, pick,
                            prediction=inputs.predictions.get(pick.get("prediction_id")) if method == "kelly" else None,
                            reliability=inputs.reliability[reliability_key] if method == "kelly" else None,
                            decision_at=event["at"], exact_decimal=True, trace=trace)
                        requests.append(Request(entry["match_id"], intention, max(1, params.get("min_stake_cents", 0))))
                    sized.update(resolve_batch(ledger_state, requests, include_sizing=True))
                outcome, allocation = sized.pop(event["match_id"])
            equity_before = result.available_cents + result.committed_cents + result.protected_reserve_cents
            ticket = {
                "match_id": event["match_id"], "match": event["row"]["match"], "league": event["row"]["league"],
                "competition": event["row"]["league"], "teams": [],
                "kickoff": event["row"]["kickoff"], "decision_at": event["at"].isoformat() + "Z",
                "market": decision["market"], "probability": decision["probability"], "price": decision["price"],
                "bookmaker": decision.get("bookmaker"), "stake_cents": outcome.stake_cents,
                "decision": outcome.decision, "reason": outcome.reason,
                "sequence_label": "historical_batch",
                "batch_id": f"{event['at'].isoformat()}Z" + (f" · {key}" if key is not None else ""),
                "batch_size": len(commit_groups[event["at"], key]),
                "capital_available_before_cents": result.available_cents,
                "capital_committed_before_cents": result.committed_cents,
                "capital_before_cents": equity_before, "capital_after_cents": equity_before,
                "status": "pending", "profit_cents": None,
            }
            for field in lab_settlement.DETAIL_FIELDS:
                if field in decision:
                    ticket[field] = decision[field]
            if method == "cai":
                ticket["adaptive"] = audit[event["match_id"]]
            else:
                ticket["allocation"] = {**allocation, "method": method, "sizing_revision": f"replay-{MATH_VERSION}",
                                        "reference_cents": {
                                            "percent": ledger_state.available_cents,
                                            "optimal_fraction": ledger_state.available_cents,
                                            "kelly": ledger_state.equity_cents,
                                            "six_percent": ledger_state.equity_cents,
                                            "reinvestment": ledger_state.realized_profit_cents - ledger_state.realized_loss_cents,
                                        }.get(method, ledger_state.available_cents), "params": params,
                                        "sizing_trace": sizing_traces.pop(event["match_id"], None)}
                ticket["capital_available_before_cents"] = allocation["available_cents"]
                ticket["capital_committed_before_cents"] = allocation["committed_cents"]
            if outcome.decision == "selected":
                if method == "cai":
                    active[event["match_id"]] = outcome.stake_cents
                result.available_cents -= outcome.stake_cents
                result.committed_cents += outcome.stake_cents
            pending[event["match_id"]] = ticket
            if outcome.stake_cents:
                _timeline_point(timeline, result, event["at"], "commit", key, equity_before)

        else:
            ticket = pending.get(event["match_id"])
            if ticket is None or ticket["decision"] != "selected":
                continue
            raw_outcome = lab_settlement.economic_outcome(event["decision"])
            if raw_outcome == "unverified":
                raw_outcome = "pending"
            if raw_outcome == "pending":
                continue  # sigue comprometido; no se libera ni se inventa un resultado.
            active.pop(event["match_id"], None)
            stake = ticket["stake_cents"]
            ticket["settled_at"] = event["at"].isoformat() + "Z"
            ticket["settlement_clock"] = "observed" if event["match_id"] in getattr(timing, "observed", ()) else "estimated"
            if raw_outcome == "void":
                profit = 0
            elif raw_outcome == "won":
                profit = cai.winning_profit(stake, ticket["price"], ticket.get("adaptive", {}).get("version", 1))
            else:
                profit = -stake
            if method == "cai" and raw_outcome in ("won", "lost"):
                sports_at = getattr(timing, "sports_at", {}).get(event["match_id"], event["at"])
                observations.append(cai.Observation(opportunities[event["match_id"]], max(sports_at, event["at"]),
                                                    event["decision"]["outcome"] == "won", stake, profit))
            equity_before_settlement = result.equity_cents
            result.available_cents += stake + profit
            result.committed_cents -= stake
            if profit >= 0:
                result.realized_profit_cents += profit
            else:
                result.realized_loss_cents += -profit
            if method == "six_percent" and day_state and params.get("refresh_on_settle", True):
                day_state["bankroll_cents"] = six_percent.bankroll_reference_cents(result)
            result.peak_equity_cents = max(
                result.peak_equity_cents,
                result.available_cents + result.committed_cents + result.protected_reserve_cents,
            )
            ticket["status"] = raw_outcome
            ticket["profit_cents"] = profit
            ticket["capital_available_after_cents"] = result.available_cents
            ticket["capital_committed_after_cents"] = result.committed_cents
            ticket["capital_after_cents"] = result.equity_cents
            result.accounting_curve.append({"at": event["at"].isoformat() + "Z", "kind": "settlement",
                "before_cents": equity_before_settlement, "equity_cents": result.equity_cents,
                "match": ticket["match"], "round": str(round_keys.get(event["match_id"])) if event["match_id"] in round_keys else None})
            result.equity_curve.append({"at": event["at"].isoformat() + "Z",
                                        "equity_cents": ticket["capital_after_cents"]})
            _timeline_point(timeline, result, event["at"], "settlement", round_keys.get(event["match_id"]),
                            equity_before_settlement)
            counts[round_keys.get(event["match_id"])] += 1

    if round_results:
        result = round_results[last_round_key]
    result.tickets = list(pending.values())
    result.fixtures_considered = fixture_count
    return result


# ---------------------------------------------------------------------------
# Capitalizacion Matematica Optimizada: calcula, sobre las mismas decisiones
# ya congeladas que usa `replay_historical`, la fraccion constante que habria
# maximizado el crecimiento compuesto -- nunca una fuente de datos nueva.
# ---------------------------------------------------------------------------

def _strategy_price_outcome_pairs(db, *, strategy, band="principal", market_scope="all", scope="primary",
                                  market=None, competition=None, period=None, round_number=None, cohort="all",
                                  date_from=None, date_to=None, as_of=None, inputs=None):
    """Mismos filtros y misma fuente (`strategy_shadow.strategy_report`) que
    `replay_historical` -- garantiza paridad exacta con el Laboratorio de
    Estrategias (spec 6). Solo decisiones YA liquidadas (won/lost/void):
    el calculo retrospectivo nunca usa una operacion pendiente, porque su
    resultado todavia no existe -- no se inventa.

    `as_of`: si se da, excluye decisiones congeladas DESPUES de ese instante
    -- necesario para `freeze_optimal_capitalization` (spec 11.B: "no
    introducir informacion futura en experimentos prospectivos"), donde
    `now` puede ser (en pruebas, o tras un reinicio tardio) anterior a
    capturas que ya existen en la base de datos."""
    inputs = inputs or HistoricalInputs(db)
    rows = inputs.history(
        band=band, competition=competition, scope=scope, market=market, date_from=date_from, date_to=date_to,
        cohort=cohort, period=period, round_number=round_number,
    )
    selected = [(row, pick) for row in rows
                if (pick := _historical_pick(row, strategy, market_scope))
                and _market_scope_matches(pick["market"], market_scope)
                and pick["outcome"] not in ("pending", "unverified")]
    if as_of is not None:
        timing = _observed_history_times(db, selected, evidence=inputs.settlement_evidence(
            {row["match_id"] for row, _ in selected}))
        # A reconstructed result may be used for descriptive history, but a
        # frozen configuration requires a verified result-availability time.
        selected = [(row, pick) for row, pick in selected
                    if row["match_id"] in timing.observed and timing[row["match_id"]] <= as_of]
    return [(pick["price"], lab_settlement.economic_outcome(pick)) for _, pick in selected]



def compute_optimal_capitalization(db, *, strategy, band="principal", market_scope="all", scope="primary",
                                   competition=None, period=None, round_number=None, cohort="all",
                                   date_from=None, date_to=None, initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
                                   bankroll_mode="cumulative", inputs=None, diagnostics=True, matched_timing=False):
    """Devuelve (ReplayResult, analisis) -- el replay usa EXACTAMENTE el
    motor de porcentaje ya existente (`size_percent`, via el alias
    `optimal_fraction` en `METHOD_SIZERS`) con la fraccion recien calculada,
    para que Historial/gráfica de evolucion cronologica sean el mismo camino
    de codigo que cualquier otro metodo -- nunca un motor nuevo."""
    inputs = inputs or HistoricalInputs(db)
    pairs = _strategy_price_outcome_pairs(
        db, strategy=strategy, band=band, market_scope=market_scope, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to, inputs=inputs,
    )
    key = (MATH_VERSION, _data_revision(pairs))
    optimization = OPTIMAL_ANALYSES.get(("fraction", key), lambda: capital_math.optimize_fraction(pairs))
    fraction = optimization.fraction or 0.0
    replay = replay_historical(
        db, strategy=strategy, method="optimal_fraction", params={"fraction": fraction}, band=band,
        market_scope=market_scope, initial_capital_cents=initial_capital_cents, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
        bankroll_mode=bankroll_mode, inputs=inputs, matched_timing=matched_timing,
    )
    if not diagnostics:
        return replay, {"fraction": optimization.fraction}
    analysis = OPTIMAL_ANALYSES.get(
        ("diagnostics", key, initial_capital_cents),
        lambda: _optimal_diagnostics(pairs, optimization, fraction, initial_capital_cents),
    )
    return replay, analysis


def _optimal_diagnostics(pairs, optimization, fraction, initial_capital_cents):
    settled_prices = [price for price, outcome in pairs if outcome in ("won", "lost")]
    mean_price = statistics.mean(settled_prices) if settled_prices else None
    analysis = {
        "fraction": optimization.fraction, "p_hat": optimization.p_hat, "n": optimization.n,
        "wins": optimization.wins, "losses": optimization.losses, "voids": optimization.voids,
        "mean_price": mean_price, "degenerate": optimization.degenerate,
        "breakeven_fixed": capital_math.breakeven_fixed(mean_price) if mean_price else None,
        "breakeven_compound": capital_math.breakeven_compound(fraction, pairs) if optimization.fraction else None,
        "curve": capital_math.capitalization_curve(pairs, initial_capital_cents) if pairs else [],
        "sensitivity": capital_math.sensitivity_scenarios(
            pairs, fraction, initial_capital_cents, list(SENSITIVITY_HYPOTHETICAL_RATES),
        ) if pairs and optimization.fraction else {},
    }
    return analysis


def freeze_optimal_capitalization(db, *, strategy, band="principal", market_scope="all", scope="primary",
                                  competition=None, period=None, round_number=None, cohort="all", date_from=None,
                                  date_to=None, initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
                                  bankroll_mode="cumulative", now=None):
    """Validacion prospectiva virtual (spec 11.B): congela la fraccion optima
    calculada EN ESTE INSTANTE como una `CapitalMethodConfig` normal (nunca
    retroactiva, nunca recalculada despues) y le crea un ledger propio --
    reutiliza integramente `create_custom_config`/`create_custom_ledger`, el
    mismo camino que cualquier configuracion personalizada existente."""
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    pairs = _strategy_price_outcome_pairs(
        db, strategy=strategy, band=band, market_scope=market_scope, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to, as_of=now,
    )
    optimization = capital_math.optimize_fraction(pairs)
    fraction = optimization.fraction or 0.0
    name = f"optima_{strategy}_{band}_{market_scope}_{now:%Y%m%dT%H%M}"
    existing = db.query(CapitalMethodConfig).filter_by(method="optimal_fraction", name=name).one_or_none()
    if existing is not None:
        # Idempotente de verdad (spec 13): pulsar "congelar" dos veces en el
        # mismo minuto nunca lanza un error de restriccion unica al usuario.
        ledger = db.query(CapitalLabLedger).filter_by(
            mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy, band=band, market_scope=market_scope,
            method_config_id=existing.id, scope_key="",
        ).one()
        return existing, ledger
    config = create_custom_config(db, method="optimal_fraction", name=name, params={
        "fraction": fraction, "computed_at": now.isoformat(),
        "universe": {"n": optimization.n, "wins": optimization.wins, "losses": optimization.losses,
                    "p_hat": optimization.p_hat, "degenerate": optimization.degenerate, "scope": scope,
                    "competition": competition, "period": period, "cohort": cohort},
    }, now=now)
    ledger = create_custom_ledger(
        db, config=config, strategy=strategy, band=band, market_scope=market_scope, bankroll_mode=bankroll_mode,
        initial_capital_cents=initial_capital_cents, now=now,
    )
    return config, ledger


# ---------------------------------------------------------------------------
# Backfill de los escenarios de referencia: una sola pasada, persiste
# `CapitalLabTicket`/`CapitalLabSettlement` para que la pestaña Historial
# tenga filas reales -- idempotente (on_conflict_do_nothing).
# ---------------------------------------------------------------------------

def backfill_reference_history(db, *, scope="primary", now=None):
    """Persiste tickets/liquidaciones de los 1.152 escenarios de referencia
    para la pestaña Historial. Usa ledgers propios con `mode="historical"`
    (nunca los ledgers `mode="prospective"` que `capture_capital_lab_due`/
    `settle_capital_lab_due` mutan en vivo) -- mezclar ambos en la misma fila
    corrompería la contabilidad prospectiva con una repeticion del backfill.
    El total "en vivo" que muestran las pestañas Simulador/Comparativa en
    modo historico se recalcula siempre con `replay_historical` (en
    memoria); estas filas de ledger historico solo son el ancla de identidad
    para el ticket, no la fuente de verdad del capital final."""
    ensure_reference_scenarios(db, now)
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    insert = _insert(db)
    configs = {c.id: c for c in db.query(CapitalMethodConfig).filter(
        CapitalMethodConfig.is_reference.is_(True), CapitalMethodConfig.method.notin_(["cai", "six_percent"]))}
    prospective_ledgers = db.query(CapitalLabLedger).filter(
        CapitalLabLedger.mode == "prospective", CapitalLabLedger.bankroll_mode == "cumulative",
        CapitalLabLedger.method_config_id.in_(configs),
    ).all()
    created = 0
    for source_ledger in prospective_ledgers:
        config = configs[source_ledger.method_config_id]
        result = replay_historical(
            db, strategy=source_ledger.strategy, method=config.method, params=config.params, band=source_ledger.band,
            market_scope=source_ledger.market_scope, initial_capital_cents=source_ledger.initial_capital_cents, scope=scope,
        )
        revision = _data_revision(result.tickets).hex()[:24]
        ledger = _get_or_create_ledger(
            db, insert, mode="historical", bankroll_mode="cumulative", strategy=source_ledger.strategy,
            band=source_ledger.band, market_scope=source_ledger.market_scope, config=config,
            scope_key=f"replay-{MATH_VERSION}:{scope}:{revision}", now=now,
        )
        ledger.available_cents, ledger.committed_cents = result.available_cents, result.committed_cents
        ledger.realized_profit_cents, ledger.realized_loss_cents = result.realized_profit_cents, result.realized_loss_cents
        ledger.peak_equity_cents, ledger.updated_at = result.peak_equity_cents, now
        for ticket in result.tickets:
            res = db.execute(insert(CapitalLabTicket).values(
                mode="historical", bankroll_mode="cumulative", strategy=ledger.strategy,
                strategy_schema_version=strategy_shadow.SCHEMA_VERSION, band=ledger.band,
                market_scope=ledger.market_scope, method_config_id=config.id, ledger_id=ledger.id,
                match_id=ticket["match_id"], strategy_capture_match_id=ticket["match_id"], market=ticket["market"],
                probability=ticket["probability"], price=ticket["price"], bookmaker=ticket["bookmaker"],
                decision_at=dt.datetime.fromisoformat(ticket["decision_at"].rstrip("Z")),
                kickoff_utc=dt.datetime.fromisoformat(ticket["kickoff"].rstrip("Z")),
                capital_available_before_cents=ticket["capital_available_before_cents"],
                capital_committed_before_cents=ticket["capital_committed_before_cents"],
                stake_cents=ticket["stake_cents"], decision=ticket["decision"], reason=ticket["reason"],
                sequence_label=ticket["sequence_label"], created_at=now,
                adaptive_audit={"allocation": ticket["allocation"]} if ticket.get("allocation") else None,
            ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]).returning(CapitalLabTicket.id))
            ticket_id = res.scalar_one_or_none()
            if ticket_id is None or ticket["status"] == "pending":
                continue
            db.execute(insert(CapitalLabSettlement).values(
                ticket_id=ticket_id, settled_at=dt.datetime.fromisoformat(ticket["settled_at"].rstrip("Z")), status=ticket["status"], profit_cents=ticket["profit_cents"],
                capital_available_after_cents=ticket["capital_available_after_cents"],
                capital_committed_after_cents=ticket["capital_committed_after_cents"],
            ).on_conflict_do_nothing(index_elements=["ticket_id"]))
            created += 1
    db.flush()
    return created


# ---------------------------------------------------------------------------
# Seguimiento prospectivo: captura por lotes (spec 12) -- una sola lectura de
# `StrategyCapture` por tick, fan-out en memoria a los <=2 market_scope
# aplicables x N configuraciones, nunca 1 lectura por ledger.
# ---------------------------------------------------------------------------

def _round_scope_key(match):
    return f"{match.competition.code}:{match.season_id}:{match.round_name or match.matchday}"


def _get_or_create_ledger(db, insert, *, mode, bankroll_mode, strategy, band, market_scope, config, scope_key, now):
    ledger = db.query(CapitalLabLedger).filter_by(
        mode=mode, bankroll_mode=bankroll_mode, strategy=strategy, band=band, market_scope=market_scope,
        method_config_id=config.id, scope_key=scope_key,
    ).one_or_none()
    if ledger is not None:
        return ledger
    reserve = int(config.params["reserve_fraction"] * DEFAULT_INITIAL_CAPITAL_CENTS) if config.method == "reserve" else 0
    available = DEFAULT_INITIAL_CAPITAL_CENTS - reserve
    db.execute(insert(CapitalLabLedger).values(
        mode=mode, bankroll_mode=bankroll_mode, strategy=strategy, band=band, market_scope=market_scope,
        method_config_id=config.id, scope_key=scope_key, initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
        protected_reserve_cents=reserve, available_cents=available, committed_cents=0, realized_profit_cents=0,
        realized_loss_cents=0, peak_equity_cents=DEFAULT_INITIAL_CAPITAL_CENTS, created_at=now, updated_at=now,
    ).on_conflict_do_nothing(index_elements=[
        "mode", "bankroll_mode", "strategy", "band", "market_scope", "method_config_id", "scope_key",
    ]))
    db.flush()
    return db.query(CapitalLabLedger).filter_by(
        mode=mode, bankroll_mode=bankroll_mode, strategy=strategy, band=band, market_scope=market_scope,
        method_config_id=config.id, scope_key=scope_key,
    ).one()


def _capture_scopes(capture, strategy, band):
    from backend.app.services.prematch import capture_choice

    for scope in MARKET_SCOPES:
        decision = capture_choice(capture.payload, strategy, band,
                                  "only_corners" if scope == "corners_only" else scope)
        if decision and _market_scope_matches(decision["market"], scope):
            yield scope, decision


def _capture_adaptive(db, insert, cutoff, due, already, *, realtime):
    for seed in cai.SEEDS + cai.V2_SEEDS:
        db.execute(insert(CapitalMethodConfig).values(
            **seed, version=cai.engine_version(seed["params"]), is_reference=True, is_stress_test=False, created_at=cutoff,
        ).on_conflict_do_nothing(index_elements=["method", "name", "version"]))
    configs = db.query(CapitalMethodConfig).filter_by(method="cai", is_reference=True, retired_at=None).all()
    grouped = defaultdict(list)
    for capture, match in due:
        for key in capture.payload["decisions"]:
            strategy, band = key.split(":", 1)
            for scope, decision in _capture_scopes(capture, strategy, band):
                grouped[strategy, band, scope].append((capture, match, decision))
    created = 0
    for (strategy, band, scope), rows in grouped.items():
        for config in configs:
            ledger = _get_or_create_ledger(
                db, insert, mode="prospective", bankroll_mode="cumulative", strategy=strategy, band=band,
                market_scope=scope, config=config, scope_key="", now=cutoff,
            )
            eligible = [(capture, match, decision) for capture, match, decision in rows
                        if config.created_at <= capture.captured_at <= cutoff < match.kickoff_utc
                        and (ledger.id, match.id) not in already]
            if not eligible:
                continue
            records = db.query(CapitalLabTicket, CapitalLabSettlement, Match).outerjoin(
                CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id,
            ).join(Match, Match.id == CapitalLabTicket.match_id).options(joinedload(Match.competition)).filter(
                CapitalLabTicket.ledger_id == ledger.id, CapitalLabTicket.decision == "selected",
            )
            records = records.all()
            if cai.engine_version(config.params) == 2 and any(
                settlement and settlement.settled_at >= cutoff for _, settlement, _ in records
            ):
                continue
            pending, observations = cai.prospective_inputs([
                (cai.Opportunity(t.match_id, m.competition.code, t.market, t.kickoff_utc, t.probability, t.price,
                                  (t.adaptive_audit or {}).get("uncertainty_width", .24)),
                 t.stake_cents, settlement.settled_at if settlement else None,
                 settlement.status if settlement else None, settlement.profit_cents if settlement else None)
                for t, settlement, m in records
            ], cutoff)
            candidates = [cai.opportunity(m.id, m.competition.code, m.kickoff_utc, d) for _, m, d in eligible]
            state = _ledger_state(ledger)
            sizes, audit = cai.allocate(config.params, state, candidates, observations, pending, cutoff)
            for capture, match, decision in eligible:
                if realtime and dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) >= match.kickoff_utc:
                    continue
                stake = sizes[match.id]
                inserted = db.execute(insert(CapitalLabTicket).values(
                    mode="prospective", bankroll_mode="cumulative", strategy=strategy, band=band, market_scope=scope,
                    strategy_schema_version=capture.payload.get("selection_policy_version", strategy_shadow.SCHEMA_VERSION),
                    method_config_id=config.id, ledger_id=ledger.id, match_id=match.id,
                    strategy_capture_match_id=match.id, market=decision["market"], probability=decision["probability"],
                    price=decision["price"], bookmaker=decision.get("bookmaker"), decision_at=cutoff,
                    kickoff_utc=match.kickoff_utc, capital_available_before_cents=state.available_cents,
                    capital_committed_before_cents=state.committed_cents, stake_cents=stake,
                    decision="selected" if stake else "abstained",
                    reason="cai_asignacion" if stake else "cai_sin_ventaja_o_presupuesto",
                    adaptive_audit=audit[match.id], sequence_label="real_time", created_at=cutoff,
                ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]).returning(
                    CapitalLabTicket.id,
                )).scalar_one_or_none()
                if inserted is not None:
                    ledger.available_cents -= stake
                    ledger.committed_cents += stake
                    ledger.updated_at = cutoff
                    created += 1
    return created


def _capture_six_percent(db, insert, cutoff, due, already, *, realtime):
    """Mismo patron que `_capture_adaptive`: metodo conjunto (presupuesto
    diario, no por seleccion), ledger propio por `(strategy, band, scope)`,
    sembrado perezoso -- nunca via `ensure_reference_scenarios` (eso solo
    sirve a los metodos que pasan por `_size`/`resolve_batch`)."""
    for seed in six_percent.SEEDS:
        db.execute(insert(CapitalMethodConfig).values(
            **seed, version=1, is_reference=True, is_stress_test=False, created_at=cutoff,
        ).on_conflict_do_nothing(index_elements=["method", "name", "version"]))
    configs = db.query(CapitalMethodConfig).filter_by(method="six_percent", is_reference=True, retired_at=None).all()
    grouped = defaultdict(list)
    for capture, match in due:
        for key in capture.payload["decisions"]:
            strategy, band = key.split(":", 1)
            for scope, decision in _capture_scopes(capture, strategy, band):
                grouped[strategy, band, scope].append((capture, match, decision))
    created = 0
    for (strategy, band, scope), rows in grouped.items():
        for config in configs:
            ledger = _get_or_create_ledger(
                db, insert, mode="prospective", bankroll_mode="cumulative", strategy=strategy, band=band,
                market_scope=scope, config=config, scope_key="", now=cutoff,
            )
            eligible = [(capture, match, decision) for capture, match, decision in rows
                        if config.created_at <= capture.captured_at <= cutoff < match.kickoff_utc
                        and (ledger.id, match.id) not in already]
            if not eligible:
                continue
            start, end = six_percent.jornada_bounds(six_percent.jornada_date(cutoff))
            known_before = db.query(func.count(CapitalLabTicket.id)).filter(
                CapitalLabTicket.ledger_id == ledger.id, CapitalLabTicket.decision_at >= start,
                CapitalLabTicket.decision_at < end, CapitalLabTicket.reason.in_(["porcentaje_diario", "sin_presupuesto"]),
            ).scalar() or 0
            state = _ledger_state(ledger)
            bankroll_cents = six_percent.bankroll_reference_cents(state)
            if not config.params.get("refresh_on_settle", True):
                # Banca congelada al corte de la jornada (regla 2): se resta
                # lo liquidado DESDE ese corte para recuperar la banca de
                # entonces -- nunca una lectura directa de un valor pasado.
                delta_today = db.query(func.coalesce(func.sum(CapitalLabSettlement.profit_cents), 0)).join(
                    CapitalLabTicket, CapitalLabTicket.id == CapitalLabSettlement.ticket_id,
                ).filter(
                    CapitalLabTicket.ledger_id == ledger.id, CapitalLabSettlement.settled_at >= start,
                    CapitalLabSettlement.settled_at < end,
                ).scalar() or 0
                bankroll_cents -= delta_today
            sizing = six_percent.size_batch(
                config.params, state, bankroll_reference_cents=bankroll_cents, known_before=known_before,
                batch_size=len(eligible),
            )
            for capture, match, decision in eligible:
                if realtime and dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) >= match.kickoff_utc:
                    continue
                inserted = db.execute(insert(CapitalLabTicket).values(
                    mode="prospective", bankroll_mode="cumulative", strategy=strategy, band=band, market_scope=scope,
                    strategy_schema_version=capture.payload.get("selection_policy_version", strategy_shadow.SCHEMA_VERSION),
                    method_config_id=config.id, ledger_id=ledger.id, match_id=match.id,
                    strategy_capture_match_id=match.id, market=decision["market"], probability=decision["probability"],
                    price=decision["price"], bookmaker=decision.get("bookmaker"), decision_at=cutoff,
                    kickoff_utc=match.kickoff_utc, capital_available_before_cents=state.available_cents,
                    capital_committed_before_cents=state.committed_cents, stake_cents=sizing.stake_cents,
                    decision=sizing.decision, reason=sizing.reason, adaptive_audit={"allocation": sizing.audit()},
                    sequence_label="real_time", created_at=cutoff,
                ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]).returning(
                    CapitalLabTicket.id,
                )).scalar_one_or_none()
                if inserted is not None:
                    ledger.available_cents -= sizing.stake_cents
                    ledger.committed_cents += sizing.stake_cents
                    ledger.updated_at = cutoff
                    created += 1
    return created


def capture_capital_lab_due(db, now=None, *, bankroll_modes=BANKROLL_MODES):
    """Congela tickets para los partidos ya capturados por el Laboratorio de
    Estrategias cuyo plazo aun no ha vencido. Nunca lee resultados de
    partidos -- solo consume `StrategyCapture.payload`."""
    cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": CAPITAL_LAB_ADVISORY_LOCK_ID})
    ensure_reference_scenarios(db, cutoff)
    insert = _insert(db)

    configs = {c.id: c for c in db.query(CapitalMethodConfig).filter(
        CapitalMethodConfig.is_reference.is_(True), CapitalMethodConfig.method.notin_(["cai", "six_percent"]))}
    custom_configs = db.query(CapitalMethodConfig).filter(
        CapitalMethodConfig.is_reference.is_(False), CapitalMethodConfig.retired_at.is_(None),
    ).all()

    ledgers_by_key = {
        (l.mode, l.bankroll_mode, l.strategy, l.band, l.market_scope, l.method_config_id, l.scope_key): l
        for l in db.query(CapitalLabLedger).filter(CapitalLabLedger.bankroll_mode == "cumulative").all()
    }
    custom_ledgers = db.query(CapitalLabLedger).filter(
        CapitalLabLedger.method_config_id.in_([c.id for c in custom_configs]),
    ).all() if custom_configs else []

    already = {(t.ledger_id, t.match_id) for t in db.query(CapitalLabTicket.ledger_id, CapitalLabTicket.match_id)}
    due = db.query(StrategyCapture, Match).join(Match, Match.id == StrategyCapture.match_id).filter(
        StrategyCapture.captured_at <= cutoff, Match.kickoff_utc > cutoff, Match.status == "scheduled",
    ).options(joinedload(Match.competition)).order_by(Match.kickoff_utc, Match.id).all()

    reliability_cache: dict = {}
    created = 0
    jobs = defaultdict(list)
    for capture, match in due:
        for strategy in strategy_shadow.WEIGHTS:
            for band in strategy_shadow.BANDS:
                for scope, decision in _capture_scopes(capture, strategy, band):
                    for config in list(configs.values()) + custom_configs:
                        for bankroll_mode in bankroll_modes:
                            if config.is_reference and bankroll_mode == "cumulative":
                                ledger = ledgers_by_key.get(
                                    ("prospective", "cumulative", strategy, band, scope, config.id, ""))
                                if ledger is None:
                                    continue
                            elif config.is_reference:
                                ledger = _get_or_create_ledger(
                                    db, insert, mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy,
                                    band=band, market_scope=scope, config=config,
                                    scope_key=_round_scope_key(match), now=cutoff,
                                )
                            else:
                                ledger = next(
                                    (l for l in custom_ledgers if l.method_config_id == config.id
                                     and l.strategy == strategy and l.band == band and l.market_scope == scope
                                     and l.bankroll_mode == bankroll_mode), None,
                                )
                                if ledger is None or capture.captured_at < ledger.created_at:
                                    continue
                            if (ledger.id, match.id) in already:
                                continue
                            jobs[ledger.id].append((ledger, config, capture, match, decision))
                            already.add((ledger.id, match.id))

    reinvestment_ids = [identifier for identifier, rows in jobs.items() if rows[0][1].method == "reinvestment"]
    settled_counts = dict(db.query(CapitalLabTicket.ledger_id, func.count(CapitalLabSettlement.ticket_id))
        .join(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id)
        .filter(CapitalLabTicket.ledger_id.in_(reinvestment_ids), CapitalLabSettlement.settled_at < cutoff)
        .group_by(CapitalLabTicket.ledger_id).all()) if reinvestment_ids else {}
    for rows in jobs.values():
        ledger, config, *_ = rows[0]
        state = _ledger_state(ledger, settled_counts.get(ledger.id, 0))
        intentions = {match.id: _size(config.method, config.params, state, decision, db=db,
            competition_code=match.competition.code, decision_at=cutoff, reliability_cache=reliability_cache,
            intent=True) for _, _, _, match, decision in rows}
        amounts = resolve_batch(state, [Request(identifier, outcome, max(1, config.params.get("min_stake_cents", 0)))
            for identifier, outcome in intentions.items() if outcome.decision == "selected"])
        for _, _, capture, match, decision in rows:
            outcome, allocation = amounts.get(match.id, (intentions[match.id], None))
            if allocation:
                allocation = {**allocation, "method": config.method, "source_at": capture.captured_at.isoformat() + "Z"}
            strategy, band, scope, bankroll_mode = ledger.strategy, ledger.band, ledger.market_scope, ledger.bankroll_mode
            inserted = db.execute(insert(CapitalLabTicket).values(
                mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy,
                strategy_schema_version=capture.payload.get("selection_policy_version", strategy_shadow.SCHEMA_VERSION), band=band,
                market_scope=scope, method_config_id=config.id, ledger_id=ledger.id,
                match_id=match.id, strategy_capture_match_id=match.id, market=decision["market"],
                probability=decision["probability"], price=decision["price"],
                bookmaker=decision.get("bookmaker"), decision_at=cutoff,
                kickoff_utc=match.kickoff_utc,
                capital_available_before_cents=state.available_cents,
                capital_committed_before_cents=state.committed_cents,
                stake_cents=outcome.stake_cents, decision=outcome.decision, reason=outcome.reason,
                adaptive_audit={"allocation": allocation} if allocation else None,
                sequence_label="real_time", created_at=cutoff,
            ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]).returning(CapitalLabTicket.id)).scalar_one_or_none()
            if inserted is None:
                continue
            if outcome.decision == "selected":
                ledger.available_cents -= outcome.stake_cents
                ledger.committed_cents += outcome.stake_cents
                ledger.updated_at = cutoff
            created += 1
    db.flush()
    if "cumulative" in bankroll_modes:
        if now is None:
            settle_capital_lab_due(db, adaptive_v2_only=True)
        adaptive_cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        created += _capture_adaptive(db, insert, adaptive_cutoff, due, already, realtime=now is None)
        created += _capture_six_percent(db, insert, adaptive_cutoff, due, already, realtime=now is None)
    db.flush()
    return created


def settle_capital_lab_due(db, now=None, *, adaptive_v2_only=False):
    """Liquidacion idempotente: filtro previo + PK unica + on_conflict_do_nothing
    (tres capas, mismo patron que `StrategyCapture`). Usa SIEMPRE
    `selection_outcome` -- nunca reimplementa la liquidacion."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": CAPITAL_LAB_ADVISORY_LOCK_ID})
    cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    insert = _insert(db)
    already = db.query(CapitalLabSettlement.ticket_id)
    due_query = (
        db.query(CapitalLabTicket, Match)
        .join(Match, Match.id == CapitalLabTicket.match_id)
        .filter(
            ~CapitalLabTicket.id.in_(already), CapitalLabTicket.decision == "selected", CapitalLabTicket.mode == "prospective",
            Match.status.in_(("finished", "cancelled", "postponed")),
        )
        .order_by(Match.kickoff_utc, Match.id)
    )
    if adaptive_v2_only:
        due_query = due_query.join(CapitalMethodConfig, CapitalMethodConfig.id == CapitalLabTicket.method_config_id).filter(
            CapitalMethodConfig.method == "cai", CapitalMethodConfig.version == 2,
        )
    due = due_query.all()
    leads = lab_settlement.archived_goal_leads(db, [
        match for ticket, match in due if ticket.market in lab_settlement.WIN_MARKETS
    ])
    settled = 0
    for ticket, match in due:
        if match.status == "postponed" or (ticket.adaptive_audit and "allocation" not in ticket.adaptive_audit and match.status == "finished"
                                            and cutoff <= ticket.kickoff_utc):
            continue
        if match.status == "cancelled":
            status, profit = "void", 0
        else:
            result = selection_outcome(ticket.market, match.home_goals, match.away_goals, _observed_corners(db, match))
            if result is None:
                continue
            won = result or lab_settlement.reached_two_goal_lead(ticket.market, leads.get(match.id))
            status = "won" if won else "lost"
            profit = (cai.winning_profit(ticket.stake_cents, ticket.price, (ticket.adaptive_audit or {}).get("version", 1))
                      if status == "won" else -ticket.stake_cents)
        ledger_query = db.query(CapitalLabLedger).filter_by(id=ticket.ledger_id)
        if db.get_bind().dialect.name == "postgresql":
            ledger_query = ledger_query.with_for_update()
        ledger = ledger_query.one()
        ledger.committed_cents -= ticket.stake_cents
        ledger.available_cents += ticket.stake_cents + profit
        if profit >= 0:
            ledger.realized_profit_cents += profit
        else:
            ledger.realized_loss_cents += -profit
        ledger.peak_equity_cents = max(
            ledger.peak_equity_cents, ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents,
        )
        ledger.updated_at = cutoff
        db.execute(insert(CapitalLabSettlement).values(
            ticket_id=ticket.id, settled_at=cutoff, status=status, profit_cents=profit,
            capital_available_after_cents=ledger.available_cents, capital_committed_after_cents=ledger.committed_cents,
        ).on_conflict_do_nothing(index_elements=["ticket_id"]))
        settled += 1
    db.flush()
    return settled


# ---------------------------------------------------------------------------
# Analisis de riesgo (spec 11): bootstrap por bloques de dia sobre la muestra
# historica real -- nunca una oportunidad sintetica.
# ---------------------------------------------------------------------------

DETERIORATION_SHIFTS = {"calibrado": 0.0, "sobreconfianza_3pp": -0.03, "evidencia_alta_sobreconfianza_3pp": -0.03}
EVIDENCE_SAMPLE_SIZES = (50, 100, 200, 300, 500, 1000)


def risk_simulation(db, *, strategy, method, params, band="principal", market_scope="all",
                     initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, scope="primary", period=None,
                     competition=None, cohort="all", seed=7, n_paths=10_000, inputs=None):
    replay = replay_historical(
        db, strategy=strategy, method=method, params=params, band=band, market_scope=market_scope,
        initial_capital_cents=initial_capital_cents, scope=scope, period=period, competition=competition,
        cohort=cohort, inputs=inputs,
    )
    settled = [t for t in replay.tickets if t["decision"] == "selected" and t["status"] in ("won", "lost")]
    if method == "cai":
        return _adaptive_risk(settled, initial_capital_cents, seed, n_paths)
    observations = tuple((t["decision_at"], t["settled_at"], t["kickoff"], (t.get("allocation") or {}).get("reserve_cents"),
                          t["probability"], t["stake_cents"], t["price"],
                          t["status"], t["profit_cents"]) for t in settled)
    return RISK_RESULTS.get(
        (MATH_VERSION, initial_capital_cents, seed, n_paths, _data_revision(observations)),
        lambda: _simulate_risk(settled, initial_capital_cents, seed, n_paths),
    )


def _adaptive_risk(tickets, capital, seed, n_paths):
    settled = [t for t in tickets if t.get("adaptive") and t["status"] in ("won", "lost") and t["stake_cents"]]
    observations = [(t["match_id"], t["league"], t["kickoff"], t["decision_at"], t["settled_at"], t["stake_cents"],
                     t["price"], t["adaptive"]["p_adapted"], t["adaptive"]["posterior_sigma"],
                     t["adaptive"].get("version"), t["adaptive"].get("profile"), t["adaptive"].get("retention_bps"))
                    for t in settled]
    return RISK_RESULTS.get(
        ("cai", cai.VERSION, capital, seed, n_paths, _data_revision(observations)),
        lambda: cai.simulate(settled, capital, seed, n_paths),
    )


def _simulate_risk(settled, initial_capital_cents, seed, n_paths):
    import numpy as np
    from itertools import groupby

    base = {"seed": seed, "n_paths": n_paths, "n_settled": len(settled),
            "assumptions": "Estrés sobre selecciones e importes del replay, con presupuesto por lote, "
                          "reservas y liquidaciones cronológicas. Las probabilidades de estrés corresponden al resultado final."}
    if not settled:
        return {**base, "insufficient_data": True}
    reserve = (settled[0].get("allocation") or {}).get("reserve_cents", 0)
    events = sorted((timestamp, kind, i) for i, ticket in enumerate(settled)
                    for kind, timestamp in enumerate((ticket["decision_at"], ticket["settled_at"])))
    rng = np.random.default_rng(seed)
    shift = rng.choice(list(DETERIORATION_SHIFTS.values()), n_paths)
    available = np.full(n_paths, initial_capital_cents - reserve, dtype=np.int64)
    committed = np.zeros_like(available)
    peak = np.full_like(available, initial_capital_cents)
    drawdowns = np.zeros_like(available)
    stakes = {}
    daily_noise = {}
    for (_, kind), group in groupby(events, key=lambda event: event[:2]):
        batch = [event[2] for event in group]
        if kind == 0:
            total = sum(settled[i]["stake_cents"] for i in batch)
            budget = np.minimum(available, total)
            for i in batch:
                stake = settled[i]["stake_cents"] * budget // max(1, total)
                stakes[i] = stake
                available -= stake
                committed += stake
        else:
            for i in batch:
                ticket = settled[i]
                stake = stakes.pop(i)
                day = ticket["kickoff"][:10]
                if day not in daily_noise:
                    daily_noise[day] = rng.normal(0, .05, n_paths)
                p = np.clip(ticket["probability"] + shift + daily_noise[day], 1e-4, 1-1e-4)
                net = np.where(rng.random(n_paths) < p, np.rint(stake * (ticket["price"] - 1)), -stake).astype(np.int64)
                available += stake + net
                committed -= stake
            equity = available + committed + reserve
            peak = np.maximum(peak, equity)
            drawdowns = np.maximum(drawdowns, peak - equity)
    finals = sorted((available + committed + reserve).tolist())
    drawdowns = sorted(drawdowns.tolist())
    loss_count = sum(value < initial_capital_cents for value in finals)

    def pct(values, p):
        return values[min(len(values) - 1, int(p * (len(values) - 1)))]

    tail_n = max(1, int(0.05 * len(finals)))
    chrono = sorted(settled, key=lambda t: t["decision_at"])
    evidence = {}
    for n in EVIDENCE_SAMPLE_SIZES:
        if len(chrono) >= n:
            subset = chrono[:n]
            wins = sum(t["status"] == "won" for t in subset)
            profit = sum(t["profit_cents"] for t in subset)
            evidence[n] = {"n": n, "accuracy": wins / n, "profit_cents": profit,
                          "roi": profit / sum(t["stake_cents"] for t in subset)}
    return {
        **base,
        "median_final_cents": pct(finals, 0.5), "p5_final_cents": pct(finals, 0.05),
        "p25_final_cents": pct(finals, 0.25), "p75_final_cents": pct(finals, 0.75),
        "p95_final_cents": pct(finals, 0.95), "probability_of_loss": loss_count / n_paths,
        "max_drawdown_median_cents": pct(drawdowns, 0.5), "max_drawdown_p95_cents": pct(drawdowns, 0.95),
        "cvar_5pct_cents": statistics.mean(finals[:tail_n]),
        "evidence_by_sample_size": evidence,
        "deterioration_scenarios": list(DETERIORATION_SHIFTS),
    }


# ---------------------------------------------------------------------------
# Historial (spec 13): mismo patron de busqueda/filtro/orden/paginacion que
# `strategy_dashboard.selection_history`, con las columnas propias de
# Capital (importe virtual, capital antes/despues, motivo de abstencion).
# ---------------------------------------------------------------------------

CAPITAL_LAB_HISTORY_FIELDS = ("match_id", "match", "league", "competition", "kickoff", "decision_at", "market",
                              "probability", "price", "bookmaker", "stake_cents", "status", "profit_cents",
                              "capital_before_cents", "capital_after_cents", "reason",
                              # Spec 8: "efectivo disponible" en el momento de decidir, distinto de
                              # "banca de referencia" (`capital_before_cents`, que es patrimonio total).
                              "capital_available_before_cents")


def _search_key(value):
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))


def capital_lab_history(tickets, *, search="", status=None, sort="kickoff", direction="desc", page=1, page_size=25,
                        export=False, batch=None):
    needle = _search_key(search).split()
    matches = []
    for ticket in tickets:
        row_status = ticket["status"] if ticket["decision"] == "selected" else "abstained"
        if batch is not None:
            # Spec 8: "desplegar cada lote" nunca debe quedar cortado por la
            # paginacion -- se pide el lote completo por su identificador,
            # al margen de busqueda/estado/orden/pagina activos.
            if ticket.get("batch_id") == batch:
                matches.append((ticket, row_status))
            continue
        if status and row_status != status:
            continue
        if needle and not all(token in _search_key(ticket["match"]) for token in needle):
            continue
        matches.append((ticket, row_status))
    matches.sort(key=lambda item: (item[0]["kickoff"], item[0]["match_id"]), reverse=True)
    if batch is None and (sort != "kickoff" or direction != "desc"):
        present = [item for item in matches if item[0].get(sort) is not None]
        missing = [item for item in matches if item[0].get(sort) is None]
        present.sort(key=lambda item: item[0][sort], reverse=(direction == "desc"))
        matches = present + missing if direction == "desc" else missing + present
    total = len(matches)
    unpaginated = export or batch is not None
    pages = max(1, math.ceil(total / page_size)) if page_size else 1
    page = 1 if batch is not None else min(max(page, 1), pages)
    start = (page - 1) * page_size
    rows = []
    for ticket, row_status in (matches if unpaginated else matches[start:start + page_size]):
        row = {key: ticket.get(key) for key in CAPITAL_LAB_HISTORY_FIELDS}
        row["status"] = row_status
        for field in ("batch_id", "batch_size", "settled_at", "settlement_clock", *lab_settlement.DETAIL_FIELDS):
            row[field] = ticket.get(field)
        if ticket.get("allocation") and not export:
            row["allocation"] = ticket["allocation"]
        if ticket.get("adaptive"):
            row["adaptive"] = ticket["adaptive"]
            row["settled_at"] = ticket.get("settled_at")
        rows.append(row)
    return {"rows": rows, "total": total, "page": page, "page_size": page_size}


def capital_lab_history_csv(rows):
    import csv
    import io

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    fields = CAPITAL_LAB_HISTORY_FIELDS + ("batch_id", "batch_size", "settled_at", "settlement_clock", *lab_settlement.DETAIL_FIELDS)
    if any(row.get("adaptive") for row in rows):
        fields += ("adaptive",)
    writer.writerow(fields)
    for row in rows:
        values = [json.dumps(row.get(key), sort_keys=True) if key == "adaptive" else row.get(key) for key in fields]
        writer.writerow([f"'{value}" if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for value in values])
    return "﻿" + buffer.getvalue()


def _tickets_by_ledger(db, ledgers):
    """Tickets ya persistidos (prospectivos o del backfill de referencia)
    de un ledger, en la misma forma de diccionario que produce
    `replay_historical` -- para que `capital_lab_history`/`summarize`
    funcionen igual en ambos modos."""
    if not ledgers:
        return {}
    rows = (
        db.query(CapitalLabTicket, CapitalLabSettlement, Match)
        .outerjoin(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id)
        .join(Match, Match.id == CapitalLabTicket.match_id)
        .filter(CapitalLabTicket.ledger_id.in_(ledgers))
        .options(joinedload(Match.home_team), joinedload(Match.away_team), joinedload(Match.competition))
        .order_by(CapitalLabTicket.kickoff_utc, CapitalLabTicket.match_id)
        .all()
    )
    tickets = defaultdict(list)
    for ticket, settlement, match in rows:
        ledger = ledgers[ticket.ledger_id]
        status = settlement.status if settlement else "pending"
        profit = settlement.profit_cents if settlement else None
        capital_before = ticket.capital_available_before_cents + ticket.capital_committed_before_cents \
            + ledger.protected_reserve_cents
        capital_after = (settlement.capital_available_after_cents + settlement.capital_committed_after_cents
                         + ledger.protected_reserve_cents) if settlement else capital_before
        tickets[ledger.id].append({
            "settled_at": settlement.settled_at.isoformat() + "Z" if settlement else None,
            "settlement_clock": "observed" if settlement else None,
            "batch_id": ticket.decision_at.isoformat() + "Z" if (ticket.adaptive_audit or {}).get("allocation") else None,
            "batch_size": ((ticket.adaptive_audit or {}).get("allocation") or {}).get("batch_size"),
            "ticket_id": ticket.id,
            "match_id": ticket.match_id, "match": f"{match.home_team.canonical_name} - {match.away_team.canonical_name}",
            "league": match.competition.code, "competition": match.competition.code,
            "kickoff": ticket.kickoff_utc.isoformat() + "Z", "decision_at": ticket.decision_at.isoformat() + "Z",
            "market": ticket.market, "probability": ticket.probability, "price": ticket.price,
            "bookmaker": ticket.bookmaker, "stake_cents": ticket.stake_cents, "decision": ticket.decision,
            "reason": ticket.reason, "status": status, "profit_cents": profit,
            "adaptive": ticket.adaptive_audit if "allocation" not in (ticket.adaptive_audit or {}) else None,
            "allocation": (ticket.adaptive_audit or {}).get("allocation"),
            "capital_before_cents": capital_before, "capital_after_cents": capital_after,
            "capital_available_before_cents": ticket.capital_available_before_cents,
            "capital_committed_before_cents": ticket.capital_committed_before_cents,
        })
    return tickets



def _tickets_from_ledger(db, ledger):
    return _tickets_by_ledger(db, {ledger.id: ledger}).get(ledger.id, [])


def _equity_curve_from_tickets(tickets):
    if any(t.get("adaptive") for t in tickets):
        return [{"at": t["settled_at"], "equity_cents": t["capital_after_cents"]} for t in
                sorted((t for t in tickets if t.get("settled_at")), key=lambda t: (t["settled_at"], t.get("ticket_id", 0)))]
    return [{"at": t["decision_at"], "equity_cents": t["capital_after_cents"]} for t in tickets
            if t["decision"] == "selected" and t["status"] != "pending"]


# ---------------------------------------------------------------------------
# Punto de entrada unico de lectura para la API (espejo de
# `strategy_shadow.strategy_report`): resuelve el metodo por nombre, elige
# historico (replay en memoria) o prospectivo (ledger persistido) y devuelve
# el payload de la pestaña solicitada.
# ---------------------------------------------------------------------------

def resolve_method_config(db, name):
    config = db.query(CapitalMethodConfig).filter_by(name=name).order_by(CapitalMethodConfig.version.desc()).first()
    if config is None:
        seed = next((item for item in cai.SEEDS + cai.V2_SEEDS if item["name"] == name), None)
        if seed:
            return SimpleNamespace(id=None, method="cai", is_stress_test=False, params=seed["params"])
        seed = next((item for item in six_percent.SEEDS if item["name"] == name), None)
        if seed:
            return SimpleNamespace(id=None, method="six_percent", is_stress_test=False, params=seed["params"])
    if config is None and any(seed["name"] == name for seed in REFERENCE_METHOD_SEEDS):
        # Camino de lectura: siembra solo las 8 configs (barato), nunca los
        # 1.152 ledgers (eso solo lo necesita el seguimiento prospectivo).
        _ensure_reference_configs(db)
        config = db.query(CapitalMethodConfig).filter_by(name=name).order_by(CapitalMethodConfig.version.desc()).first()
    if config is None:
        raise ValueError(f"Configuracion de metodo desconocida: {name}")
    return config


def _comparison_configs(db, names):
    configs = {}
    for config in db.query(CapitalMethodConfig).filter(CapitalMethodConfig.name.in_(names)).order_by(
        CapitalMethodConfig.version.desc(),
    ):
        configs.setdefault(config.name, config)
    for name in names:
        if name not in configs:
            configs[name] = resolve_method_config(db, name)
    return configs


def capital_custom_methods(db):
    return sorted({item.name for item in db.query(CapitalMethodConfig.name).filter(
        CapitalMethodConfig.is_reference.is_(False), CapitalMethodConfig.retired_at.is_(None))})


def _ledger_chart(tickets, initial):
    by_timestamp = defaultdict(list)
    for ticket in tickets:
        if ticket["settled_at"]:
            by_timestamp[ticket["settled_at"]].append(ticket)
    equity = initial
    points = []
    for timestamp, batch in sorted(by_timestamp.items()):
        before = equity
        equity += sum(ticket["profit_cents"] for ticket in batch)
        points.append({"at": timestamp, "kind": "settlement", "equity_cents": equity, "before_cents": before,
                       "match": batch[0]["match"] if len(batch) == 1 else None, "count": len(batch)})
    return points


def _present_adaptive_reserve(method, params, balances, initial, *, reserve_key="protected_reserve_cents"):
    if method != "cai" or cai.engine_version(params) != 2 or params.get("policy", "proteccion") != "proteccion":
        return balances
    fixed = balances[reserve_key]
    cash = balances["available_cents"]
    equity = cash + balances["committed_cents"] + fixed
    target = cai.reserve_target(initial, equity, fixed, params.get("retention_bps", 5000))
    earmark = min(cash, target - fixed)
    return {**balances, "available_cents": cash - earmark, reserve_key: fixed + earmark}


def capital_lab_report(db, *, view, strategy, method, band="principal", market_scope="all",
                       bankroll_mode="cumulative", mode="historical", initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
                       scope="primary", competition=None, period=None, round_number=None, cohort="all",
                       date_from=None, date_to=None, compare_by=None, seed=7, n_paths=10_000,
                       history_search="", history_status=None, history_sort="kickoff", history_direction="desc",
                       history_page=1, history_size=25, history_batch=None, compact=False, include_curves=False,
                       part=None):
    if method in {seed["name"] for seed in cai.SEEDS + cai.V2_SEEDS + six_percent.SEEDS}:
        bankroll_mode = "cumulative"
    inputs = HistoricalInputs(db)
    optimal_analysis = None
    comparison_configs = {}
    comparison_ledgers = {}
    comparison_tickets = {}
    comparing = view == "comparison" and part != "summary"
    reference_methods = [seed["name"] for seed in REFERENCE_METHOD_SEEDS + cai.SEEDS + cai.V2_SEEDS + six_percent.SEEDS]
    if comparing and compare_by != "strategy" and not (
        mode == "prospective" and method == OPTIMAL_RETROSPECTIVE_METHOD_NAME
    ):
        names = dict.fromkeys([*reference_methods, method])
        names.pop(OPTIMAL_RETROSPECTIVE_METHOD_NAME, None)
        comparison_configs = _comparison_configs(db, names)

    if method == OPTIMAL_RETROSPECTIVE_METHOD_NAME:
        if mode == "prospective":
            # El identificador generico "calcula ahora" nunca tiene un
            # ledger propio -- hay que congelar una configuracion concreta
            # primero (ver POST /optimal-fraction/freeze); eso si resuelve
            # por el camino normal, con su propio nombre.
            return {
                "mode": mode, "bankroll_mode": bankroll_mode, "strategy": strategy, "method": method, "band": band,
                "market_scope": market_scope, "method_family": "optimal_fraction", "is_stress_test": False,
                "summary": summarize([], [], initial_capital_cents, initial_capital_cents, 0, 0),
                "history": capital_lab_history([], page=1, page_size=history_size),
                "needs_freeze": True,
                "custom_methods": sorted({item.name for item in db.query(CapitalMethodConfig.name).filter(
                    CapitalMethodConfig.is_reference.is_(False), CapitalMethodConfig.retired_at.is_(None))}),
            }
        replay, optimal_analysis = compute_optimal_capitalization(
            db, strategy=strategy, band=band, market_scope=market_scope, scope=scope, competition=competition,
            period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
            initial_capital_cents=initial_capital_cents, bankroll_mode=bankroll_mode, inputs=inputs,
            diagnostics=not compact and part != "summary",
        )
        tickets, equity_curve = replay.tickets, replay.equity_curve
        available, committed, reserve, initial = (
            replay.available_cents, replay.committed_cents, replay.protected_reserve_cents, replay.initial_capital_cents,
        )
        config_method_family, config_is_stress_test, config_id = "optimal_fraction", False, None
        config_params = {"fraction": optimal_analysis["fraction"] or 0.0}
    else:
        config = comparison_configs.get(method) or resolve_method_config(db, method)
        config_method_family, config_is_stress_test, config_id = config.method, config.is_stress_test, config.id
        config_params = config.params

        if mode == "prospective":
            ledger_query = db.query(CapitalLabLedger).filter_by(
                mode="prospective", bankroll_mode=bankroll_mode, band=band,
                market_scope=market_scope, scope_key="",
            )
            if comparing:
                strategies = list(strategy_shadow.WEIGHTS) if compare_by == "strategy" else [strategy]
                config_ids = [item.id for item in comparison_configs.values()] or [config.id]
                ledgers = ledger_query.filter(
                    CapitalLabLedger.strategy.in_(strategies), CapitalLabLedger.method_config_id.in_(config_ids),
                ).all()
                comparison_ledgers = {(item.strategy, item.method_config_id): item for item in ledgers}
                comparison_tickets = _tickets_by_ledger(db, {item.id: item for item in ledgers})
                ledger = comparison_ledgers.get((strategy, config.id))
                tickets = comparison_tickets.get(ledger.id, []) if ledger else []
            else:
                ledger = ledger_query.filter_by(strategy=strategy, method_config_id=config.id).one_or_none()
                tickets = _tickets_from_ledger(db, ledger) if ledger else []
            equity_curve = _equity_curve_from_tickets(tickets)
            available = ledger.available_cents if ledger else initial_capital_cents
            committed = ledger.committed_cents if ledger else 0
            reserve = ledger.protected_reserve_cents if ledger else 0
            initial = ledger.initial_capital_cents if ledger else initial_capital_cents
        else:
            replay = replay_historical(
                db, strategy=strategy, method=config.method, params=config.params, band=band, market_scope=market_scope,
                initial_capital_cents=initial_capital_cents, scope=scope, competition=competition, period=period,
                round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
                bankroll_mode=bankroll_mode, inputs=inputs,
            )
            tickets, equity_curve = replay.tickets, replay.equity_curve
            available, committed, reserve, initial = (
                replay.available_cents, replay.committed_cents, replay.protected_reserve_cents, replay.initial_capital_cents,
            )

    if config_method_family == "cai":
        bankroll_mode = "cumulative"

    if view == "export":
        page = capital_lab_history(tickets, search=history_search, status=history_status, sort=history_sort,
                                   direction=history_direction, page=1, page_size=10**9, export=True)
        return capital_lab_history_csv(page["rows"])

    payload = {
        "mode": mode, "bankroll_mode": bankroll_mode, "strategy": strategy, "method": method, "band": band,
        "market_scope": market_scope, "method_family": config_method_family, "is_stress_test": config_is_stress_test,
        "summary": summarize(tickets, equity_curve, initial, available, committed, reserve),
        "engine_version": f"capital-batch-v1/replay-{MATH_VERSION}" if mode == "historical" else "observed_ledger",
    }
    payload["summary"] = _present_adaptive_reserve(config_method_family, config_params, payload["summary"], initial)
    if not compact and part != "summary":
        payload["history"] = capital_lab_history(
            tickets, search=history_search, status=history_status, sort=history_sort,
            direction=history_direction, page=history_page, page_size=history_size, batch=history_batch,
        )
    table_rows = payload.get("history", {}).get("rows", [])
    if table_rows:
        fixtures = {match.id: match for match in db.query(Match).options(joinedload(Match.home_team),
            joinedload(Match.away_team), joinedload(Match.competition)).filter(
                Match.id.in_({row["match_id"] for row in table_rows})).all()}
        for row in table_rows:
            match = fixtures.get(row["match_id"])
            if match:
                row["competition"] = match.competition.name
                row["teams"] = [{"name": team.canonical_name, "logo_url": team.logo_url}
                                for team in (match.home_team, match.away_team)]
    if not compact:
        payload["custom_methods"] = capital_custom_methods(db)
    if config_method_family == "cai" and not compact and part != "summary":
        payload["adaptive"] = cai.diagnostics(tickets, initial)
    if optimal_analysis is not None and not compact and part != "summary":
        payload["optimal_capitalization"] = optimal_analysis
    if view in ("simulator", "evolution") and part != "summary":
        payload["chart_curve"] = replay.accounting_curve if mode == "historical" else _ledger_chart(tickets, initial)
        if mode == "historical":
            payload["capital_timeline"] = [
                _present_adaptive_reserve(config_method_family, config_params, point, initial, reserve_key="reserve_cents")
                for point in replay.capital_timeline
            ]
        payload["chart_clock"] = ("adaptive_historical" if config_method_family == "cai" else "historical_settlement_estimate") \
            if mode == "historical" else "ledger_settlement"
        if view == "evolution" and not compact:
            payload["equity_curve"] = equity_curve
    elif view == "comparison" and part != "summary":
        others = (list(strategy_shadow.WEIGHTS) if compare_by == "strategy" else
                  reference_methods + [OPTIMAL_RETROSPECTIVE_METHOD_NAME])
        rows = []
        curves = {}
        for other in others:
            other_strategy = strategy if compare_by != "strategy" else other
            other_method = other if compare_by != "strategy" else method
            if (other_strategy, other_method) == (strategy, method):
                row_summary = payload["summary"]
                curve = replay.accounting_curve if mode == "historical" else _ledger_chart(tickets, initial)
            elif other_method == OPTIMAL_RETROSPECTIVE_METHOD_NAME:
                if mode == "prospective":
                    row_summary = summarize([], [], initial_capital_cents, initial_capital_cents, 0, 0)
                    curve = []
                else:
                    other_replay, _ = compute_optimal_capitalization(
                        db, strategy=other_strategy, band=band, market_scope=market_scope, scope=scope,
                        competition=competition, period=period, round_number=round_number, cohort=cohort,
                        date_from=date_from, date_to=date_to, initial_capital_cents=initial_capital_cents,
                        bankroll_mode=bankroll_mode, inputs=inputs, diagnostics=False, matched_timing=config_method_family == "cai",
                    )
                    row_summary = other_replay.summary()
                    curve = other_replay.accounting_curve
            else:
                other_config = config if other_method == method else comparison_configs[other_method]
                if mode == "prospective":
                    other_ledger = comparison_ledgers.get((other_strategy, other_config.id))
                    other_tickets = comparison_tickets.get(other_ledger.id, []) if other_ledger else []
                    other_initial = other_ledger.initial_capital_cents if other_ledger else initial_capital_cents
                    row_summary = summarize(
                        other_tickets, _equity_curve_from_tickets(other_tickets), other_initial,
                        other_ledger.available_cents if other_ledger else initial_capital_cents,
                        other_ledger.committed_cents if other_ledger else 0,
                        other_ledger.protected_reserve_cents if other_ledger else 0,
                    )
                    curve = _ledger_chart(other_tickets, other_initial) if include_curves else []
                else:
                    other_replay = replay_historical(
                        db, strategy=other_strategy, method=other_config.method, params=other_config.params,
                        band=band, market_scope=market_scope, initial_capital_cents=initial_capital_cents,
                        scope=scope, competition=competition, period=period, round_number=round_number,
                        cohort=cohort, date_from=date_from, date_to=date_to, bankroll_mode=bankroll_mode,
                        inputs=inputs, matched_timing=config_method_family == "cai",
                    )
                    row_summary = other_replay.summary()
                    curve = other_replay.accounting_curve
                row_summary = _present_adaptive_reserve(other_config.method, other_config.params, row_summary,
                                                       row_summary["initial_capital_cents"])
            rows.append({"strategy": other_strategy, "method": other_method, **row_summary})
            if include_curves:
                curves[other_strategy] = curve
        if include_curves:
            payload["comparison_curves"] = curves
        payload["comparison"] = {
            "compare_by": compare_by or "method",
            "note": ("Las filas usan el reloj CAI: registro del resultado o dos horas desde el inicio."
                     if config_method_family == "cai" and mode == "historical" else
                     "Cada fila es un experimento independiente. Las estrategias y métodos pueden compartir partidos."),
            "rows": rows,
        }
    elif view == "risk" and part != "summary" and config_method_family == "cai":
        risk = _adaptive_risk(tickets, initial, seed, n_paths)
        payload["risk"] = {**risk, "assumptions": risk["assumptions"] + " El estrés usa probabilidades deportivas."}
    elif view == "risk" and part != "summary":
        payload["risk"] = risk_simulation(
            db, strategy=strategy, method=config_method_family, params=config_params, band=band,
            market_scope=market_scope, initial_capital_cents=initial_capital_cents, scope=scope, period=period,
            competition=competition, cohort=cohort, seed=seed, n_paths=n_paths, inputs=inputs,
        )
    elif view == "live" and part != "summary":
        live_ledger = ledger if mode == "prospective" else None
        related = db.query(CapitalLabLedger).filter_by(mode="prospective", bankroll_mode=bankroll_mode,
            strategy=strategy, band=band, market_scope=market_scope, method_config_id=config_id).order_by(
                CapitalLabLedger.created_at.desc(), CapitalLabLedger.id.desc()).all() if mode == "prospective" else []
        from sqlalchemy import func

        counts = {ledger_id: (selected, settled) for ledger_id, selected, settled in db.query(
            CapitalLabTicket.ledger_id, func.count(), func.count(CapitalLabSettlement.ticket_id)
        ).outerjoin(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id).filter(
            CapitalLabTicket.ledger_id.in_([item.id for item in related]),
            CapitalLabTicket.decision == "selected").group_by(CapitalLabTicket.ledger_id)} if related else {}
        payload["live"] = {
            "scenarios": [{"id": item.id, "scope": item.scope_key, "created_at": item.created_at.isoformat() + "Z",
                "updated_at": item.updated_at.isoformat() + "Z", "initial_capital_cents": item.initial_capital_cents,
                "available_cents": item.available_cents, "committed_cents": item.committed_cents,
                "protected_reserve_cents": item.protected_reserve_cents,
                "equity_cents": item.available_cents + item.committed_cents + item.protected_reserve_cents,
                "selected": counts.get(item.id, (0, 0))[0], "settled": counts.get(item.id, (0, 0))[1]}
                for item in related],
            "created_at": live_ledger.created_at.isoformat() + "Z" if live_ledger else None,
            "updated_at": live_ledger.updated_at.isoformat() + "Z" if live_ledger else None,
            "ledger_exists": live_ledger is not None,
            "recent_tickets": sorted(tickets, key=lambda t: t["decision_at"], reverse=True)[:20] if live_ledger else [],
        }
    return payload


def create_custom_config(db, *, method, name, params, now=None):
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    config = CapitalMethodConfig(method=method, name=name, version=1, is_reference=False, is_stress_test=False,
                                 params=params, created_at=now)
    db.add(config)
    db.flush()
    return config


def create_custom_ledger(db, *, config, strategy, band, market_scope, bankroll_mode="cumulative",
                         initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, now=None):
    now = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    reserve = int(config.params["reserve_fraction"] * initial_capital_cents) if config.method == "reserve" else 0
    ledger = CapitalLabLedger(
        mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy, band=band, market_scope=market_scope,
        method_config_id=config.id, scope_key="", initial_capital_cents=initial_capital_cents,
        protected_reserve_cents=reserve, available_cents=initial_capital_cents - reserve, committed_cents=0,
        realized_profit_cents=0, realized_loss_cents=0, peak_equity_cents=initial_capital_cents,
        created_at=now, updated_at=now,
    )
    db.add(ledger)
    db.flush()
    return ledger
