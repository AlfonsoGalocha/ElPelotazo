"""Centro de Bots: motor de ejecucion compartido + constructor.

Principio rector, igual que `capital_lab.py`: este modulo NUNCA genera
selecciones nuevas ni reinterpreta las 8 estrategias/6 bandas existentes
(`strategy_shadow.WEIGHTS`/`BANDS`) -- solo lee las decisiones YA congeladas
en `StrategyCapture.payload["decisions"]`. Tampoco reimplementa el
dimensionamiento de capital: llama siempre a
`capital_methods.build_stake_decision` (el mismo punto unico que usa
`capital_lab.py`). Reglas de exposicion (`BotConfig.exposure_rules`) son un
filtro ADITIVO aplicado despues de ese dimensionamiento -- nunca alteran la
formula del metodo elegido.

Cada bot tiene su propio `BotLedger` (nunca comparte capital con otro bot,
aunque tengan identica configuracion -- a diferencia de `CapitalLabLedger`,
que es compartido por combinacion). Liquida siempre con la misma funcion de
verdad que el resto del sistema (`publication_service.selection_outcome`) y
nunca usa el kickoff como instante de liquidacion -- solo `Match.status`.

Limitacion documentada (spec 4, "alternativas descartadas"): se registran las
otras combinaciones estrategia:banda ya presentes en el mismo
`StrategyCapture.payload["decisions"]` para ese partido -- disponibles hoy
sin tocar `strategy_shadow.py` -- nunca sub-candidatos de cuota/casa dentro
de una misma estrategia (eso exigiria modificar el Laboratorio de
Estrategias, prohibido).
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from sqlalchemy import and_, func, literal, or_, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import joinedload, load_only

from backend.app.db.models.bot_center import Bot, BotCenterDecision, BotConfig, BotLedger, BotSettlement
from backend.app.db.models.matches import Match, MatchOdds
from backend.app.db.models.publication import PrematchEvent, StrategyCapture
from backend.app.normalization.competitions import competition_scope_codes
from backend.app.prediction.eligibility import observed_corner_total
from backend.app.services import prematch, strategy_shadow
from backend.app.services.capital_lab import _kelly_inputs, _market_scope_matches
from backend.app.services import adaptive_capital as cai
from backend.app.services.capital_methods import LedgerState, METHOD_SIZERS, StakeDecision, build_stake_decision
from backend.app.services.publication_service import selection_outcome

# Elegidos para no colisionar con los locks ya en uso (confirmado en codigo):
# bot legado `39178024`, Laboratorio de Capital `391780241`/`391780242`.
BOT_CENTER_CAPTURE_LOCK_ID = 391780300
BOT_CENTER_SUPERVISOR_LOCK_ID = 391780302

MARKET_SCOPES = ("all", "no_corners", "corners_only")


def _insert(db):
    return pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert


def _now(now=None):
    return now or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _observed_corners(db, match):
    from sqlalchemy import select

    corners = db.execute(select(observed_corner_total()).select_from(Match).where(Match.id == match.id)).scalar()
    if corners is None and match.statistics and match.statistics.home_corners is not None \
            and match.statistics.away_corners is not None:
        corners = match.statistics.home_corners + match.statistics.away_corners
    return corners


# ---------------------------------------------------------------------------
# Constructor de bots (spec 2): alta, versionado, ciclo de vida.
# ---------------------------------------------------------------------------

MUTABLE_ON_NEW_VERSION = {
    "name", "description", "capital_method", "capital_method_params", "band", "market_scope", "allowed_markets",
    "decision_timestamp_offset_minutes", "exposure_rules", "experimental_group", "adaptive_policy",
}


class BotCenterError(ValueError):
    """Error de validacion de negocio (nunca una excepcion generica) --
    la capa de API la traduce a 422."""


def _validate_config_fields(*, strategy, band, capital_method, capital_method_params, competition_scope,
                            competition_codes, market_scope, capital_frozen_config_id=None):
    if strategy not in strategy_shadow.WEIGHTS:
        raise BotCenterError(f"estrategia desconocida: {strategy}")
    if band not in strategy_shadow.BANDS:
        raise BotCenterError(f"banda desconocida: {band} (solo las 6 bandas del Laboratorio de Estrategias)")
    if capital_method not in METHOD_SIZERS and capital_method != "cai":
        raise BotCenterError(f"metodo de capital desconocido: {capital_method}")
    if capital_method == "cai":
        try:
            cai.profile_index(capital_method_params)
            cai.engine_version(capital_method_params)
        except ValueError as exc:
            raise BotCenterError(str(exc)) from exc
    if capital_method == "optimal_fraction" and not capital_frozen_config_id:
        # Regla dura (spec 5/11.B del Laboratorio de Capital): la "Capitalizacion
        # Matematica Optimizada" solo es segura en vivo si viene de una
        # `CapitalMethodConfig` YA CONGELADA -- nunca el recalculo retrospectivo.
        raise BotCenterError(
            "optimal_fraction solo puede usarse referenciando una configuracion ya congelada "
            "(freeze_optimal_capitalization) -- nunca el recalculo en vivo")
    if competition_scope not in ("main", "experimental", "all", "individual"):
        raise BotCenterError(f"ambito de competicion desconocido: {competition_scope}")
    if competition_scope == "individual" and not competition_codes:
        raise BotCenterError("competition_scope='individual' exige al menos un codigo de competicion")
    if market_scope not in MARKET_SCOPES and not isinstance(market_scope, str):
        raise BotCenterError(f"ambito de mercado desconocido: {market_scope}")


def create_bot(db, *, name, description=None, family, strategy, band, capital_method, capital_method_params,
               initial_capital_cents, competition_scope="main", competition_codes=None, market_scope="all",
               allowed_markets=None, decision_timestamp_offset_minutes=0, exposure_rules=None,
               experimental_group=None, adaptive_policy=None, parent_bot_id=None, generation=0, created_by=None,
               now=None):
    """Crea un bot nuevo (identidad estable) con su primera version de
    configuracion y su propia banca -- nunca comparte ledger con otro bot."""
    if family not in ("static", "adaptive", "competitive"):
        raise BotCenterError(f"familia desconocida: {family}")
    _validate_config_fields(
        strategy=strategy, band=band, capital_method=capital_method, capital_method_params=capital_method_params,
        competition_scope=competition_scope, competition_codes=competition_codes, market_scope=market_scope,
    )
    protocol = (adaptive_policy or {}).get("temporal_protocol", "original_5h")
    if protocol not in prematch.PROTOCOLS[:3]:
        raise BotCenterError("Protocolo temporal no ejecutable")
    if protocol != "original_5h" and (
        (adaptive_policy or {}).get("temporal_version") != prematch.policy()["version"]
        or decision_timestamp_offset_minutes != 0
        or market_scope not in MARKET_SCOPES
    ):
        raise BotCenterError("El protocolo necesita una versión activa, una cohorte y un corte sin desplazamiento")
    now = _now(now)
    bot = Bot(current_config_id=None, status="draft", status_changed_at=now, created_at=now)
    db.add(bot)
    db.flush()
    config = BotConfig(
        bot_id=bot.id, version=1, name=name, description=description, family=family, strategy=strategy, band=band,
        capital_method=capital_method, capital_method_params=capital_method_params,
        initial_capital_cents=initial_capital_cents, competition_scope=competition_scope,
        competition_codes=competition_codes, market_scope=market_scope, allowed_markets=allowed_markets,
        decision_timestamp_offset_minutes=decision_timestamp_offset_minutes, exposure_rules=exposure_rules,
        experimental_group=experimental_group, adaptive_policy=adaptive_policy, parent_bot_id=parent_bot_id,
        generation=generation, created_at=now, created_by=created_by, change_reason=None,
    )
    db.add(config)
    db.flush()
    bot.current_config_id = config.id
    ledger = BotLedger(
        bot_id=bot.id, initial_capital_cents=initial_capital_cents, protected_reserve_cents=0,
        available_cents=initial_capital_cents, committed_cents=0, realized_profit_cents=0, realized_loss_cents=0,
        peak_equity_cents=initial_capital_cents, created_at=now, updated_at=now,
    )
    db.add(ledger)
    db.flush()
    return bot, config, ledger


def create_bot_version(db, bot_id, *, change_reason, created_by=None, now=None, **changes):
    """Crea una nueva version de un bot EXISTENTE -- nunca muta la version
    anterior (solo le fija `superseded_at`). `strategy` nunca puede cambiar
    aqui (identidad del bot); cambiar de estrategia exige duplicar/
    evolucionar (ver `duplicate_bot`)."""
    if "strategy" in changes:
        raise BotCenterError("no se puede cambiar 'strategy' con una nueva version -- duplicar o evolucionar")
    unknown = set(changes) - MUTABLE_ON_NEW_VERSION
    if unknown:
        raise BotCenterError(f"campos no versionables: {sorted(unknown)}")
    if not change_reason:
        raise BotCenterError("change_reason es obligatorio al crear una nueva version")
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise BotCenterError(f"bot {bot_id} no existe")
    current = db.get(BotConfig, bot.current_config_id)
    now = _now(now)
    fields = dict(
        bot_id=bot.id, version=current.version + 1, name=current.name, description=current.description,
        family=current.family, strategy=current.strategy, band=current.band, capital_method=current.capital_method,
        capital_method_params=current.capital_method_params, initial_capital_cents=current.initial_capital_cents,
        competition_scope=current.competition_scope, competition_codes=current.competition_codes,
        market_scope=current.market_scope, allowed_markets=current.allowed_markets,
        decision_timestamp_offset_minutes=current.decision_timestamp_offset_minutes,
        exposure_rules=current.exposure_rules, experimental_group=current.experimental_group,
        adaptive_policy=current.adaptive_policy, parent_bot_id=current.parent_bot_id, generation=current.generation,
        created_at=now, created_by=created_by, change_reason=change_reason,
    )
    fields.update(changes)
    old_temporal = {key: (current.adaptive_policy or {}).get(key) for key in ("temporal_protocol", "temporal_version")}
    new_temporal = {key: (fields["adaptive_policy"] or {}).get(key) for key in old_temporal}
    if old_temporal != new_temporal or (
        temporal_protocol(current) != "original_5h" and
        (fields["decision_timestamp_offset_minutes"] != 0 or fields["market_scope"] not in MARKET_SCOPES)
    ):
        raise BotCenterError("El protocolo temporal y su versión pertenecen a la identidad del experimento")
    _validate_config_fields(
        strategy=fields["strategy"], band=fields["band"], capital_method=fields["capital_method"],
        capital_method_params=fields["capital_method_params"], competition_scope=fields["competition_scope"],
        competition_codes=fields["competition_codes"], market_scope=fields["market_scope"],
    )
    new_config = BotConfig(**fields)
    db.add(new_config)
    db.flush()
    current.superseded_at = now
    bot.current_config_id = new_config.id
    db.flush()
    return bot, new_config


def duplicate_bot(db, bot_id, *, name=None, initial_capital_cents=None, carry_lineage=False, overrides=None,
                  now=None):
    """Nuevo `Bot` independiente (identidad, banca y muestra desde cero) a
    partir de la configuracion actual de otro bot -- usado tanto por
    "duplicar" (spec 2) como por la aprobacion de una evolucion (spec 7).

    `overrides` (Fase 5, `bot_center_evolution.approve_evolution_proposal`):
    parcheo superficial de UN solo campo de nivel superior (p.ej.
    `capital_method`+`capital_method_params`, o `exposure_rules`) -- nunca
    muta la configuracion copiada del PADRE, solo los valores que recibe el
    `create_bot(...)` del HIJO nuevo."""
    source = db.get(Bot, bot_id)
    if source is None:
        raise BotCenterError(f"bot {bot_id} no existe")
    current = db.get(BotConfig, source.current_config_id)
    fields = dict(
        name=name or f"{current.name} (copia)", description=current.description, family=current.family,
        strategy=current.strategy, band=current.band, capital_method=current.capital_method,
        capital_method_params=current.capital_method_params,
        initial_capital_cents=initial_capital_cents if initial_capital_cents is not None else current.initial_capital_cents,
        competition_scope=current.competition_scope, competition_codes=current.competition_codes,
        market_scope=current.market_scope, allowed_markets=current.allowed_markets,
        decision_timestamp_offset_minutes=current.decision_timestamp_offset_minutes,
        exposure_rules=current.exposure_rules, experimental_group=current.experimental_group,
        adaptive_policy=current.adaptive_policy, parent_bot_id=(bot_id if carry_lineage else None),
        generation=(current.generation + 1 if carry_lineage else 0),
    )
    fields.update(overrides or {})
    return create_bot(
        db, now=now, **fields,
    )


_TRANSITIONS = {
    "draft": {"active"},
    "active": {"paused", "archived"},
    "paused": {"active", "archived"},
    "archived": set(),
}


def _transition(db, bot_id, target, *, now=None):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise BotCenterError(f"bot {bot_id} no existe")
    if target not in _TRANSITIONS.get(bot.status, set()):
        raise BotCenterError(f"transicion invalida: {bot.status} -> {target}")
    now = _now(now)
    bot.status, bot.status_changed_at = target, now
    if target == "archived":
        bot.archived_at = now
    db.flush()
    return bot


def start_bot(db, bot_id, *, now=None):
    return _transition(db, bot_id, "active", now=now)


def pause_bot(db, bot_id, *, now=None):
    """Pausar bloquea NUEVAS decisiones (filtro `status == "active"` en
    `capture_bot_center_due`) pero nunca impide liquidar las ya pendientes
    (`settle_bot_center_due` no filtra por estado)."""
    return _transition(db, bot_id, "paused", now=now)


def resume_bot(db, bot_id, *, now=None):
    return _transition(db, bot_id, "active", now=now)


def archive_bot(db, bot_id, *, now=None):
    bot = db.get(Bot, bot_id)
    if bot is None:
        raise BotCenterError(f"bot {bot_id} no existe")
    now = _now(now)
    bot.status, bot.status_changed_at, bot.archived_at = "archived", now, now
    db.flush()
    return bot


# ---------------------------------------------------------------------------
# Elegibilidad (spec 2): competicion, mercado, corners -- lecturas sobre la
# decision YA elegida por la estrategia, nunca una eleccion alternativa.
# ---------------------------------------------------------------------------

def _competition_eligible(config, match):
    if config.competition_scope == "individual":
        return match.competition.code in set(config.competition_codes or [])
    return match.competition.code in competition_scope_codes(config.competition_scope)


def _market_eligible(config, market):
    if market is None:
        return True
    if not _market_scope_matches(market, config.market_scope):
        return False
    if config.allowed_markets and market not in config.allowed_markets:
        return False
    return True


def _other_decisions(decisions, own_key):
    """Spec 4 "alternativas descartadas", con la limitacion documentada en el
    docstring del modulo: otras combinaciones estrategia:banda ya presentes
    en la misma captura, nunca sub-candidatos nuevos."""
    out = []
    for key, decision in decisions.items():
        if key == own_key or not decision:
            continue
        out.append({"strategy_band": key, "market": decision.get("market"), "price": decision.get("price"),
                    "probability": decision.get("probability")})
    return out


def _floor_cents(value):
    return max(0, int(value))


def _apply_exposure_rules(outcome, rules, *, available_cents, pending_count, daily_stake_cents):
    if outcome.decision != "selected" or not rules:
        return outcome
    max_concurrent = rules.get("max_concurrent_tickets")
    if max_concurrent is not None and pending_count >= max_concurrent:
        return StakeDecision("abstained", 0, "regla_exposicion_superada")
    stake = outcome.stake_cents
    max_fraction = rules.get("max_stake_fraction_per_match")
    if max_fraction is not None:
        stake = min(stake, _floor_cents(max_fraction * available_cents))
    max_daily = rules.get("max_daily_stake_cents")
    if max_daily is not None:
        stake = min(stake, max(0, max_daily - daily_stake_cents))
    if stake <= 0:
        return StakeDecision("abstained", 0, "regla_exposicion_superada")
    if stake != outcome.stake_cents:
        return StakeDecision("selected", stake, f"{outcome.reason}_limitado_por_exposicion")
    return outcome


# ---------------------------------------------------------------------------
# Captura/liquidacion prospectiva (spec 9): mismo patron de idempotencia que
# `capital_lab.capture_capital_lab_due`/`settle_capital_lab_due` -- advisory
# lock + UNIQUE + on_conflict_do_nothing + with_for_update sobre el ledger.
# ---------------------------------------------------------------------------

def _locked_ledgers(db, bot_ids):
    if not bot_ids:
        return {}
    query = db.query(BotLedger).filter(BotLedger.bot_id.in_(bot_ids)).order_by(BotLedger.bot_id)
    if db.get_bind().dialect.name == "postgresql":
        query = query.with_for_update()
    return {ledger.bot_id: ledger for ledger in query}


def _flush_rows(db, model, fields, rows):
    if not rows:
        return
    statement = _insert(db)(model).values(rows).on_conflict_do_nothing(index_elements=fields)
    written = db.execute(statement.returning(literal(1))).all()
    if len(written) != len(rows):
        # The scheduler lock and prefilter should make conflicts impossible.
        # Roll back ledger accounting along with the decisions on external races.
        raise BotCenterError("Conflicto de escritura en un lote del Centro de Bots")
    rows.clear()


def temporal_protocol(config):
    return (config.adaptive_policy or {}).get("temporal_protocol", "original_5h")


def _temporal_bot_captures(db, active, cutoff):
    configurations = [(bot, config) for bot, config in active if temporal_protocol(config) != "original_5h"]
    if not configurations:
        return {}
    policy = prematch.policy()
    since = cutoff - dt.timedelta(minutes=policy["freshness_minutes"])
    events = db.query(PrematchEvent, Match).join(Match, Match.id == PrematchEvent.match_id).filter(
        PrematchEvent.version == policy["version"], PrematchEvent.observed_at.between(since, cutoff),
        PrematchEvent.scheduled_kickoff == Match.kickoff_utc,
        Match.kickoff_utc > cutoff, Match.status == "scheduled",
        PrematchEvent.kind.in_(("evaluation", "close")),
    ).options(joinedload(Match.competition)).order_by(PrematchEvent.observed_at, Match.id).all()
    live = set(db.scalars(db.query(MatchOdds.history_quote_id).filter(
        MatchOdds.match_id.in_({match.id for _, match in events}),
        MatchOdds.snapshot_type == "pre_match").statement)) if events else set()

    result = {}
    for bot, config in configurations:
        protocol = temporal_protocol(config)
        version = (config.adaptive_policy or {}).get("temporal_version")
        cohort = "only_corners" if config.market_scope == "corners_only" else config.market_scope
        if version != policy["version"] or cohort not in prematch.COHORTS:
            continue
        key = f"{config.strategy}:{config.band}"
        cutoff_start = max(config.created_at, bot.status_changed_at, since)
        matches = {}
        for event, match in events:
            if event.observed_at < cutoff_start or match.id in matches:
                continue
            if protocol == "early_12h" and event.kind == "evaluation":
                if cutoff >= prematch.bounds(match.kickoff_utc, policy)[1]:
                    continue
                pick = event.payload["states"].get(f"{key}:{cohort}", {}).get("initial")
                if not pick or pick["observed_at"] != event.payload["evaluated_at"]:
                    continue
            elif protocol == "dynamic_12h_3h30" and event.kind == "close":
                pick = event.payload["states"].get(f"{key}:{cohort}", {}).get("execution")
            else:
                continue
            if pick is None or pick["quote_id"] not in live:
                continue
            if cutoff - dt.datetime.fromisoformat(pick["origin_at"]) > dt.timedelta(minutes=policy["origin_minutes"]):
                continue
            matches[match.id] = (SimpleNamespace(captured_at=event.observed_at, temporal_event=event,
                                                payload={"decisions": {key: pick}}), match)
        result[bot.id] = list(matches.values())
    return result


def capture_bot_center_due(db, now=None):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": BOT_CENTER_CAPTURE_LOCK_ID})
    cutoff = _now(now)
    insert = _insert(db)

    if now is None:
        settle_bot_center_due(db, now=cutoff, adaptive_v2_only=True)
        cutoff = _now()

    active = (
        db.query(Bot, BotConfig).join(BotConfig, BotConfig.id == Bot.current_config_id)
        .filter(Bot.status == "active").order_by(Bot.id).all()
    )
    if not active:
        return 0

    due = (
        db.query(StrategyCapture, Match).join(Match, Match.id == StrategyCapture.match_id)
        .filter(StrategyCapture.captured_at <= cutoff, Match.kickoff_utc > cutoff, Match.status == "scheduled")
        .options(joinedload(Match.competition)).order_by(Match.kickoff_utc, Match.id).all()
    )
    temporal = _temporal_bot_captures(db, active, cutoff)
    active = [(bot, config) for bot, config in active
              if (temporal_protocol(config) == "original_5h" and due) or temporal.get(bot.id)]
    if not active:
        return 0
    all_fixture_ids = {match.id for _, match in due}
    all_fixture_ids.update(match.id for items in temporal.values() for _, match in items)
    ledgers = _locked_ledgers(db, [bot.id for bot, _ in active])
    already = set(db.query(BotCenterDecision.bot_id, BotCenterDecision.match_id, BotCenterDecision.market).filter(
        BotCenterDecision.match_id.in_(all_fixture_ids),
        BotCenterDecision.bot_id.in_(ledgers),
    ).all())

    already_temporal = {(bot_id, match_id) for bot_id, match_id, _ in already if bot_id in temporal}
    created = 0
    batched = db.get_bind().dialect.name == "postgresql"
    pending_writes = []
    alternatives = {}
    markets = {match.id: sorted({d["market"] for d in (capture.payload.get("decisions") or {}).values() if d})
               for capture, match in due}
    reliability_cache: dict = {}
    for bot, config in active:
        own_due = temporal.get(bot.id, due)
        if temporal_protocol(config) == "original_5h" and (config.adaptive_policy or {}).get("temporal_protocol"):
            activated_at = max(config.created_at, bot.status_changed_at)
            own_due = [(capture, match) for capture, match in own_due if capture.captured_at >= activated_at]
        is_temporal = bot.id in temporal
        ledger = ledgers[bot.id]

        rules = config.exposure_rules or {}
        pending_count = 0
        if rules.get("max_concurrent_tickets") is not None:
            pending_count = (
                db.query(BotCenterDecision)
                .outerjoin(BotSettlement, BotSettlement.decision_id == BotCenterDecision.id)
                .filter(BotCenterDecision.bot_id == bot.id, BotCenterDecision.decision == "selected",
                       BotSettlement.decision_id.is_(None))
                .count()
            )
        daily_stake_cents = 0
        if rules.get("max_daily_stake_cents") is not None:
            day_start = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
            daily_stake_cents = db.query(func.coalesce(func.sum(BotCenterDecision.stake_cents), 0)).filter(
                BotCenterDecision.bot_id == bot.id, BotCenterDecision.decision == "selected",
                BotCenterDecision.decision_at >= day_start,
            ).scalar() or 0

        adaptive = {}
        sizes = {}
        if config.capital_method == "cai":
            candidate_rows = []
            for capture, match in own_due:
                if is_temporal and (bot.id, match.id) in already_temporal:
                    continue
                candidate = (capture.payload.get("decisions") or {}).get(f"{config.strategy}:{config.band}")
                if not candidate or (bot.id, match.id, candidate["market"]) in already:
                    continue
                planned = capture.captured_at + dt.timedelta(minutes=config.decision_timestamp_offset_minutes)
                if (planned > cutoff or planned >= match.kickoff_utc or cutoff < config.created_at
                        or not _competition_eligible(config, match) or not _market_eligible(config, candidate["market"])):
                    continue
                candidate_rows.append(cai.opportunity(match.id, match.competition.code, match.kickoff_utc, candidate))
            if not candidate_rows:
                continue
            records = db.query(BotCenterDecision, BotSettlement, Match).outerjoin(
                BotSettlement, BotSettlement.decision_id == BotCenterDecision.id,
            ).join(Match, Match.id == BotCenterDecision.match_id).options(joinedload(Match.competition)).filter(
                BotCenterDecision.bot_id == bot.id, BotCenterDecision.decision == "selected",
            )
            records = records.all()
            v2 = cai.engine_version(config.capital_method_params) == 2
            if v2 and any(
                settlement and settlement.settled_at >= cutoff for _, settlement, _ in records
            ):
                continue
            pending, observations = cai.prospective_inputs([
                (cai.Opportunity(t.match_id, m.competition.code, t.market, t.kickoff_utc, t.probability, t.odds_price,
                                  ((t.capital_config_snapshot or {}).get("adaptive") or {}).get("uncertainty_width", .24)),
                 t.stake_cents, settlement.settled_at if settlement else None,
                 settlement.status if settlement else None, settlement.profit_cents if settlement else None)
                for t, settlement, m in records
            ], cutoff)
            if v2:
                matching = {(t.match_id, t.market) for t, _, _ in records
                            if (t.strategy, t.band) == (config.strategy, config.band)}
                observations = [row for row in observations
                                if (row.opportunity.match_id, row.opportunity.market) in matching]
            allowed_ids = {t.match_id for t in candidate_rows}
            if candidate_rows:
                sizes, adaptive = cai.allocate(config.capital_method_params, LedgerState(
                    ledger.available_cents, ledger.committed_cents, ledger.protected_reserve_cents,
                    ledger.realized_profit_cents, ledger.realized_loss_cents, ledger.peak_equity_cents,
                    initial_capital_cents=ledger.initial_capital_cents,
                ), candidate_rows, observations, pending, cutoff)

        for capture, match in own_due:
            if is_temporal and (bot.id, match.id) in already_temporal:
                continue
            decision_at = capture.captured_at + dt.timedelta(minutes=config.decision_timestamp_offset_minutes)
            if decision_at > cutoff or decision_at >= match.kickoff_utc:
                continue
            if is_temporal:
                decision_at = cutoff
            decisions = capture.payload.get("decisions") or {}
            own_key = f"{config.strategy}:{config.band}"
            decision = decisions.get(own_key)
            market = decision.get("market") if decision else None
            if (bot.id, match.id, market) in already:
                continue
            if config.capital_method == "cai":
                if match.id not in allowed_ids or (now is None and _now() >= match.kickoff_utc):
                    continue
                decision_at = cutoff

            ledger_state = LedgerState(
                available_cents=ledger.available_cents, committed_cents=ledger.committed_cents,
                protected_reserve_cents=ledger.protected_reserve_cents,
                realized_profit_cents=ledger.realized_profit_cents, realized_loss_cents=ledger.realized_loss_cents,
                peak_equity_cents=ledger.peak_equity_cents,
            )

            if decision is None:
                outcome = StakeDecision("abstained", 0, "estrategia_sin_candidato")
            elif not _competition_eligible(config, match):
                outcome = StakeDecision("abstained", 0, "fuera_de_competicion_permitida")
            elif not _market_eligible(config, market):
                outcome = StakeDecision("abstained", 0, "mercado_no_permitido")
            else:
                if config.capital_method == "cai":
                    stake = sizes[match.id]
                    outcome = StakeDecision("selected" if stake else "abstained", stake,
                                            "cai_asignacion" if stake else "cai_sin_ventaja_o_presupuesto")
                else:
                    prediction, reliability = (None, None)
                    if config.capital_method == "kelly":
                        prediction, reliability = _kelly_inputs(
                            db, decision, match.competition.code, decision_at, reliability_cache,
                        )
                    outcome = build_stake_decision(
                        config.capital_method, config.capital_method_params, ledger_state, decision,
                        prediction=prediction, reliability=reliability, decision_at=decision_at,
                    )
                outcome = _apply_exposure_rules(
                    outcome, rules, available_cents=ledger.available_cents, pending_count=pending_count,
                    daily_stake_cents=daily_stake_cents,
                )

            odds_age_minutes = None
            if decision and decision.get("fetched_at"):
                fetched_at = dt.datetime.fromisoformat(decision["fetched_at"])
                odds_age_minutes = (decision_at - fetched_at).total_seconds() / 60.0

            snapshot = config.capital_method_params
            if match.id in adaptive:
                details = adaptive[match.id]
                snapshot = {**snapshot, "adaptive": {
                    **details, "allocated_after_rules_cents": outcome.stake_cents,
                    "fraction_applied": outcome.stake_cents / max(1, details["equity_cents"]),
                }}
            temporal_event = capture.temporal_event if is_temporal else None
            if is_temporal:
                snapshot = {**snapshot, "temporal_protocol": temporal_protocol(config), "quote_id": decision["quote_id"]}
            alternative_key = match.id, own_key, temporal_protocol(config), config.market_scope if is_temporal else None
            if alternative_key not in alternatives:
                alternatives[alternative_key] = _other_decisions(decisions, own_key)
            values = dict(
                bot_id=bot.id, bot_config_id=config.id, match_id=match.id,
                strategy_capture_match_id=None if temporal_event else match.id,
                prematch_observed_at=temporal_event.observed_at if temporal_event else None,
                prematch_version=temporal_event.version if temporal_event else None,
                strategy=config.strategy, strategy_schema_version=strategy_shadow.SCHEMA_VERSION, band=config.band,
                market_scope=config.market_scope, decision_at=decision_at, kickoff_utc=match.kickoff_utc,
                odds_price=decision.get("price") if decision else None,
                odds_bookmaker=decision.get("bookmaker") if decision else None, odds_age_minutes=odds_age_minutes,
                probability=decision.get("probability") if decision else None, market=market,
                predictions_available={"markets_with_decision": [market] if is_temporal else markets[match.id]},
                alternatives_discarded=alternatives[alternative_key],
                capital_available_before_cents=ledger.available_cents,
                capital_committed_before_cents=ledger.committed_cents, stake_cents=outcome.stake_cents,
                decision=outcome.decision, reason=outcome.reason, abstention_detail=None,
                capital_config_snapshot=snapshot,
                exposure_available_cents=ledger.available_cents, sequence_label="real_time", created_at=cutoff,
            )
            if batched:
                pending_writes.append(values)
                if len(pending_writes) >= 100:
                    _flush_rows(db, BotCenterDecision, ["bot_id", "match_id", "market"], pending_writes)
            else:
                inserted = db.execute(insert(BotCenterDecision).values(values).on_conflict_do_nothing(
                    index_elements=["bot_id", "match_id", "market"],
                ).returning(BotCenterDecision.id)).scalar_one_or_none()
                if inserted is None:
                    continue

            if outcome.decision == "selected":
                ledger.available_cents -= outcome.stake_cents
                ledger.committed_cents += outcome.stake_cents
                ledger.updated_at = cutoff
                pending_count += 1
                daily_stake_cents += outcome.stake_cents
            already.add((bot.id, match.id, market))
            created += 1
    _flush_rows(db, BotCenterDecision, ["bot_id", "match_id", "market"], pending_writes)
    db.flush()
    return created


def settle_bot_center_due(db, now=None, *, adaptive_v2_only=False):
    """Liquidacion idempotente -- nunca filtra por el estado del bot (un bot
    pausado/archivado sigue liquidando lo pendiente, spec 2) y nunca usa el
    kickoff como instante de liquidacion, solo `Match.status`."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": BOT_CENTER_CAPTURE_LOCK_ID})
    cutoff = _now(now)
    already = db.query(BotSettlement.decision_id)
    due_query = (
        db.query(BotCenterDecision, Match).join(Match, Match.id == BotCenterDecision.match_id).options(
            load_only(BotCenterDecision.id, BotCenterDecision.bot_id, BotCenterDecision.capital_config_snapshot,
                      BotCenterDecision.kickoff_utc, BotCenterDecision.odds_price, BotCenterDecision.market,
                      BotCenterDecision.stake_cents),
        ).filter(~BotCenterDecision.id.in_(already), BotCenterDecision.decision == "selected",
               or_(Match.status.in_(("finished", "cancelled", "postponed")),
                   and_(BotCenterDecision.prematch_observed_at.is_not(None),
                        BotCenterDecision.kickoff_utc != Match.kickoff_utc)))
        .order_by(Match.kickoff_utc, Match.id)
    )
    if adaptive_v2_only:
        due_query = due_query.join(BotConfig, BotConfig.id == BotCenterDecision.bot_config_id).filter(
            BotConfig.capital_method == "cai", BotConfig.capital_method_params["engine_version"].as_integer() == 2,
        )
    due = due_query.all()
    ledgers = _locked_ledgers(db, {decision.bot_id for decision, _ in due})
    settled = 0
    corners = {}
    pending_writes = []
    for decision, match in due:
        snapshot = decision.capital_config_snapshot or {}
        temporal_void = snapshot.get("temporal_protocol") and (
            match.status == "postponed" or match.kickoff_utc != decision.kickoff_utc)
        if not temporal_void and (match.status == "postponed" or (snapshot.get("adaptive")
                                            and match.status == "finished" and cutoff <= decision.kickoff_utc)):
            continue
        if match.status == "cancelled" or temporal_void:
            status, profit = "void", 0
        else:
            if match.id not in corners:
                corners[match.id] = _observed_corners(db, match)
            result = selection_outcome(decision.market, match.home_goals, match.away_goals, corners[match.id])
            if result is None:
                continue
            status = "won" if result else "lost"
            audit = (decision.capital_config_snapshot or {}).get("adaptive") or {}
            profit = (cai.winning_profit(decision.stake_cents, decision.odds_price, audit.get("version", 1))
                      if status == "won" else -decision.stake_cents)
        ledger = ledgers[decision.bot_id]
        ledger.committed_cents -= decision.stake_cents
        ledger.available_cents += decision.stake_cents + profit
        if profit >= 0:
            ledger.realized_profit_cents += profit
        else:
            ledger.realized_loss_cents += -profit
        ledger.peak_equity_cents = max(
            ledger.peak_equity_cents, ledger.available_cents + ledger.committed_cents + ledger.protected_reserve_cents,
        )
        ledger.updated_at = cutoff
        pending_writes.append(dict(
            decision_id=decision.id, settled_at=cutoff, status=status, profit_cents=profit,
            capital_available_after_cents=ledger.available_cents, capital_committed_after_cents=ledger.committed_cents,
        ))
        if len(pending_writes) >= 200:
            _flush_rows(db, BotSettlement, ["decision_id"], pending_writes)
        settled += 1
    _flush_rows(db, BotSettlement, ["decision_id"], pending_writes)
    db.flush()
    return settled


# ---------------------------------------------------------------------------
# Semilla de los dos bots estaticos de control (spec 2/6, decision ya
# confirmada con el usuario): `original`/`corregida`, banda 1.35-1.50,
# `fixed` 10000 centimos -- leen `StrategyCapture` normal, nunca dependen de
# `FixedStrategyCapture`/el job `capture-fixed-strategy-bots`, que sigue
# corriendo en paralelo sin tocarse.
# ---------------------------------------------------------------------------

CONTROL_BOTS = (
    {"name": "Control estático — original (1.35-1.50)", "strategy": "original"},
    {"name": "Control estático — corregida (1.35-1.50)", "strategy": "corregida"},
)


def ensure_control_bots(db, now=None):
    """Idempotente (comprueba por nombre antes de crear) -- una llamada
    repetida en cada tick del scheduler nunca duplica los bots de control."""
    now = _now(now)
    created = []
    for seed in CONTROL_BOTS:
        exists = db.query(BotConfig).filter(BotConfig.name == seed["name"], BotConfig.version == 1).one_or_none()
        if exists is not None:
            continue
        bot, config, ledger = create_bot(
            db, name=seed["name"], description="Bot de control del Centro de Bots: misma estrategia y banda que "
                                                "los 'dos bots' fijos del Laboratorio de Estrategias, a stake fijo.",
            family="static", strategy=seed["strategy"], band=strategy_shadow.FIXED_BAND, capital_method="fixed",
            capital_method_params={"stake_cents": strategy_shadow.FIXED_STAKE_CENTS},
            initial_capital_cents=30_000, competition_scope="main", market_scope="all",
            experimental_group="control", created_by="seed", now=now,
        )
        start_bot(db, bot.id, now=now)
        created.append(bot)
    db.flush()
    return created
