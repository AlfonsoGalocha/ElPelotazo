"""Laboratorio de Capital: simulacion de gestion de banca virtual sobre las
selecciones ya congeladas del Laboratorio de Estrategias (`StrategyCapture`).

Este modulo nunca genera selecciones nuevas ni reinterpreta las 8
estrategias/6 bandas existentes (`strategy_shadow.WEIGHTS`/`BANDS`) -- solo
decide CUANTO capital virtual arriesgar sobre una decision ya tomada, y
contabiliza el resultado. Cuatro tablas:

- `CapitalMethodConfig`: configuracion versionada e inmutable de un metodo de
  gestion de capital (importe fijo, porcentaje, reinversion, reserva, Kelly).
- `CapitalLabLedger`: el UNICO estado mutable -- capital disponible/
  comprometido/reserva/beneficios de una combinacion (estrategia, banda,
  market_scope, metodo, modo de banca).
- `CapitalLabTicket`: una decision de capital congelada antes del partido
  (append-only -- nunca tiene columnas de liquidacion, ver mas abajo).
- `CapitalLabSettlement`: la liquidacion de un ticket, SIEMPRE un INSERT
  (nunca un UPDATE sobre el ticket) -- asi una segunda liquidacion del mismo
  ticket es un `on_conflict_do_nothing` inofensivo, nunca una reescritura.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.database import Base

MARKET_SCOPES = ("all", "no_corners", "corners_only")
BANKROLL_MODES = ("per_round", "cumulative")
LAB_MODES = ("historical", "prospective")
METHODS = ("fixed", "percent", "reinvestment", "reserve", "kelly")


class CapitalMethodConfig(Base):
    """Configuracion versionada de un metodo de gestion de capital.

    Inmutable en la practica una vez referenciada por un `CapitalLabTicket`:
    la aplicacion nunca actualiza `method`/`name`/`version`/`params` de una
    fila existente -- un cambio de parametros siempre crea una fila nueva con
    `version` incrementada (ver `capital_methods.py`). `retired_at` es la
    UNICA columna que la aplicacion escribe tras la creacion (baja logica,
    nunca borrado). El trigger `prevent_capital_config_mutation` (migracion
    `003_capital_lab.sql`) lo hace cumplir tambien a nivel de Postgres en
    produccion, como respaldo -- el test unitario de inmutabilidad comprueba
    la disciplina de la capa de aplicacion (unica via en SQLite).
    """

    __tablename__ = "capital_method_configs"
    __table_args__ = (
        UniqueConstraint("method", "name", "version", name="uq_capital_method_config_identity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_reference: Mapped[bool] = mapped_column(nullable=False, default=False)
    is_stress_test: Mapped[bool] = mapped_column(nullable=False, default=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    retired_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class CapitalLabLedger(Base):
    """Estado vivo de capital de una combinacion (modo, banca, estrategia,
    banda, ambito de mercado, metodo, scope temporal).

    UNICA tabla mutable del laboratorio. Toda mutacion ocurre solo dentro de
    la transaccion que crea un `CapitalLabTicket` (reserva de efectivo) o un
    `CapitalLabSettlement` (liberacion + beneficio/perdida) -- ver
    `capital_lab.py`. Los `CHECK` evitan capital disponible negativo y
    garantizan la identidad contable (nunca se gasta el mismo efectivo dos
    veces).
    """

    __tablename__ = "capital_lab_ledgers"
    __table_args__ = (
        UniqueConstraint(
            "mode", "bankroll_mode", "strategy", "band", "market_scope", "method_config_id", "scope_key",
            name="uq_capital_lab_ledger_identity",
        ),
        CheckConstraint("available_cents >= 0", name="ck_capital_lab_ledger_available_nonneg"),
        CheckConstraint("committed_cents >= 0", name="ck_capital_lab_ledger_committed_nonneg"),
        CheckConstraint(
            "available_cents + committed_cents + protected_reserve_cents "
            "<= initial_capital_cents + realized_profit_cents",
            name="ck_capital_lab_ledger_conservation",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    bankroll_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    band: Mapped[str] = mapped_column(String(16), nullable=False)
    market_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    method_config_id: Mapped[int] = mapped_column(ForeignKey("capital_method_configs.id"), nullable=False)
    # "" para modo acumulado; "competition_code:season_id:round" para por-jornada.
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    initial_capital_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    protected_reserve_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    committed_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    realized_profit_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    realized_loss_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    peak_equity_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class CapitalLabTicket(Base):
    """Una decision de capital congelada antes del partido (append-only).

    Nunca tiene columnas de resultado/liquidacion -- esas viven, siempre
    como un INSERT, en `CapitalLabSettlement` (tabla hermana 1:1), para que
    el estado "actual" de un ticket se derive siempre en lectura (LEFT JOIN),
    igual que `strategy_shadow.strategy_report` deriva `outcome` hoy sin
    guardarlo nunca en la propia captura.
    """

    __tablename__ = "capital_lab_tickets"
    __table_args__ = (
        UniqueConstraint("ledger_id", "match_id", "market", name="uq_capital_lab_ticket_once_per_ledger_market"),
        CheckConstraint("decision_at < kickoff_utc", name="ck_capital_lab_ticket_pre_kickoff"),
        CheckConstraint("stake_cents >= 0", name="ck_capital_lab_ticket_stake_nonneg"),
        Index("ix_capital_lab_ticket_ledger", "ledger_id"),
        Index("ix_capital_lab_ticket_kickoff", "kickoff_utc", "match_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    bankroll_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    strategy_schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    band: Mapped[str] = mapped_column(String(16), nullable=False)
    market_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    method_config_id: Mapped[int] = mapped_column(ForeignKey("capital_method_configs.id"), nullable=False)
    ledger_id: Mapped[int] = mapped_column(ForeignKey("capital_lab_ledgers.id"), nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), nullable=False)
    strategy_capture_match_id: Mapped[int] = mapped_column(ForeignKey("strategy_captures.match_id"), nullable=False)
    # `None` solo cuando la estrategia no eligio mercado (`decision="abstained"`
    # sin candidato) -- nunca para una abstencion de CAPITAL sobre un candidato real.
    market: Mapped[str | None] = mapped_column(String(64), nullable=True)
    probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    bookmaker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    kickoff_utc: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    capital_available_before_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_committed_before_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    stake_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # "selected" | "abstained"
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    adaptive_audit: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # "real_time" | "hypothetical_sequential" -- ver capital_lab.py:_sequence_label.
    sequence_label: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)


class CapitalLabSettlement(Base):
    """Liquidacion de un `CapitalLabTicket`, append-only real.

    PK = `ticket_id`: una segunda liquidacion del mismo ticket es un INSERT
    con `on_conflict_do_nothing`, nunca un UPDATE -- idempotente por
    construccion frente a reinicios del scheduler o reintentos.
    """

    __tablename__ = "capital_lab_settlements"

    ticket_id: Mapped[int] = mapped_column(ForeignKey("capital_lab_tickets.id"), primary_key=True)
    settled_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # won | lost | void
    profit_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_available_after_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capital_committed_after_cents: Mapped[int] = mapped_column(Integer, nullable=False)
