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
import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy import text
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
from backend.app.services import capital_math, strategy_shadow
from backend.app.services.capital_methods import LedgerState, METHOD_SIZERS, REFERENCE_METHOD_SEEDS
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
    return db.query(CapitalMethodConfig).filter(CapitalMethodConfig.is_reference.is_(True)).all()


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
        settled_count=settled_count,
    )


def _kelly_inputs(db, decision, competition_code, decision_at, reliability_cache):
    """Adaptadores de solo lectura para `capital_methods.size_kelly` -- ver
    docstring de esa funcion. `None` cuando el dato ya no existe o nunca
    existio (nunca se inventa)."""
    prediction = None
    prediction_id = decision.get("prediction_id")
    if prediction_id:
        prediction = db.get(Prediction, prediction_id)
    if competition_code not in reliability_cache:
        from backend.app.services.evaluation_service import market_track_records_with_provenance

        reliability_cache[competition_code] = market_track_records_with_provenance(
            db, competition_code, as_of=decision_at,
        )
    reliability = reliability_cache[competition_code].get((competition_code, decision["market"]))
    return prediction, reliability


def _candidate_namespace(decision):
    fetched_at = dt.datetime.fromisoformat(decision["fetched_at"]) if decision.get("fetched_at") else None
    return SimpleNamespace(
        probability=decision["probability"], price=decision["price"],
        probability_source=decision.get("corrected_source") or "original",
        age_minutes=0.0, max_age_minutes=360.0, fetched_at=fetched_at,
    )


def _size(method, params, ledger_state, decision, *, db=None, competition_code=None, decision_at=None,
          reliability_cache=None):
    candidate = _candidate_namespace(decision)
    if method == "kelly":
        prediction, reliability = (None, None)
        if db is not None:
            prediction, reliability = _kelly_inputs(db, decision, competition_code, decision_at, reliability_cache or {})
        return METHOD_SIZERS["kelly"](params, ledger_state, candidate, prediction=prediction,
                                       reliability=reliability, decision_at=decision_at)
    return METHOD_SIZERS[method](params, ledger_state, candidate)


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


def replay_historical(db, *, strategy, method, params, band="principal", market_scope="all",
                       initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS, scope="primary", market=None,
                       competition=None, period=None, round_number=None, cohort="all", date_from=None, date_to=None,
                       bankroll_mode="cumulative"):
    """Repite, en memoria, el motor de capital sobre las decisiones YA
    congeladas que `strategy_report` devuelve para ese filtro -- nunca
    persiste una fila por cada combinacion ad-hoc que explore un usuario (eso
    solo ocurre para los 1.152 escenarios de referencia, via backfill
    separado, ver `backfill_reference_history`).

    `bankroll_mode="per_round"`: el capital se reinicia al valor inicial cada
    vez que cambia la (competicion, jornada) de la ultima decision procesada
    en el orden cronologico de eventos -- un limite honesto, documentado: con
    varias competiciones simultaneas en el filtro, el reinicio sigue el
    calendario de cada partido de forma secuencial, no un corte sincronizado
    entre ligas (que no tiene una definicion unica cuando sus jornadas no
    coinciden en fecha)."""
    report = strategy_shadow.strategy_report(
        db, band=band, competition=competition, scope=scope, market=market, strategy=strategy,
        date_from=date_from, date_to=date_to, cohort=cohort, period=period, round_number=round_number,
        history_limit=None,
    )
    rows = list(reversed(report["history"]))  # strategy_report devuelve orden descendente; aqui necesitamos ascendente.

    round_keys = {}
    if bankroll_mode == "per_round" and rows:
        match_ids = [row["match_id"] for row in rows]
        for m in db.query(Match.id, Match.competition_id, Match.round_name, Match.matchday).filter(
            Match.id.in_(match_ids),
        ).all():
            round_keys[m.id] = (m.competition_id, m.round_name or m.matchday)

    reserve = int(params["reserve_fraction"] * initial_capital_cents) if method == "reserve" else 0
    available = initial_capital_cents - reserve
    result = ReplayResult(
        initial_capital_cents=initial_capital_cents, available_cents=available, protected_reserve_cents=reserve,
        peak_equity_cents=initial_capital_cents,
    )

    events = []
    for row in rows:
        decision = row["decisions"].get(strategy)
        if not decision or not _market_scope_matches(decision["market"], market_scope):
            continue
        decision_at = dt.datetime.fromisoformat(row["capture"].rstrip("Z"))
        kickoff = dt.datetime.fromisoformat(row["kickoff"].rstrip("Z"))
        events.append(dict(at=decision_at, kind="commit", match_id=row["match_id"], row=row, decision=decision))
        events.append(dict(at=kickoff, kind="settle", match_id=row["match_id"], row=row, decision=decision))
    # Orden determinista (spec 6): decisiones y liquidaciones intercaladas por
    # tiempo real; dentro del mismo instante, "commit" antes que "settle", y
    # despues por match_id -- nunca por el orden de iteracion incidental.
    events.sort(key=lambda e: (e["at"], 0 if e["kind"] == "commit" else 1, e["match_id"]))

    commits_per_minute = defaultdict(int)
    for e in events:
        if e["kind"] == "commit":
            commits_per_minute[e["at"]] += 1

    reliability_cache: dict = {}
    pending = {}
    settled_count = 0
    last_round_key = None
    for event in events:
        if event["kind"] == "commit":
            decision = event["decision"]
            if bankroll_mode == "per_round":
                key = round_keys.get(event["match_id"])
                if last_round_key is not None and key != last_round_key:
                    result.accounting_curve.append({"at": event["at"].isoformat() + "Z", "kind": "reset",
                        "before_cents": result.equity_cents, "equity_cents": initial_capital_cents,
                        "match": event["row"]["match"], "round": str(key) if key else None})
                    result.available_cents = initial_capital_cents - reserve
                    result.committed_cents = 0
                    result.realized_profit_cents = 0
                    result.realized_loss_cents = 0
                    result.peak_equity_cents = initial_capital_cents
                    settled_count = 0
                    pending.clear()
                last_round_key = key
            ledger_state = LedgerState(
                available_cents=result.available_cents, committed_cents=result.committed_cents,
                protected_reserve_cents=result.protected_reserve_cents,
                realized_profit_cents=result.realized_profit_cents, realized_loss_cents=result.realized_loss_cents,
                peak_equity_cents=result.peak_equity_cents, settled_count=settled_count,
            )
            outcome = _size(method, params, ledger_state, decision, db=db,
                            competition_code=event["row"]["league"], decision_at=event["at"],
                            reliability_cache=reliability_cache)
            equity_before = result.available_cents + result.committed_cents + result.protected_reserve_cents
            ticket = {
                "match_id": event["match_id"], "match": event["row"]["match"], "league": event["row"]["league"],
                "competition": event["row"]["league"], "teams": [],
                "kickoff": event["row"]["kickoff"], "decision_at": event["at"].isoformat() + "Z",
                "market": decision["market"], "probability": decision["probability"], "price": decision["price"],
                "bookmaker": decision.get("bookmaker"), "stake_cents": outcome.stake_cents,
                "decision": outcome.decision, "reason": outcome.reason,
                "sequence_label": "hypothetical_sequential" if commits_per_minute[event["at"]] > 1 else "real_time",
                "capital_available_before_cents": result.available_cents,
                "capital_committed_before_cents": result.committed_cents,
                "capital_before_cents": equity_before, "capital_after_cents": equity_before,
                "status": "pending", "profit_cents": None,
            }
            if outcome.decision == "selected":
                result.available_cents -= outcome.stake_cents
                result.committed_cents += outcome.stake_cents
            pending[event["match_id"]] = ticket
        else:
            ticket = pending.get(event["match_id"])
            if ticket is None or ticket["decision"] != "selected":
                continue
            raw_outcome = event["decision"]["outcome"]  # ya calculado por strategy_report via selection_outcome
            if raw_outcome == "unverified":
                raw_outcome = "pending"
            if raw_outcome == "pending":
                continue  # sigue comprometido; no se libera ni se inventa un resultado.
            stake = ticket["stake_cents"]
            if raw_outcome == "void":
                profit = 0
            elif raw_outcome == "won":
                profit = round(stake * (ticket["price"] - 1))
            else:
                profit = -stake
            equity_before_settlement = result.equity_cents
            result.available_cents += stake + profit
            result.committed_cents -= stake
            if profit >= 0:
                result.realized_profit_cents += profit
            else:
                result.realized_loss_cents += -profit
            result.peak_equity_cents = max(
                result.peak_equity_cents,
                result.available_cents + result.committed_cents + result.protected_reserve_cents,
            )
            ticket["status"] = raw_outcome
            ticket["profit_cents"] = profit
            ticket["capital_available_after_cents"] = result.available_cents
            ticket["capital_committed_after_cents"] = result.committed_cents
            ticket["capital_after_cents"] = ticket["capital_before_cents"] + profit
            result.accounting_curve.append({"at": event["at"].isoformat() + "Z", "kind": "settlement",
                "before_cents": equity_before_settlement, "equity_cents": result.equity_cents,
                "match": ticket["match"], "round": str(round_keys.get(event["match_id"])) if event["match_id"] in round_keys else None})
            result.equity_curve.append({"at": event["at"].isoformat() + "Z",
                                        "equity_cents": ticket["capital_after_cents"]})
            settled_count += 1

    result.tickets = list(pending.values())
    result.fixtures_considered = len(rows)
    return result


# ---------------------------------------------------------------------------
# Capitalizacion Matematica Optimizada: calcula, sobre las mismas decisiones
# ya congeladas que usa `replay_historical`, la fraccion constante que habria
# maximizado el crecimiento compuesto -- nunca una fuente de datos nueva.
# ---------------------------------------------------------------------------

def _strategy_price_outcome_pairs(db, *, strategy, band="principal", market_scope="all", scope="primary",
                                  market=None, competition=None, period=None, round_number=None, cohort="all",
                                  date_from=None, date_to=None, as_of=None):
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
    report = strategy_shadow.strategy_report(
        db, band=band, competition=competition, scope=scope, market=market, strategy=strategy,
        date_from=date_from, date_to=date_to, cohort=cohort, period=period, round_number=round_number,
        history_limit=None,
    )
    as_of_iso = as_of.isoformat() + "Z" if as_of else None
    pairs = []
    for row in report["history"]:
        if as_of_iso and row["capture"] > as_of_iso:
            continue
        decision = row["decisions"].get(strategy)
        if not decision or not _market_scope_matches(decision["market"], market_scope):
            continue
        outcome = decision["outcome"]
        if outcome in ("pending", "unverified"):
            continue
        pairs.append((decision["price"], outcome))
    return pairs


def compute_optimal_capitalization(db, *, strategy, band="principal", market_scope="all", scope="primary",
                                   competition=None, period=None, round_number=None, cohort="all",
                                   date_from=None, date_to=None, initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
                                   bankroll_mode="cumulative"):
    """Devuelve (ReplayResult, analisis) -- el replay usa EXACTAMENTE el
    motor de porcentaje ya existente (`size_percent`, via el alias
    `optimal_fraction` en `METHOD_SIZERS`) con la fraccion recien calculada,
    para que Historial/gráfica de evolucion cronologica sean el mismo camino
    de codigo que cualquier otro metodo -- nunca un motor nuevo."""
    pairs = _strategy_price_outcome_pairs(
        db, strategy=strategy, band=band, market_scope=market_scope, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
    )
    optimization = capital_math.optimize_fraction(pairs)
    fraction = optimization.fraction or 0.0
    replay = replay_historical(
        db, strategy=strategy, method="optimal_fraction", params={"fraction": fraction}, band=band,
        market_scope=market_scope, initial_capital_cents=initial_capital_cents, scope=scope, competition=competition,
        period=period, round_number=round_number, cohort=cohort, date_from=date_from, date_to=date_to,
        bankroll_mode=bankroll_mode,
    )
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
    return replay, analysis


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
    configs = {c.id: c for c in db.query(CapitalMethodConfig).filter(CapitalMethodConfig.is_reference.is_(True))}
    prospective_ledgers = db.query(CapitalLabLedger).filter(
        CapitalLabLedger.mode == "prospective", CapitalLabLedger.bankroll_mode == "cumulative",
    ).all()
    created = 0
    for source_ledger in prospective_ledgers:
        config = configs[source_ledger.method_config_id]
        ledger = _get_or_create_ledger(
            db, insert, mode="historical", bankroll_mode="cumulative", strategy=source_ledger.strategy,
            band=source_ledger.band, market_scope=source_ledger.market_scope, config=config, scope_key="", now=now,
        )
        result = replay_historical(
            db, strategy=ledger.strategy, method=config.method, params=config.params, band=ledger.band,
            market_scope=ledger.market_scope, initial_capital_cents=ledger.initial_capital_cents, scope=scope,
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
            ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]).returning(CapitalLabTicket.id))
            ticket_id = res.scalar_one_or_none()
            if ticket_id is None or ticket["status"] == "pending":
                continue
            db.execute(insert(CapitalLabSettlement).values(
                ticket_id=ticket_id, settled_at=now, status=ticket["status"], profit_cents=ticket["profit_cents"],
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


def capture_capital_lab_due(db, now=None, *, bankroll_modes=BANKROLL_MODES):
    """Congela tickets para los partidos ya capturados por el Laboratorio de
    Estrategias cuyo plazo aun no ha vencido. Nunca lee resultados de
    partidos -- solo consume `StrategyCapture.payload`."""
    ensure_reference_scenarios(db, now)
    cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": CAPITAL_LAB_ADVISORY_LOCK_ID})
    insert = _insert(db)

    configs = {c.id: c for c in db.query(CapitalMethodConfig).filter(CapitalMethodConfig.is_reference.is_(True))}
    custom_configs = db.query(CapitalMethodConfig).filter(CapitalMethodConfig.is_reference.is_(False)).all()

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
    for capture, match in due:
        for strategy in strategy_shadow.WEIGHTS:
            for band in strategy_shadow.BANDS:
                decision = capture.payload["decisions"].get(f"{strategy}:{band}")
                if not decision:
                    continue
                applicable_scopes = [s for s in MARKET_SCOPES if _market_scope_matches(decision["market"], s)]
                for scope in applicable_scopes:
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
                            ledger_state = _ledger_state(ledger)
                            outcome = _size(config.method, config.params, ledger_state, decision, db=db,
                                            competition_code=match.competition.code, decision_at=capture.captured_at,
                                            reliability_cache=reliability_cache)
                            db.execute(insert(CapitalLabTicket).values(
                                mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy,
                                strategy_schema_version=strategy_shadow.SCHEMA_VERSION, band=band,
                                market_scope=scope, method_config_id=config.id, ledger_id=ledger.id,
                                match_id=match.id, strategy_capture_match_id=match.id, market=decision["market"],
                                probability=decision["probability"], price=decision["price"],
                                bookmaker=decision.get("bookmaker"), decision_at=capture.captured_at,
                                kickoff_utc=match.kickoff_utc,
                                capital_available_before_cents=ledger.available_cents,
                                capital_committed_before_cents=ledger.committed_cents,
                                stake_cents=outcome.stake_cents, decision=outcome.decision, reason=outcome.reason,
                                sequence_label="real_time", created_at=cutoff,
                            ).on_conflict_do_nothing(index_elements=["ledger_id", "match_id", "market"]))
                            if outcome.decision == "selected":
                                ledger.available_cents -= outcome.stake_cents
                                ledger.committed_cents += outcome.stake_cents
                                ledger.updated_at = cutoff
                            already.add((ledger.id, match.id))
                            created += 1
    db.flush()
    return created


def settle_capital_lab_due(db, now=None):
    """Liquidacion idempotente: filtro previo + PK unica + on_conflict_do_nothing
    (tres capas, mismo patron que `StrategyCapture`). Usa SIEMPRE
    `selection_outcome` -- nunca reimplementa la liquidacion."""
    cutoff = now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": CAPITAL_LAB_ADVISORY_LOCK_ID + 1})
    insert = _insert(db)
    already = db.query(CapitalLabSettlement.ticket_id)
    due = (
        db.query(CapitalLabTicket, Match)
        .join(Match, Match.id == CapitalLabTicket.match_id)
        .filter(
            ~CapitalLabTicket.id.in_(already), CapitalLabTicket.decision == "selected",
            Match.status.in_(("finished", "cancelled", "postponed")),
        )
        .order_by(Match.kickoff_utc, Match.id)
        .all()
    )
    settled = 0
    for ticket, match in due:
        if match.status == "postponed":
            continue
        if match.status == "cancelled":
            status, profit = "void", 0
        else:
            result = selection_outcome(ticket.market, match.home_goals, match.away_goals, _observed_corners(db, match))
            if result is None:
                continue
            status = "won" if result else "lost"
            profit = round(ticket.stake_cents * (ticket.price - 1)) if status == "won" else -ticket.stake_cents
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
                     competition=None, cohort="all", seed=7, n_paths=10_000):
    replay = replay_historical(
        db, strategy=strategy, method=method, params=params, band=band, market_scope=market_scope,
        initial_capital_cents=initial_capital_cents, scope=scope, period=period, competition=competition,
        cohort=cohort,
    )
    settled = [t for t in replay.tickets if t["decision"] == "selected" and t["status"] in ("won", "lost")]
    base = {"seed": seed, "n_paths": n_paths, "n_settled": len(settled),
            "assumptions": "Bootstrap por bloques de dia sobre selecciones reales; percentiles y CVaR son supuestos "
                          "de simulacion, no resultados observados. Un N mayor en la tabla de evidencia NO es una "
                          "garantia automatica de significacion estadistica."}
    if not settled:
        return {**base, "insufficient_data": True}

    by_day = defaultdict(list)
    for t in settled:
        by_day[t["decision_at"][:10]].append(t)
    days = list(by_day.values())
    rng = random.Random(seed)
    finals, drawdowns = [], []
    loss_count = 0
    for _ in range(n_paths):
        shift = rng.choice(list(DETERIORATION_SHIFTS.values()))
        capital = peak = initial_capital_cents
        max_dd = 0
        for day in rng.choices(days, k=len(days)):
            for t in day:
                calibration_error = 0.05
                p = min(max(t["probability"] + shift + rng.gauss(0, calibration_error), 1e-4), 1 - 1e-4)
                win = rng.random() < p
                stake = t["stake_cents"]
                capital += round(stake * (t["price"] - 1)) if win else -stake
                peak = max(peak, capital)
                max_dd = max(max_dd, peak - capital)
        finals.append(capital)
        drawdowns.append(max_dd)
        loss_count += capital < initial_capital_cents
    finals.sort()
    drawdowns.sort()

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
                              "capital_before_cents", "capital_after_cents", "reason")


def _search_key(value):
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))


def capital_lab_history(tickets, *, search="", status=None, sort="kickoff", direction="desc", page=1, page_size=25,
                        export=False):
    needle = _search_key(search).split()
    rows = []
    for t in tickets:
        row_status = t["status"] if t["decision"] == "selected" else "abstained"
        if status and row_status != status:
            continue
        if needle and not all(token in _search_key(t["match"]) for token in needle):
            continue
        row = {key: t.get(key) for key in CAPITAL_LAB_HISTORY_FIELDS}
        row["status"] = row_status
        rows.append(row)
    rows.sort(key=lambda r: (r["kickoff"], r["match_id"]), reverse=True)
    if sort != "kickoff" or direction != "desc":
        present = [r for r in rows if r.get(sort) is not None]
        missing = [r for r in rows if r.get(sort) is None]
        present.sort(key=lambda r: r[sort], reverse=(direction == "desc"))
        rows = present + missing if direction == "desc" else missing + present
    total = len(rows)
    pages = max(1, math.ceil(total / page_size)) if page_size else 1
    page = min(max(page, 1), pages)
    start = (page - 1) * page_size
    return {"rows": rows if export else rows[start:start + page_size], "total": total, "page": page,
            "page_size": page_size}


def capital_lab_history_csv(rows):
    import csv
    import io

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(CAPITAL_LAB_HISTORY_FIELDS)
    for row in rows:
        writer.writerow([f"'{value}" if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for key in CAPITAL_LAB_HISTORY_FIELDS for value in (row[key],)])
    return "﻿" + buffer.getvalue()


def _tickets_from_ledger(db, ledger):
    """Tickets ya persistidos (prospectivos o del backfill de referencia)
    de un ledger, en la misma forma de diccionario que produce
    `replay_historical` -- para que `capital_lab_history`/`summarize`
    funcionen igual en ambos modos."""
    rows = (
        db.query(CapitalLabTicket, CapitalLabSettlement, Match)
        .outerjoin(CapitalLabSettlement, CapitalLabSettlement.ticket_id == CapitalLabTicket.id)
        .join(Match, Match.id == CapitalLabTicket.match_id)
        .filter(CapitalLabTicket.ledger_id == ledger.id)
        .order_by(CapitalLabTicket.kickoff_utc, CapitalLabTicket.match_id)
        .all()
    )
    tickets = []
    for ticket, settlement, match in rows:
        status = settlement.status if settlement else "pending"
        profit = settlement.profit_cents if settlement else None
        capital_before = ticket.capital_available_before_cents + ticket.capital_committed_before_cents \
            + ledger.protected_reserve_cents
        capital_after = (settlement.capital_available_after_cents + settlement.capital_committed_after_cents
                         + ledger.protected_reserve_cents) if settlement else capital_before
        tickets.append({
            "settled_at": settlement.settled_at.isoformat() + "Z" if settlement else None,
            "ticket_id": ticket.id,
            "match_id": ticket.match_id, "match": f"{match.home_team.canonical_name} - {match.away_team.canonical_name}",
            "league": match.competition.code, "competition": match.competition.code,
            "kickoff": ticket.kickoff_utc.isoformat() + "Z", "decision_at": ticket.decision_at.isoformat() + "Z",
            "market": ticket.market, "probability": ticket.probability, "price": ticket.price,
            "bookmaker": ticket.bookmaker, "stake_cents": ticket.stake_cents, "decision": ticket.decision,
            "reason": ticket.reason, "status": status, "profit_cents": profit,
            "capital_before_cents": capital_before, "capital_after_cents": capital_after,
            "capital_available_before_cents": ticket.capital_available_before_cents,
            "capital_committed_before_cents": ticket.capital_committed_before_cents,
        })
    return tickets


def _equity_curve_from_tickets(tickets):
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
    if config is None and any(seed["name"] == name for seed in REFERENCE_METHOD_SEEDS):
        # Camino de lectura: siembra solo las 8 configs (barato), nunca los
        # 1.152 ledgers (eso solo lo necesita el seguimiento prospectivo).
        _ensure_reference_configs(db)
        config = db.query(CapitalMethodConfig).filter_by(name=name).order_by(CapitalMethodConfig.version.desc()).first()
    if config is None:
        raise ValueError(f"Configuracion de metodo desconocida: {name}")
    return config


def capital_lab_report(db, *, view, strategy, method, band="principal", market_scope="all",
                       bankroll_mode="cumulative", mode="historical", initial_capital_cents=DEFAULT_INITIAL_CAPITAL_CENTS,
                       scope="primary", competition=None, period=None, round_number=None, cohort="all",
                       date_from=None, date_to=None, compare_by=None, seed=7, n_paths=10_000,
                       history_search="", history_status=None, history_sort="kickoff", history_direction="desc",
                       history_page=1, history_size=25):
    optimal_analysis = None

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
            initial_capital_cents=initial_capital_cents, bankroll_mode=bankroll_mode,
        )
        tickets, equity_curve = replay.tickets, replay.equity_curve
        available, committed, reserve, initial = (
            replay.available_cents, replay.committed_cents, replay.protected_reserve_cents, replay.initial_capital_cents,
        )
        config_method_family, config_is_stress_test, config_id = "optimal_fraction", False, None
        config_params = {"fraction": optimal_analysis["fraction"] or 0.0}
    else:
        config = resolve_method_config(db, method)
        config_method_family, config_is_stress_test, config_id = config.method, config.is_stress_test, config.id
        config_params = config.params

        if mode == "prospective":
            ledger = db.query(CapitalLabLedger).filter_by(
                mode="prospective", bankroll_mode=bankroll_mode, strategy=strategy, band=band,
                market_scope=market_scope, method_config_id=config.id, scope_key="",
            ).one_or_none()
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
                bankroll_mode=bankroll_mode,
            )
            tickets, equity_curve = replay.tickets, replay.equity_curve
            available, committed, reserve, initial = (
                replay.available_cents, replay.committed_cents, replay.protected_reserve_cents, replay.initial_capital_cents,
            )

    if view == "export":
        page = capital_lab_history(tickets, search=history_search, status=history_status, sort=history_sort,
                                   direction=history_direction, page=1, page_size=10**9, export=True)
        return capital_lab_history_csv(page["rows"])

    payload = {
        "mode": mode, "bankroll_mode": bankroll_mode, "strategy": strategy, "method": method, "band": band,
        "market_scope": market_scope, "method_family": config_method_family, "is_stress_test": config_is_stress_test,
        "summary": summarize(tickets, equity_curve, initial, available, committed, reserve),
        # El historial completo (spec 13) se muestra siempre, en cualquier
        # pestaña -- no solo en "Simulador" -- igual que la disposicion de
        # escritorio del spec 14 lo trata como un panel permanente.
        "history": capital_lab_history(tickets, search=history_search, status=history_status, sort=history_sort,
                                       direction=history_direction, page=history_page, page_size=history_size),
    }
    from sqlalchemy.orm import joinedload

    table_rows = payload["history"]["rows"]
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
    payload["custom_methods"] = sorted({item.name for item in db.query(CapitalMethodConfig.name).filter(
        CapitalMethodConfig.is_reference.is_(False), CapitalMethodConfig.retired_at.is_(None))})
    if optimal_analysis is not None:
        payload["optimal_capitalization"] = optimal_analysis
    if view in ("simulator", "evolution"):
        if mode == "historical":
            payload["chart_curve"] = replay.accounting_curve
        else:
            by_timestamp = defaultdict(list)
            for ticket in tickets:
                if ticket["settled_at"]:
                    by_timestamp[ticket["settled_at"]].append(ticket)
            equity = initial
            payload["chart_curve"] = []
            for timestamp, batch in sorted(by_timestamp.items()):
                before = equity
                equity += sum(ticket["profit_cents"] for ticket in batch)
                payload["chart_curve"].append({"at": timestamp, "kind": "settlement",
                    "equity_cents": equity, "before_cents": before,
                    "match": batch[0]["match"] if len(batch) == 1 else None, "count": len(batch)})
        payload["chart_clock"] = "hypothetical_kickoff" if mode == "historical" else "ledger_settlement"
        if view == "evolution":
            payload["equity_curve"] = equity_curve
    elif view == "comparison":
        others = (list(strategy_shadow.WEIGHTS) if compare_by == "strategy" else
                  [s["name"] for s in REFERENCE_METHOD_SEEDS] + [OPTIMAL_RETROSPECTIVE_METHOD_NAME])
        rows = []
        for other in others:
            other_strategy = strategy if compare_by != "strategy" else other
            other_method = other if compare_by != "strategy" else method
            if other_method == OPTIMAL_RETROSPECTIVE_METHOD_NAME:
                # La fraccion optima depende de la estrategia/filtros concretos
                # -- siempre se recalcula por fila, nunca se reutiliza una
                # config estatica (no la hay para este metodo).
                if mode == "prospective":
                    row_summary = summarize([], [], initial_capital_cents, initial_capital_cents, 0, 0)
                else:
                    other_replay, _ = compute_optimal_capitalization(
                        db, strategy=other_strategy, band=band, market_scope=market_scope, scope=scope,
                        competition=competition, period=period, round_number=round_number, cohort=cohort,
                        date_from=date_from, date_to=date_to, initial_capital_cents=initial_capital_cents,
                        bankroll_mode=bankroll_mode,
                    )
                    row_summary = other_replay.summary()
                rows.append({"strategy": other_strategy, "method": other_method, **row_summary})
                continue
            other_config = resolve_method_config(db, other_method)
            if mode == "prospective":
                other_ledger = db.query(CapitalLabLedger).filter_by(
                    mode="prospective", bankroll_mode=bankroll_mode, strategy=other_strategy, band=band,
                    market_scope=market_scope, method_config_id=other_config.id, scope_key="",
                ).one_or_none()
                other_tickets = _tickets_from_ledger(db, other_ledger) if other_ledger else []
                other_curve = _equity_curve_from_tickets(other_tickets)
                row_summary = summarize(
                    other_tickets, other_curve,
                    other_ledger.initial_capital_cents if other_ledger else initial_capital_cents,
                    other_ledger.available_cents if other_ledger else initial_capital_cents,
                    other_ledger.committed_cents if other_ledger else 0,
                    other_ledger.protected_reserve_cents if other_ledger else 0,
                )
            else:
                other_replay = replay_historical(
                    db, strategy=other_strategy, method=other_config.method, params=other_config.params, band=band,
                    market_scope=market_scope, initial_capital_cents=initial_capital_cents, scope=scope,
                    competition=competition, period=period, round_number=round_number, cohort=cohort,
                    date_from=date_from, date_to=date_to, bankroll_mode=bankroll_mode,
                )
                row_summary = other_replay.summary()
            rows.append({"strategy": other_strategy, "method": other_method, **row_summary})
        payload["comparison"] = {
            "compare_by": compare_by or "method",
            "note": "Nunca se suman estrategias, metodos ni variantes de mercado entre si: pueden compartir "
                   "partidos y mercados. Cada fila es un experimento independiente.",
            "rows": rows,
        }
    elif view == "risk":
        payload["risk"] = risk_simulation(
            db, strategy=strategy, method=config_method_family, params=config_params, band=band,
            market_scope=market_scope, initial_capital_cents=initial_capital_cents, scope=scope, period=period,
            competition=competition, cohort=cohort, seed=seed, n_paths=n_paths,
        )
    elif view == "live":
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
