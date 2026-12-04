"""Bug real reportado por el usuario (2026-12-04): en las ligas
experimentales, la confirmacion prepartido llegaba al corte de 5h con
"Cuotas no disponibles en el corte" (`no_valid_quotes`). Causa raiz:
`refresh_live_odds` usaba una ventana fija de 6 horas antes del kickoff,
pensada para el corte antiguo a 3h30 (margen real de 2.5h) -- al mover el
corte unico a 5h (`2c86c55`), ese margen se quedo en solo 1h, sin tiempo
de reintentar si el scheduler horario fallaba ese ciclo exacto. Este test
comprueba que la ventana de busqueda ahora sigue la misma politica real
de apertura prepartido (`prematch.policy()["open_minutes"]`, 12h) en vez
de un numero fijo desacoplado del corte -- sin tocar red real."""

import datetime as dt
from unittest import mock

from backend.app.db.models.core import Season, Team
from backend.app.db.models.matches import Match
from backend.app.normalization.competitions import resolve_competition_id
from backend.app.services import experimental_leagues
from backend.app.services.prematch import policy


def _match(db, competition_id, season_id, teams, *, hours_until_kickoff, provider_id):
    now = dt.datetime.utcnow()
    return Match(provider="api_football", provider_id=provider_id, competition_id=competition_id,
                 season_id=season_id, kickoff_utc=now + dt.timedelta(hours=hours_until_kickoff),
                 home_team_id=teams[0].id, away_team_id=teams[1].id, status="scheduled")


def test_refresh_live_odds_window_matches_the_real_prematch_open_policy(db_session):
    """Un partido a 7h del kickoff (fuera de la ventana vieja de 6h, pero
    dentro de la apertura real de 12h) ya debe entrar en el fetch de
    cuotas -- es justo el hueco que antes se perdia con el corte a 5h."""
    db = db_session
    competition_id = resolve_competition_id(db, "championship")
    teams = [Team(canonical_name=f"Odds window {side}") for side in ("home", "away")]
    season = Season(competition_id=competition_id, label="2099/00")
    db.add_all([*teams, season])
    db.flush()
    near = _match(db, competition_id, season.id, teams, hours_until_kickoff=7, provider_id="api-football-7001")
    far = _match(db, competition_id, season.id, teams, hours_until_kickoff=policy()["open_minutes"] / 60 + 1,
                 provider_id="api-football-7002")
    db.add_all([near, far])
    db.flush()

    with mock.patch.object(experimental_leagues, "provider_budget", return_value=True), \
         mock.patch("backend.app.ingestion.api_football.odds_provider.ApiFootballOddsProvider._get",
                    return_value=[]), \
         mock.patch("backend.app.services.data_service._archive_if_api_football"), \
         mock.patch("backend.app.services.data_service._attach_odds_snapshots",
                    return_value=mock.Mock(matched=0, matched_match_ids=[])), \
         mock.patch("backend.app.services.odds_diagnostics_service.record_ingestion_run") as m_record:
        experimental_leagues.refresh_live_odds(db, "championship")

    fetched = m_record.call_args.kwargs["fixtures_fetched"]
    assert fetched == 1, "solo el partido a 7h (dentro de la ventana real de apertura) debe buscarse"


def test_old_hardcoded_six_hour_window_would_have_missed_the_seven_hour_fixture():
    """Documenta el valor que causaba el bug: la ventana real de apertura
    (12h) es mayor que las 6h fijas que se usaban antes -- un partido a
    7h del kickoff quedaba fuera."""
    assert policy()["open_minutes"] > 6 * 60
