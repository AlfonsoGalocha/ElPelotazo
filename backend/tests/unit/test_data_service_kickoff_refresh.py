"""Bug real reportado por el usuario (2026-12-03): Alavés-Espanyol
(jornada 15 de La Liga) seguía apareciendo con la fecha/hora antigua en la
BD aunque API-Football ya había movido el partido (hueco de televisión) a
otro día. `_upsert_match` solo refrescaba `kickoff_utc` de un partido YA
EXISTENTE cuando su competición estaba en `API_CANDIDATE_COMPETITIONS`
(continentales + Liga F) -- nunca para las 5 ligas domésticas principales,
aunque usen el MISMO proveedor API-Football vía `update-fixtures`. La
condición correcta es la FUENTE del registro (`record.provider ==
"api_football"`), no la competición."""

from __future__ import annotations

from backend.app.db.database import session_scope
from backend.app.db.models.matches import Match
from backend.app.ingestion.base import DataProvider, RawMatchRecord
from backend.app.normalization.competitions import COMPETITIONS
from backend.app.services.data_service import ingest_matches

COMPETITIONS.setdefault("kickoff_refresh_test_league", ("Kickoff Refresh Test League", "Testland"))


class _ApiFootballLikeProvider(DataProvider):
    """Mismo `name` que `ApiFootballMatchProvider` -- lo unico que importa
    para la condicion arreglada en `_upsert_match`."""

    name = "api_football"

    def __init__(self, date: str) -> None:
        self._date = date

    def is_available(self) -> bool:
        return True

    def fetch_matches(self, competition_code: str, season_label: str) -> list[RawMatchRecord]:
        return [RawMatchRecord(
            provider="api_football", provider_id="api-football-9999999", competition_code=competition_code,
            season_label=season_label, date=self._date, home_team_raw="Deportivo Alaves",
            away_team_raw="Espanyol",
        )]


class _OpenfootballLikeProvider(DataProvider):
    name = "openfootball_fixtures"

    def __init__(self, date: str) -> None:
        self._date = date

    def is_available(self) -> bool:
        return True

    def fetch_matches(self, competition_code: str, season_label: str) -> list[RawMatchRecord]:
        return [RawMatchRecord(
            provider="openfootball_fixtures", provider_id="of-9999999", competition_code=competition_code,
            season_label=season_label, date=self._date, home_team_raw="Deportivo Alaves",
            away_team_raw="Espanyol",
        )]


def test_api_football_refresca_el_horario_de_un_partido_ya_existente_en_liga_domestica():
    """La competicion de prueba NO esta en `API_CANDIDATE_COMPETITIONS` --
    con la condicion antigua (`competition_code in
    API_CANDIDATE_COMPETITIONS`) este test fallaba, reproduciendo el bug
    real de Alaves-Espanyol."""
    provider_v1 = _ApiFootballLikeProvider("2026-12-06T16:00:00+00:00")
    with session_scope() as db:
        ingest_matches(db, provider_v1, "kickoff_refresh_test_league", "2026/27")
        match = db.query(Match).filter_by(provider="api_football", provider_id="api-football-9999999").one()
        assert match.kickoff_utc.isoformat() == "2026-12-06T16:00:00"

    # API-Football reagenda el partido (hueco de television) -- una
    # segunda ejecucion de `update-fixtures` debe reflejar el cambio.
    provider_v2 = _ApiFootballLikeProvider("2026-12-04T20:00:00+00:00")
    with session_scope() as db:
        ingest_matches(db, provider_v2, "kickoff_refresh_test_league", "2026/27")
        match = db.query(Match).filter_by(provider="api_football", provider_id="api-football-9999999").one()
        assert match.kickoff_utc.isoformat() == "2026-12-04T20:00:00"


def test_fuentes_distintas_de_api_football_nunca_fuerzan_el_refresco():
    """Conservador a proposito: openfootball/el dataset historico podrian
    traer fechas menos precisas -- nunca deben pisar un kickoff ya bueno
    en un re-ingest posterior."""
    COMPETITIONS.setdefault("kickoff_refresh_test_league_of", ("Kickoff Refresh Test League OF", "Testland"))
    provider = _OpenfootballLikeProvider("2026-12-06T16:00:00+00:00")
    with session_scope() as db:
        ingest_matches(db, provider, "kickoff_refresh_test_league_of", "2026/27")

    provider_v2 = _OpenfootballLikeProvider("2026-12-04T20:00:00+00:00")
    with session_scope() as db:
        ingest_matches(db, provider_v2, "kickoff_refresh_test_league_of", "2026/27")
        match = db.query(Match).filter_by(provider="openfootball_fixtures", provider_id="of-9999999").one()
        assert match.kickoff_utc.isoformat() == "2026-12-06T16:00:00"
