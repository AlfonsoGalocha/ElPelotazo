"""Orquesta ingestion -> normalizacion -> persistencia."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition, Season, Team
from backend.app.db.models.matches import Match, MatchOdds, MatchOddsHistory, MatchStatistics
from backend.app.ingestion.api_football.odds_provider import ApiFootballOddsProvider
from backend.app.ingestion.base import (
    DataProvider,
    FixtureOddsSnapshot,
    RawMatchRecord,
    RawOddsRecord,
)
from backend.app.ingestion.odds.provider import OddsApiProvider
from backend.app.normalization.bookmakers import canonical_bookmaker, is_excluded_bookmaker
from backend.app.normalization.competitions import (
    API_CANDIDATE_COMPETITIONS, EXPERIMENTAL_CATALOG, PRIMARY_COMPETITIONS,
    resolve_competition_id, resolve_season_id,
)
from backend.app.normalization.players import resolve_referee_id
from backend.app.normalization.teams import is_excluded_team, resolve_team_id
from backend.app.services.provider_response_service import archive_raw_responses
from backend.app.services.standings_service import snapshot_standings
from backend.app.utils.logging import get_logger

logger = get_logger(__name__)


def _update_team_logo(db: Session, team_id: int, logo_url: str | None, *, experimental: bool = False) -> None:
    """Guarda el escudo real de un equipo si la fuente lo trae (ver
    `RawMatchRecord.home_logo_url`/`away_logo_url`, hoy solo API-Football).

    `logo_url` es `None` para fuentes que no proveen escudo (football-data
    .co.uk, openfootball...) -- en ese caso no se toca nada, nunca se borra
    un escudo real ya guardado por una fuente anterior. Se compara contra
    el valor actual para no emitir un UPDATE en cada ingesta cuando no ha
    cambiado nada.
    """
    if not logo_url:
        return
    team = db.get(Team, team_id)
    if team is None or team.logo_url == logo_url:
        return
    if experimental:
        if team.logo_url:
            return
        from sqlalchemy import or_

        primary_match = db.query(Match.id).join(Competition).filter(
            Competition.code.in_(PRIMARY_COMPETITIONS),
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        ).first()
        if primary_match:
            return
    team.logo_url = logo_url


def _archive_if_api_football(db: Session, provider: object, operation: str, competition_code: str | None) -> None:
    """Archiva `provider.last_raw_responses` en `ProviderResponse` si el
    proveedor es API-Football (el unico que expone esta captura, ver
    `ApiFootballClient`) y vacia la lista despues -- una misma instancia
    de proveedor puede usarse para mas de una llamada dentro del mismo
    comando CLI (p.ej. varias competiciones), y cada tanda debe archivarse
    bajo su propia `competition_code`, nunca mezclada con la siguiente."""
    raw_responses = getattr(provider, "last_raw_responses", None)
    if not raw_responses:
        return
    archive_raw_responses(db, getattr(provider, "name", "api_football"), operation, competition_code, raw_responses)
    raw_responses.clear()


def competition_season_has_matches(db: Session, competition_code: str, season_label: str) -> bool:
    """True si ya hay AL MENOS UN `Match` para (competicion, temporada).

    Usado por `cli.py update` para no reingerir temporadas YA CERRADAS en
    cada `refresh` (bug real reportado por el usuario: 9 temporadas x 5
    ligas reprocesadas enteras cada vez, ~10 min, aunque una temporada
    cerrada no cambie nunca)."""
    competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
    if competition is None:
        return False
    return (
        db.query(Match.id)
        .join(Season, Season.id == Match.season_id)
        .filter(Match.competition_id == competition.id, Season.label == season_label)
        .first()
        is not None
    )


def ingest_matches(
    db: Session,
    provider: DataProvider,
    competition_code: str,
    season_label: str,
    force_refresh: bool = False,
    operation: str = "ingest_matches",
) -> int:
    """Descarga y persiste los partidos de una (competicion, temporada).

    Idempotente: usa (provider, provider_id) como clave unica, asi que
    re-ejecutar la ingesta actualiza en vez de duplicar.

    `force_refresh`: para proveedores con cache en disco (hoy solo
    `ClubFootballMatchDataProvider`, ver su docstring de
    `refresh_cache()`), fuerza una re-descarga real antes de leer.
    Necesario para recoger resultados REALES recien jugados -- sin esto,
    una vez descargado el CSV la primera vez, nunca se volvia a comprobar
    si habia partidos nuevos, por mucho que se re-ejecutara `update`. Los
    proveedores sin cache (o sin este metodo) ignoran el flag sin error.
    """
    if not provider.is_available():
        logger.warning(
            "ingestion.provider_unavailable",
            extra={"provider": provider.name, "competition": competition_code},
        )
        return 0

    if force_refresh and hasattr(provider, "refresh_cache"):
        provider.refresh_cache()

    records = provider.fetch_matches(competition_code, season_label)
    # Bloque 3.4/3.5 de la mision (provider_responses): archiva la
    # respuesta cruda real de la API justo despues de usarla para
    # construir `records` -- solo los proveedores API-Football la
    # exponen (`last_raw_responses`, ver client.py); el resto (CSV,
    # openfootball) no tiene nada que archivar.
    _archive_if_api_football(db, provider, operation, competition_code)
    competition_id = resolve_competition_id(db, competition_code)
    season_id = resolve_season_id(db, competition_id, season_label)

    count = 0
    excluded_team_count = 0
    for record in records:
        if is_excluded_team(record.home_team_raw) or is_excluded_team(record.away_team_raw):
            excluded_team_count += 1
            continue
        _upsert_match(db, record, competition_id, season_id)
        count += 1
    # Bloque 3.4/3.5 de la mision (standings_snapshots): cada ingesta
    # real de partidos puede traer resultados finalizados nuevos -- se
    # archiva una foto fresca de la clasificacion justo despues de
    # comprometer esos partidos, nunca antes (para que ya cuenten en el
    # calculo). Append-only: no sustituye el snapshot anterior, suma uno
    # nuevo con su propio `as_of`. `count == 0` (nada nuevo de verdad)
    # no evita el snapshot -- un partido ingerido en una llamada ANTERIOR
    # pudo pasar a "finished" solo con el resultado, sin tocar el fixture
    # en si (ver `_upsert_match`), asi que recalcular siempre es lo seguro.
    db.commit()
    snapshot_standings(db, competition_id, season_id)
    db.commit()
    logger.info(
        "ingestion.completed",
        extra={
            "provider": provider.name,
            "competition": competition_code,
            "season": season_label,
            "count": count,
            "excluded_team_count": excluded_team_count,
        },
    )
    return count


DUPLICATE_MATCH_DRIFT = dt.timedelta(days=3)  # tolerancia para reconocer que dos
# registros de fuentes DISTINTAS (p.ej. openfootball_fixtures y
# club_football_match_data) son el MISMO partido real, cuando la fecha
# exacta pueda variar unas horas/dias entre fuentes.


def _find_absorbable_duplicate(
    db: Session, competition_id: int, season_id: int, home_team_id: int, away_team_id: int, kickoff: dt.datetime
) -> Match | None:
    """Busca un `Match` ya existente de OTRA fuente que sea, con altisima
    probabilidad, el MISMO partido real: mismo equipo local/visitante,
    misma competicion/temporada, fecha cercana.

    Sin esto, un partido ingerido primero como "scheduled" via
    `openfootball_fixtures` (fixtures futuros) y luego, una vez jugado,
    ingerido de nuevo como "finished" via `club_football_match_data`
    (historico) con un `provider_id` DISTINTO, crearia una fila DUPLICADA:
    la original se quedaria "scheduled" para siempre (huerfana, nunca se
    marca como jugada), mientras la nueva fila "finished" coexiste con
    ella. Ademas de la duplicacion en si, esto rompe cualquier logica de
    "jornada actual" basada en `status == 'scheduled'`, y perderia el
    `matchday` que so lo trae el fixture original.
    """
    candidates = (
        db.query(Match)
        .filter(
            Match.competition_id == competition_id,
            Match.season_id == season_id,
            Match.home_team_id == home_team_id,
            Match.away_team_id == away_team_id,
        )
        .all()
    )
    for candidate in candidates:
        if abs(candidate.kickoff_utc - kickoff) <= DUPLICATE_MATCH_DRIFT:
            return candidate
    return None


def _upsert_match(db: Session, record: RawMatchRecord, competition_id: int, season_id: int) -> Match:
    home_team_id = resolve_team_id(db, record.provider, record.home_team_raw)
    away_team_id = resolve_team_id(db, record.provider, record.away_team_raw)
    experimental = record.competition_code in EXPERIMENTAL_CATALOG
    _update_team_logo(db, home_team_id, record.home_logo_url, experimental=experimental)
    _update_team_logo(db, away_team_id, record.away_logo_url, experimental=experimental)
    referee_id = resolve_referee_id(db, record.referee_raw)
    # Bug real reportado por el usuario: API-Football da `fixture.date` CON
    # offset (p.ej. "2026-10-05T14:00:00+00:00"), a diferencia de
    # openfootball/el dataset historico (sin offset) -- `fromisoformat` lo
    # parsea como datetime "offset-aware", y restarlo contra
    # `Match.kickoff_utc` (siempre naive en toda la BD, ver `commence_time
    # .replace(tzinfo=None)` mas abajo para el mismo problema con cuotas)
    # lanzaba `TypeError: can't subtract offset-naive and offset-aware
    # datetimes` en el primer partido con un duplicado absorbible --
    # abortando TODA la ingesta de esa competicion desde el primer fixture,
    # en cada ejecucion, sin que nunca llegara un solo partido nuevo.
    kickoff = dt.datetime.fromisoformat(record.date).replace(tzinfo=None)

    match = (
        db.query(Match)
        .filter_by(provider=record.provider, provider_id=record.provider_id)
        .one_or_none()
    )
    if record.competition_code in EXPERIMENTAL_CATALOG and match is not None and match.competition_id != competition_id:
        raise ValueError(f"Fixture {record.provider_id} belongs to another competition")
    is_finished = record.home_goals is not None and record.away_goals is not None

    if match is None and record.competition_code not in (*API_CANDIDATE_COMPETITIONS, *EXPERIMENTAL_CATALOG):
        match = _find_absorbable_duplicate(
            db, competition_id, season_id, home_team_id, away_team_id, kickoff
        )
        if match is not None:
            logger.info(
                "ingestion.duplicate_match_absorbed: match_id=%d old_provider=%s new_provider=%s",
                match.id,
                match.provider,
                record.provider,
            )
            # Se adopta la fuente NUEVA (normalmente mas completa: el
            # historico trae stats/goles que el fixture nunca tuvo), pero
            # se conserva el `id` (y por tanto predicciones/cuotas ya
            # asociadas) y el `matchday` si ya estaba puesto y la fuente
            # nueva no trae uno.
            match.provider = record.provider
            match.provider_id = record.provider_id
            match.kickoff_utc = kickoff  # la fuente nueva suele ser mas autorizada (resultado ya jugado)

    if match is None:
        match = Match(
            provider=record.provider,
            provider_id=record.provider_id,
            competition_id=competition_id,
            season_id=season_id,
            kickoff_utc=kickoff,
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            referee_id=referee_id,
        )
        db.add(match)

    if record.round_name is not None:
        match.round_name = record.round_name
    if record.provider_status is not None:
        match.provider_status = record.provider_status
    if record.matchday is not None or record.round_name is not None:
        match.matchday = record.matchday
    # Bug real reportado por el usuario (2026-12-03): Alaves-Espanyol
    # (jornada 15 de La Liga) seguia aparecienda programado para el
    # domingo segun la BD mientras el calendario real de API-Football ya
    # lo habia movido al viernes anterior (hueco de television). La Liga
    # NO esta en `API_CANDIDATE_COMPETITIONS` (eso son las continentales +
    # Liga F), asi que este `if` nunca refrescaba `kickoff_utc` para
    # ninguna de las 5 ligas domesticas principales tras la creacion
    # inicial del partido -- un reajuste de horario posterior (frecuente
    # en las ligas domesticas por television) se quedaba invisible para
    # siempre, aunque `update-fixtures` siguiera corriendo cada hora.
    # La condicion correcta no es "que competicion es" sino "de que fuente
    # viene este registro": solo API-Football trae fechas en vivo y
    # fiables para reagendar un partido ya existente -- openfootball/el
    # dataset historico (`record.provider` distinto) nunca deben disparar
    # esto, podrian tener fechas menos precisas y pisar una buena.
    if record.provider == "api_football" and match.kickoff_utc != kickoff:
        match.kickoff_utc = kickoff

    match.home_goals = record.home_goals
    match.away_goals = record.away_goals
    match.home_goals_ht = record.home_goals_ht
    match.away_goals_ht = record.away_goals_ht
    if record.penalty_home_score is not None:
        match.penalty_home_score = record.penalty_home_score
        match.penalty_away_score = record.penalty_away_score
    if record.extra_time_home_goals is not None:
        match.extra_time_home_goals = record.extra_time_home_goals
        match.extra_time_away_goals = record.extra_time_away_goals
    # `record.status` (seccion "Rendimiento del modelo"): solo
    # `api_football/fixtures_provider.py` lo rellena hoy, con el estado
    # real de la API (incluye "postponed"/"cancelled", nunca
    # indistinguibles de "scheduled" para siempre -- bug real corregido).
    # Fuentes que no lo proveen (historico CSV, calendario openfootball)
    # mandan `None` y caen al criterio antiguo: hay goles -> finished, si
    # no -> scheduled.
    match.status = record.status if record.status is not None else ("finished" if is_finished else "scheduled")
    db.flush()

    if match.statistics is None:
        match.statistics = MatchStatistics(match_id=match.id)
    stats = match.statistics
    # Mismo bug (y mismo arreglo) que las cuotas justo abajo: una fuente que
    # NO trae una estadistica concreta (p.ej. `api_football`/`fixtures_provider.py`
    # nunca trae tiros/corners/tarjetas, solo goles) manda `None` en ese
    # campo de `RawMatchRecord` -- sobreescribir incondicionalmente borraria
    # datos reales ya conseguidos por OTRA fuente (p.ej. el historico CSV)
    # para el mismo partido absorbido como duplicado. Se conserva el valor
    # existente campo a campo cuando la fuente actual no trae ese dato.
    for field in (
        "home_shots", "away_shots", "home_shots_on_target", "away_shots_on_target",
        "home_corners", "away_corners", "home_fouls", "away_fouls",
        "home_yellow_cards", "away_yellow_cards", "home_red_cards", "away_red_cards",
    ):
        value = getattr(record, field)
        if value is not None:
            setattr(stats, field, value)

    # SOLO se tocan las cuotas si esta fuente concreta las trae. Bug real
    # detectado: `openfootball_fixtures` (el calendario) NUNCA trae cuotas
    # (`record.odds` siempre `[]`) y `refresh` reingiere el calendario en
    # CADA ejecucion (`update-fixtures` corre siempre, no solo con
    # `--skip-historical`). Si el borrado fuera incondicional, cada
    # `refresh` borraria las cuotas reales ya conseguidas por
    # `attach_odds_to_scheduled_matches` en una ejecucion anterior, y solo
    # sobrevivirian si el intento de re-casarlas con la API de cuotas
    # (justo despues, en el mismo `refresh`) tenia exito para ESE partido
    # exacto otra vez — cualquier fallo parcial (nombre que no casa esa
    # vez, la API sin ese partido en la respuesta, limite de requests...)
    # y la cuota desaparecia para siempre hasta el proximo acierto. Al
    # exigir `record.odds` no vacio, una fuente que NUNCA trae cuotas
    # simplemente nunca las toca, sean cuales sean.
    if record.odds:
        db.query(MatchOdds).filter_by(match_id=match.id).delete()
        for odds in record.odds:
            # Pedido real del usuario: Betano fuera del todo, ver
            # normalization/bookmakers.py::EXCLUDED_BOOKMAKERS.
            if is_excluded_bookmaker(odds.bookmaker):
                continue
            db.add(
                MatchOdds(
                    match_id=match.id,
                    # Mismo motivo que en `_attach_odds_snapshots`: nombre
                    # canonico, no el raw de la fuente (el dataset
                    # historico trae "bet365" en minuscula).
                    bookmaker=canonical_bookmaker(odds.bookmaker),
                    market=odds.market,
                    line=odds.line,
                    selection=odds.selection,
                    price=odds.price,
                    snapshot_type=odds.snapshot_type,
                    recorded_at=match.kickoff_utc,
                )
            )
    db.flush()
    return match


MAX_KICKOFF_DRIFT = dt.timedelta(days=2)  # tolerancia entre la fecha del fixture
# ingerido (openfootball) y la que reporta la API de cuotas (pueden diferir en
# horas por huso horario, o en un dia si una fuente aun no reflejo un
# aplazamiento) al intentar casar ambas por equipo+fecha.


@dataclass
class OddsAttachResult:
    """Resultado detallado de `attach_odds_to_scheduled_matches`, pensado
    para poder diagnosticar en la terminal (no solo en logs que pueden pasar
    desapercibidos) POR QUE no se encontraron cuotas si es el caso: cuenta
    distinto "la API no devolvio partidos para esta liga ahora mismo" de
    "la API devolvio partidos pero ninguno caso por nombre de equipo/fecha".
    """

    fixtures_fetched: int
    matched: int
    matched_match_ids: list[int]
    unmatched_examples: list[tuple[str, str]]  # (home_raw, away_raw), maximo 5


def _attach_odds_snapshots(
    db: Session,
    snapshots: list[FixtureOddsSnapshot],
    provider_name: str,
    competition_id: int,
    log_prefix: str,
) -> OddsAttachResult:
    """Logica COMUN a cualquier fuente de cuotas (The Odds API, API-Football...):
    casar cada snapshot por equipo (normalizado al mismo team_id que el
    resto del sistema) + proximidad de fecha contra un `Match` YA
    EXISTENTE y programado. Nunca crea partidos nuevos: si no hay un
    `Match` que case, esa cuota se descarta (se devuelve como ejemplo en
    `unmatched_examples` en vez de perderse en silencio)."""
    # A manual refresh and the scheduler can fetch at the same time.
    # Serialize replacement of the active rows after fetching, before any delete.
    if snapshots and db.get_bind().dialect.name == "postgresql":
        db.query(Competition.id).filter(Competition.id == competition_id).with_for_update().one()

    scheduled = (
        db.query(Match)
        .filter(Match.competition_id == competition_id, Match.status == "scheduled")
        .all()
    )

    matched_match_ids: list[int] = []
    unmatched_examples: list[tuple[str, str]] = []
    for snapshot in snapshots:
        home_team_id = resolve_team_id(db, provider_name, snapshot.home_team_raw)
        away_team_id = resolve_team_id(db, provider_name, snapshot.away_team_raw)

        match = next(
            (
                m
                for m in scheduled
                if (snapshot.provider_fixture_id is None or m.provider != "api_football"
                    or m.provider_id == snapshot.provider_fixture_id)
                and m.home_team_id == home_team_id
                and m.away_team_id == away_team_id
                and abs(m.kickoff_utc - snapshot.commence_time.replace(tzinfo=None)) <= MAX_KICKOFF_DRIFT
            ),
            None,
        )
        if match is None:
            logger.info(
                "%s.no_match_found: home=%s away=%s", log_prefix, snapshot.home_team_raw, snapshot.away_team_raw
            )
            if len(unmatched_examples) < 5:
                unmatched_examples.append((snapshot.home_team_raw, snapshot.away_team_raw))
            continue

        recorded_at = dt.datetime.utcnow()
        if log_prefix == "experimental_odds" and recorded_at >= match.kickoff_utc:
            continue
        # Bug real reportado por el usuario: si el mismo (bookmaker, market,
        # line, selection) aparece MAS DE UNA VEZ en `snapshot.odds` (una
        # unica respuesta de la API con una entrada repetida -- real,
        # observado 10 veces seguidas para el mismo book/linea -- posible
        # indicio de que el proveedor agrupa variantes del mercado, p.ej.
        # distintos periodos/handicaps, que de momento se clasifican
        # igual), el borrado de abajo NUNCA encontraba la fila anterior:
        # Query.delete() borra contra la BD de verdad, pero las filas
        # anadidas con db.add() en ESTA MISMA pasada siguen sin volcarse
        # hasta el commit final -- asi que cada entrada repetida se
        # insertaba sin borrar a las anteriores, acumulando duplicados con
        # precios distintos. Se deduplica ANTES de tocar la BD (se
        # conserva la ULTIMA vista para esa clave) y se avisa con WARNING,
        # nunca se mezclan/promedian en silencio.
        # Normaliza el nombre de la casa ANTES de deduplicar/guardar: la
        # misma casa real llega con nombres distintos segun la fuente
        # (api_football manda "1xBet"/"William Hill", the_odds_api manda su
        # `key` tecnico "onexbet"/"williamhill") -- bug real reportado por
        # el usuario ("las cuotas no tienen sentido"): sin esto, una misma
        # casa se contaba DOS VECES en el consenso (`bookmakers_used`
        # inflado), y como las dos fuentes pueden traer el precio en
        # momentos distintos, podian arrastrar la mediana en direcciones
        # contradictorias. Ver normalization/bookmakers.py: solo fusiona
        # pares CONFIRMADOS como la misma casa GLOBAL, nunca variantes
        # regionales (esas SI son libros distintos con cuotas propias).
        deduped_odds: dict[tuple[str, str, float | None, str], RawOddsRecord] = {}
        duplicate_keys: set[tuple[str, str, float | None, str]] = set()
        for odds in snapshot.odds:
            # Pedido real del usuario: Betano fuera del todo (la unica
            # casa que metia cuotas sin sentido) -- se descarta ANTES de
            # entrar en deduped_odds, asi ni se guarda ni cuenta en
            # bookmakers_used/bookmakers_count. Ver
            # normalization/bookmakers.py::EXCLUDED_BOOKMAKERS.
            if is_excluded_bookmaker(odds.bookmaker):
                continue
            bookmaker = canonical_bookmaker(odds.bookmaker)
            key = (bookmaker, odds.market, odds.line, odds.selection)
            if key in deduped_odds:
                duplicate_keys.add(key)
            deduped_odds[key] = replace(odds, bookmaker=bookmaker)
        if duplicate_keys:
            logger.warning(
                "%s.duplicate_odds_in_single_fetch: match_id=%d keys=%s",
                log_prefix,
                match.id,
                sorted(duplicate_keys, key=str),
            )

        # Bug real reportado por el usuario (cuotas de corners seguian
        # saliendo corruptas incluso DESPUES de arreglar el filtrado de
        # mercados en odds_provider.py y reconstruir/reingerir): borrar por
        # CLAVE EXACTA (bookmaker, market, line, selection) solo limpia las
        # claves que el fetch de ESTA vez vuelve a producir. Una fila vieja
        # que vino de un mercado hoy excluido (p.ej. "Away Corners
        # Over/Under", que antes del arreglo generaba la clave
        # (CasaX, corners_total, 8.5, over)) deja de regenerarse para
        # siempre -- pero como esa clave exacta ya no aparece en
        # `deduped_odds`, el borrado de abajo nunca la alcanzaba y
        # sobrevivia indefinidamente en la BD, mezclada con el consenso.
        # Se borran TODOS los mercados que trae este snapshot para este
        # partido ANTES de insertar nada, no clave a clave.
        markets_in_snapshot = {odds.market for odds in deduped_odds.values()} | snapshot.suspended_markets
        if markets_in_snapshot:
            db.query(MatchOdds).filter(
                MatchOdds.match_id == match.id,
                MatchOdds.market.in_(markets_in_snapshot),
                MatchOdds.snapshot_type == "pre_match",
            ).delete(synchronize_session=False)

        for odds in deduped_odds.values():
            quote = {
                "match_id": match.id,
                "bookmaker": odds.bookmaker,
                "market": odds.market,
                "line": odds.line,
                "selection": odds.selection,
                "price": odds.price,
                "snapshot_type": "pre_match",
                "recorded_at": recorded_at,
                "provider_updated_at": odds.provider_updated_at,
                "fetched_at": odds.fetched_at,
            }
            db.add(MatchOdds(archived_quote=MatchOddsHistory(**quote), **quote))
        db.flush()
        matched_match_ids.append(match.id)

    db.commit()
    logger.info(
        "%s.completed: fixtures_fetched=%d matched=%d", log_prefix, len(snapshots), len(matched_match_ids)
    )
    return OddsAttachResult(
        fixtures_fetched=len(snapshots),
        matched=len(matched_match_ids),
        matched_match_ids=matched_match_ids,
        unmatched_examples=unmatched_examples,
    )


def attach_odds_to_scheduled_matches(
    db: Session, provider: OddsApiProvider, competition_code: str
) -> OddsAttachResult:
    """Descarga cuotas REALES de goles/1X2 de partidos futuros (The Odds
    API) y las asocia a los `Match` ya existentes (creados por
    `update-fixtures`)."""
    if not provider.is_available():
        logger.warning("ingestion.odds_api.unavailable", extra={"competition": competition_code})
        return OddsAttachResult(fixtures_fetched=0, matched=0, matched_match_ids=[], unmatched_examples=[])

    competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
    if competition is None:
        raise ValueError(f"Competicion no encontrada: {competition_code}")

    snapshots = provider.fetch_odds(competition_code)
    _archive_if_api_football(db, provider, "update_odds", competition_code)
    return _attach_odds_snapshots(db, snapshots, provider.name, competition.id, "ingestion.odds_api")


def attach_secondary_odds_to_scheduled_matches(
    db: Session,
    provider: ApiFootballOddsProvider,
    competition_code: str,
    season_year: int,
    date_from: dt.date,
    date_to: dt.date,
) -> OddsAttachResult:
    """Descarga cuotas REALES de tarjetas/corners (API-Football) para los
    partidos entre `date_from` y `date_to` (pensado para la ventana de la
    jornada actual, ver services/round_service.py: pedir la temporada
    completa agotaria el cupo gratuito de 100 requests/dia) y las asocia a
    los `Match` ya existentes."""
    if not provider.is_available():
        logger.warning("ingestion.api_football.unavailable", extra={"competition": competition_code})
        return OddsAttachResult(fixtures_fetched=0, matched=0, matched_match_ids=[], unmatched_examples=[])

    competition = db.query(Competition).filter_by(code=competition_code).one_or_none()
    if competition is None:
        raise ValueError(f"Competicion no encontrada: {competition_code}")

    snapshots = provider.fetch_secondary_odds(competition_code, season_year, date_from, date_to)
    _archive_if_api_football(db, provider, "update_secondary_odds", competition_code)
    return _attach_odds_snapshots(db, snapshots, provider.name, competition.id, "ingestion.api_football")
