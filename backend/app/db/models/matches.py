"""Partidos y estadisticas asociadas.

Nota sobre missing data: la mayoria de columnas estadisticas son nullable.
Distintas fuentes cubren distintas variables y el pipeline (features/modelos)
debe tratar la ausencia de dato como missing, nunca inventarlo.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.database import Base


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("provider", "provider_id", name="uq_match_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(64))
    provider_id: Mapped[str] = mapped_column(String(128))

    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"))
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"))
    matchday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_status: Mapped[str | None] = mapped_column(String(12), nullable=True)

    kickoff_utc: Mapped[dt.datetime] = mapped_column(DateTime)

    home_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    away_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    referee_id: Mapped[int | None] = mapped_column(ForeignKey("referees.id"), nullable=True)

    # scheduled|finished|postponed|cancelled (seccion "Rendimiento del
    # modelo", pedido real del usuario: antes solo scheduled/finished --
    # un partido aplazado/cancelado quedaba indistinguible de uno normal
    # por jugar para siempre. Deliberadamente SIN un estado "live" aparte
    # (ver ingestion/api_football/fixtures_provider.py::_match_status):
    # nada lo consume hoy. Solo las ingestas via API-Football (temporada
    # en curso) distinguen postponed/cancelled; el historico CSV y el
    # calendario openfootball solo conocen scheduled/finished.
    status: Mapped[str] = mapped_column(String(16), default="scheduled")

    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_goals_ht: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals_ht: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Fase 3 v3.1 -- solo para eliminatorias (Copa del Rey, AFC Champions
    # League Elite): `home_goals`/`away_goals` siguen siendo SIEMPRE el
    # resultado a 90 minutos (ver fixtures_provider.py, nunca se mezcla
    # con prorroga/penaltis). Estas dos columnas, NULL salvo que
    # `provider_status == "PEN"`, guardan el marcador REAL de la tanda de
    # penaltis (API-Football si lo trae, `score.penalty`) -- necesarias
    # para el mercado "quien pasa de ronda" sin inventar quien gano el
    # desempate cuando los 90 minutos acaban en empate.
    penalty_home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    penalty_away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Goles marcados SOLO durante la prorroga (incremental, no acumulado --
    # verificado contra la respuesta real de API-Football: `score.fulltime`
    # de un partido AET es el resultado a 90 minutos, casi siempre un
    # empate, y `score.extratime` son los goles ADICIONALES de la
    # prorroga -- el agregado final es la suma de los dos). NULL salvo
    # que `provider_status == "AET"` o "PEN" con prorroga jugada.
    extra_time_home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_time_away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)

    statistics: Mapped[MatchStatistics | None] = relationship(
        back_populates="match", uselist=False, cascade="all, delete-orphan"
    )
    odds: Mapped[list[MatchOdds]] = relationship(back_populates="match", cascade="all, delete-orphan")
    # Sin esto, borrar un Match (p.ej. `reset_scheduled`, que SI borra el
    # partido entero -- ver cli.py) dejaria filas de MatchOddsHistory
    # huerfanas con una FK apuntando a un id ya libre. SQLite reutiliza
    # rowids de filas borradas: un Match NUEVO podria recibir ese mismo id
    # y "heredar" el historico de cuotas de un partido completamente
    # distinto y ya borrado, corrompiendo closing_line_value en silencio
    # (bug real, detectado por un test de este mismo cambio que fallaba
    # solo al correr la suite completa -- nunca en aislamiento). Mismo
    # cascade que `odds`/`statistics`: borrar el partido borra TODO su
    # rastro, nunca deja referencias colgando.
    odds_history: Mapped[list[MatchOddsHistory]] = relationship(cascade="all, delete-orphan")
    # Mismo motivo que `odds_history` justo arriba: sin esto, borrar un
    # Match dejaria huerfanos los snapshots de decision del selector
    # (Fase E, revision v2.8) -- ver db/models/modeling.py::
    # SelectorDecisionSnapshot. Nombre de clase en string (nunca
    # importada aqui) para evitar un ciclo matches.py<->modeling.py;
    # ambos modulos ya se importan juntos via db/models/__init__.py.
    selector_decision_snapshots = relationship(
        "SelectorDecisionSnapshot", cascade="all, delete-orphan"
    )

    competition = relationship("Competition", foreign_keys=[competition_id])
    home_team = relationship("Team", foreign_keys=[home_team_id])
    away_team = relationship("Team", foreign_keys=[away_team_id])
    referee = relationship("Referee", foreign_keys=[referee_id])


class MatchStatistics(Base):
    """Estadisticas del propio partido (solo conocidas DESPUES del pitido final).

    IMPORTANTE contra leakage: estas columnas jamas deben usarse como feature
    para predecir el mismo partido. Solo sirven como input historico para
    construir features de partidos FUTUROS de esos equipos.
    """

    __tablename__ = "match_statistics"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), unique=True)

    home_shots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_shots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_shots_on_target: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_shots_on_target: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_possession: Mapped[float | None] = mapped_column(Float, nullable=True)
    away_possession: Mapped[float | None] = mapped_column(Float, nullable=True)
    home_corners: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_corners: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_fouls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_fouls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_yellow_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_yellow_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_red_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_red_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_xg: Mapped[float | None] = mapped_column(Float, nullable=True)
    away_xg: Mapped[float | None] = mapped_column(Float, nullable=True)

    match: Mapped[Match] = relationship(back_populates="statistics")


class CornerObservation(Base):
    """A recorded total with an immutable source response and fixture identity."""

    __tablename__ = "corner_observations"
    __table_args__ = (CheckConstraint("total >= 0", name="ck_corner_observation_total"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    provider_response_id: Mapped[int] = mapped_column(ForeignKey("provider_responses.id"), unique=True)
    total: Mapped[int] = mapped_column(Integer)


class MatchOdds(Base):
    """Cuotas de una casa de apuestas para un mercado/linea concretos.

    snapshot_type distingue "opening" (apertura) de "closing" (cierre), para
    no mezclar cuotas tomadas en momentos distintos del ciclo de vida del
    partido (ver docs/backtesting.md, seccion leakage de odds).
    """

    __tablename__ = "match_odds"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    bookmaker: Mapped[str] = mapped_column(String(64))
    market: Mapped[str] = mapped_column(String(64))  # p.ej. "over_under_goals"
    line: Mapped[float | None] = mapped_column(Float, nullable=True)  # p.ej. 2.5
    selection: Mapped[str] = mapped_column(String(32))  # p.ej. "over", "under", "yes", "no", "home"
    price: Mapped[float] = mapped_column(Float)
    snapshot_type: Mapped[str] = mapped_column(String(16), default="closing")
    recorded_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    provider_updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    fetched_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    history_quote_id: Mapped[int | None] = mapped_column(ForeignKey("match_odds_history.id"), nullable=True)
    archived_quote: Mapped[MatchOddsHistory | None] = relationship()

    match: Mapped[Match] = relationship(back_populates="odds")


class MatchOddsHistory(Base):
    """Igual forma que `MatchOdds`, pero APPEND-ONLY: nunca se borra ni se
    actualiza una fila existente, siempre se INSERTA una nueva (ver
    services/data_service.py, escrita en paralelo a `MatchOdds` cada vez
    que se registra una cuota). `MatchOdds` sigue siendo "borra e inserta"
    a proposito (es el snapshot VIGENTE que usa el resto del sistema para
    el consenso de mercado en vivo); esta tabla es la UNICA fuente real
    para calcular `closing_line_value` despues (market/clv.py), porque
    `MatchOdds` por si sola nunca conservo el movimiento de la cuota en el
    tiempo.

    Limite honesto: esta tabla empieza vacia en el momento de anhadir esta
    migracion -- el historico de cuotas previo se sobrescribia, asi que
    CLV solo puede calcularse para partidos cuyas cuotas se registraron
    DESPUES de este cambio, nunca retroactivamente.
    """

    __tablename__ = "match_odds_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    bookmaker: Mapped[str] = mapped_column(String(64))
    market: Mapped[str] = mapped_column(String(64))
    line: Mapped[float | None] = mapped_column(Float, nullable=True)
    selection: Mapped[str] = mapped_column(String(32))
    price: Mapped[float] = mapped_column(Float)
    snapshot_type: Mapped[str] = mapped_column(String(16), default="closing")
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime)
    provider_updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    fetched_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class PlayerMatchStatistics(Base):
    """Placeholder para Fase 3 (jugadores). Sin poblar en el MVP."""

    __tablename__ = "player_match_statistics"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    minutes_played: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shots_on_target: Mapped[int | None] = mapped_column(Integer, nullable=True)
    xg: Mapped[float | None] = mapped_column(Float, nullable=True)
