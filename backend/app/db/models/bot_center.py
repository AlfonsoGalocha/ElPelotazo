"""Centro de Bots: compone el Laboratorio de Estrategias (seleccion, via
`strategy_shadow.capture_strategy_due`/`StrategyCapture`) y el Laboratorio de
Capital (dimensionamiento, via `capital_methods.METHOD_SIZERS`/
`build_stake_decision`) mediante interfaces compartidas -- nunca reimplementa
ninguno de los dos. Ocho tablas:

- `BotConfig`: version inmutable y versionada de la configuracion de un bot
  (mismo patron que `CapitalMethodConfig` -- append-only, `superseded_at` es
  la UNICA columna que la aplicacion escribe tras la creacion).
- `Bot`: fila mutable de ciclo de vida (estado, puntero a la version activa).
  Nunca duplica columnas de `BotConfig` -- siempre se lee a traves de
  `current_config_id`.
- `BotLedger`: UNICO estado de capital mutable, 1:1 con `Bot` (a diferencia
  de `CapitalLabLedger`, que es compartido por combinacion estrategia/banda/
  metodo, un bot nunca comparte capital con otro aunque tengan la misma
  configuracion).
- `BotCenterDecision`: una decision congelada por bot+partido+mercado
  (append-only -- nombre distinto de la `BotDecision` legada en
  `publication.py` para no colisionar). Incluye todo lo que la Arena necesita:
  cuotas+antigueedad, version de estrategia, alternativas, abstencion+motivo,
  configuracion de capital congelada.
- `BotSettlement`: liquidacion 1:1 por decision, SIEMPRE un INSERT (mismo
  patron que `CapitalLabSettlement`).
- `BotMilestoneReport`: informe congelado a 50/100/200/500/1000 selecciones
  liquidadas -- `validated` siempre `False`, nunca recalculado retroactivamente.
- `SupervisorReport`: serie temporal append-only de analisis estadistico
  clasico (sin LLM) sobre todos los bots.
- `EvolutionProposal`: propuesta de variante experimental (un solo parametro
  por propuesta), con aprobacion manual obligatoria.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.database import Base

BOT_FAMILIES = ("static", "adaptive", "competitive")
BOT_STATUSES = ("draft", "active", "paused", "archived")
COMPETITION_SCOPES = ("main", "experimental", "all", "individual")
EVOLUTION_STATUSES = ("proposed", "approved", "rejected", "superseded")


class BotConfig(Base):
    """Version inmutable de la configuracion de un bot.

    Un cambio sustancial SIEMPRE crea una fila nueva con `version`
    incrementada -- nunca se actualiza una version existente (salvo
    `superseded_at`, al crear la siguiente). `strategy` nunca cambia entre
    versiones del mismo bot (exigido en la capa de servicio): cambiar de
    estrategia es, por definicion, un bot distinto (duplicar/evolucionar).
    """

    __tablename__ = "bot_configs"
    __table_args__ = (
        UniqueConstraint("bot_id", "version", name="uq_bot_config_identity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    family: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    band: Mapped[str] = mapped_column(String(16), nullable=False)
    capital_method: Mapped[str] = mapped_column(String(32), nullable=False)
    capital_method_params: Mapped[dict] = mapped_column(JSON, nullable=False)
    initial_capital_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    competition_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="main")
    # Solo relevante cuando `competition_scope="individual"`.
    competition_codes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    market_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    allowed_markets: Mapped[list | None] = mapped_column(JSON, nullable=True)
    decision_timestamp_offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exposure_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    experimental_group: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Solo para `family="adaptive"` -- ver `bot_center_engine.py`/Fase 5.
    adaptive_policy: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    adjustment_log: Mapped[list | None] = mapped_column(JSON, nullable=True)
    parent_bot_id: Mapped[int | None] = mapped_column(ForeignKey("bots.id"), nullable=True)
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Obligatorio (validado en la capa de servicio) cuando `version > 1`.
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    supervisor_report_id: Mapped[int | None] = mapped_column(ForeignKey("supervisor_reports.id"), nullable=True)
    # UNICA columna mutable: se fija al crear la siguiente version del mismo bot.
    superseded_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class Bot(Base):
    """Fila mutable de ciclo de vida de un bot.

    Identidad estable usada por el ledger, las decisiones, la Arena y el
    linaje evolutivo (`parent_bot_id`). Nunca almacena nombre/familia/
    estrategia -- siempre se leen a traves de `current_config_id`.
    """

    __tablename__ = "bots"

    id: Mapped[int] = mapped_column(primary_key=True)
    # `use_alter`: rompe el ciclo de FK con `bot_configs.bot_id` para que
    # `create_all`/`drop_all` puedan ordenar las tablas (ver advertencia de
    # SQLAlchemy sin esto) -- coherente con el orden real de creacion en
    # `bot_center_engine.py` (el `Bot` existe antes que su primera version).
    current_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("bot_configs.id", use_alter=True, name="fk_bots_current_config_id"), nullable=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    status_changed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    archived_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class BotLedger(Base):
    """Estado de capital mutable de un bot -- 1:1, nunca compartido.

    A diferencia de `CapitalLabLedger` (una fila por combinacion estrategia/
    banda/metodo/scope, compartida por TODOS los consumidores de esa
    combinacion), cada bot tiene su propio ledger incluso si otro bot usa
    exactamente la misma configuracion -- la banca virtual es siempre
    independiente (spec 2: "cada bot debe disponer de una banca virtual
    independiente").
    """

    __tablename__ = "bot_ledgers"
    __table_args__ = (
        UniqueConstraint("bot_id", name="uq_bot_ledger_one_per_bot"),
        CheckConstraint("available_cents >= 0", name="ck_bot_ledger_available_nonneg"),
        CheckConstraint("committed_cents >= 0", name="ck_bot_ledger_committed_nonneg"),
        CheckConstraint(
            "available_cents + committed_cents + protected_reserve_cents "
            "<= initial_capital_cents + realized_profit_cents",
            name="ck_bot_ledger_conservation",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    initial_capital_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    protected_reserve_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    committed_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    realized_profit_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    realized_loss_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    peak_equity_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class BotCenterDecision(Base):
    """Una decision de un bot sobre un partido+mercado, congelada antes del
    partido (append-only -- nunca columnas de liquidacion, ver `BotSettlement`).

    `bot_config_id` fija la version exacta activa en el momento de decidir:
    aunque el bot evolucione despues, esta fila nunca reinterpreta su propia
    configuracion (sin ediciones retroactivas, spec 2).
    """

    __tablename__ = "bot_center_decisions"
    __table_args__ = (
        UniqueConstraint("bot_id", "match_id", "market", name="uq_bot_center_decision_once_per_bot_market"),
        CheckConstraint("decision_at < kickoff_utc", name="ck_bot_center_decision_pre_kickoff"),
        CheckConstraint("stake_cents >= 0", name="ck_bot_center_decision_stake_nonneg"),
        Index("ix_bot_center_decision_bot", "bot_id", "decision_at"),
        Index("ix_bot_center_decision_match", "match_id"),
        Index("ix_bot_center_decision_kickoff", "kickoff_utc", "match_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    bot_config_id: Mapped[int] = mapped_column(ForeignKey("bot_configs.id"), nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    strategy_capture_match_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_captures.match_id"))
    prematch_observed_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    prematch_version: Mapped[str | None] = mapped_column(String(40))
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    strategy_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    band: Mapped[str] = mapped_column(String(16), nullable=False)
    market_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    decision_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    kickoff_utc: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    odds_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    odds_bookmaker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    odds_age_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    # `None` solo cuando la estrategia no eligio mercado -- nunca para una
    # abstencion de CAPITAL/elegibilidad sobre un candidato real.
    market: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Otras combinaciones estrategia:banda ya presentes en el mismo
    # `StrategyCapture.payload["decisions"]` -- ver limitacion documentada en
    # `bot_center_engine.py` (nunca sub-candidatos dentro de una estrategia).
    predictions_available: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    alternatives_discarded: Mapped[list | None] = mapped_column(JSON, nullable=True)
    capital_available_before_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_committed_before_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    stake_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # "selected" | "abstained"
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    abstention_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    capital_config_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    exposure_available_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sequence_label: Mapped[str] = mapped_column(String(32), nullable=False, default="real_time")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class BotSettlement(Base):
    """Liquidacion de una `BotCenterDecision`, append-only real.

    PK = `decision_id`: una segunda liquidacion es un INSERT con
    `on_conflict_do_nothing`, nunca un UPDATE -- idempotente por
    construccion frente a reinicios del scheduler.
    """

    __tablename__ = "bot_settlements"

    decision_id: Mapped[int] = mapped_column(ForeignKey("bot_center_decisions.id"), primary_key=True)
    settled_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # won | lost | void
    profit_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_available_after_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_committed_after_cents: Mapped[int] = mapped_column(Integer, nullable=False)


class BotMilestoneReport(Base):
    """Informe congelado a 50/100/200/500/1000 selecciones liquidadas.

    `validated` es SIEMPRE `False` en el payload: un hito no implica
    validacion (spec 8) -- es un punto de control, nunca recalculado
    retroactivamente con datos posteriores.
    """

    __tablename__ = "bot_milestone_reports"
    __table_args__ = (
        UniqueConstraint("bot_id", "milestone", name="uq_bot_milestone_once_per_bot"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    milestone: Mapped[int] = mapped_column(Integer, nullable=False)
    reached_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    settled_count_at_milestone: Mapped[int] = mapped_column(Integer, nullable=False)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)


PERIODS = ("daily", "weekly", "monthly", "cumulative")


class BotArenaSnapshot(Base):
    """Fila materializada por bot+periodo para la Arena (Fase 3).

    Nunca se calcula en la peticion HTTP (seccion 9: "no recalcular todo el
    historico ante cada visita") -- un job periodico
    (`bot_center_arena.refresh_arena_snapshots`) la recalcula solo sobre
    decisiones YA LIQUIDADAS (nunca lee partidos futuros) y hace UPSERT
    aqui. PK compuesta porque es una vista recalculable, no un historico
    append-only como `BotSettlement`.

    Las metricas de riesgo de toda la trayectoria (drawdown, estabilidad,
    rentabilidad ajustada al riesgo, probabilidad simulada de perdidas) solo
    tienen sentido sobre el historico completo -- se guardan unicamente en
    la fila `period="cumulative"`; en `daily`/`weekly`/`monthly` quedan
    `NULL` a proposito (nunca un numero inventado para rellenar la celda).
    `settled_count` siempre esta presente en toda fila (spec 3: "mostrar
    siempre el tamano de muestra").
    """

    __tablename__ = "bot_arena_snapshots"
    __table_args__ = (
        UniqueConstraint("bot_id", "period", "period_start", name="uq_bot_arena_snapshot_identity"),
        Index("ix_bot_arena_snapshot_period", "period", "period_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    period: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    settled_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_profit_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    final_capital_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    roi: Mapped[float | None] = mapped_column(Float, nullable=True)
    hit_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stability: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_adjusted_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    simulated_loss_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    consistency: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Huella determinista del conjunto (match_id, market) seleccionado --
    # identifica bots con selecciones practicamente identicas (spec 4).
    selection_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    quality: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class BotStatusEvent(Base):
    """Existing states retain their last known timestamp; new transitions are recorded by PostgreSQL."""

    __tablename__ = "bot_status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    changed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class SupervisorReport(Base):
    """Serie temporal append-only de analisis estadistico clasico (sin LLM).

    Cada ejecucion del supervisor es una observacion nueva -- nunca se
    deduplica ni se sobrescribe, para que el historial de alertas/analisis
    sea trazable en el tiempo.
    """

    __tablename__ = "supervisor_reports"
    __table_args__ = (
        Index("ix_supervisor_report_run_at", "run_at"),
        Index("ix_supervisor_report_scope_type", "scope", "report_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    # "global" | "experimental_group:<nombre>" | "bot:<id>".
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class EvolutionProposal(Base):
    """Propuesta de variante experimental de un bot existente.

    Un unico parametro por propuesta (nunca combinatoria), aprobacion manual
    obligatoria (`status` nunca pasa a `approved` por si solo), y tope de
    propuestas abiertas aplicado en la capa de servicio
    (`bot_center_evolution.py`, Fase 5).
    """

    __tablename__ = "evolution_proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id"), nullable=False)
    proposed_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    parameter_diff: Mapped[dict] = mapped_column(JSON, nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    data_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    supervisor_report_id: Mapped[int | None] = mapped_column(ForeignKey("supervisor_reports.id"), nullable=True)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    child_bot_id: Mapped[int | None] = mapped_column(ForeignKey("bots.id"), nullable=True)


class ChampionRecord(Base):
    """Fase 5: historial append-only de evaluaciones Campeon-Aspirante.

    Una fila POR CATEGORIA (`f"{strategy}:{band}:{market_scope}"`) en CADA
    ejecucion de `bot_center_champion.run_champion_evaluation` -- incluso
    cuando no hay cambio (`status="unchanged"`): el encargo pide conservar
    "fechas de evaluacion", no solo los cambios de campeon. Nunca se
    sustituye un campeon por un resultado aislado: la logica de servicio
    exige que un aspirante sostenga su estado del Supervisor durante un
    minimo de dias antes de poder coronarse (`CHALLENGE_MIN_DAYS`).
    `considered_challengers` guarda, para cada aspirante evaluado y no
    coronado en esa pasada, su estado/metricas/motivo de descarte -- cubre
    "aspirantes" y "motivos de descarte" del encargo sin una tabla aparte.
    """

    __tablename__ = "champion_records"
    __table_args__ = (
        Index("ix_champion_record_category_decided_at", "category", "decided_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(160), nullable=False)
    decided_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    # `None` cuando la categoria queda sin campeon (vacante tras un
    # deterioro sin aspirante elegible), nunca un placeholder inventado.
    bot_id: Mapped[int | None] = mapped_column(ForeignKey("bots.id"), nullable=True)
    previous_champion_bot_id: Mapped[int | None] = mapped_column(ForeignKey("bots.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # crowned | vacated | unchanged
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    considered_challengers: Mapped[list] = mapped_column(JSON, nullable=False)
    evaluation_window_start: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    evaluation_window_end: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
