"""Normalizacion de competiciones y temporadas a entidades de BD."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.db.models.core import Competition, Season
from backend.app.utils.dates import season_label as season_label_from_date

CHAMPIONS_LEAGUE = "champions_league"
EUROPA_LEAGUE = "europa_league"
CONFERENCE_LEAGUE = "conference_league"
LIGA_F = "liga_f"
AFC_CHAMPIONS_LEAGUE = "afc_champions_league"
CONTINENTAL_CHAMPIONS = (CHAMPIONS_LEAGUE, AFC_CHAMPIONS_LEAGUE)
CONTINENTAL_CUPS = (*CONTINENTAL_CHAMPIONS, EUROPA_LEAGUE, CONFERENCE_LEAGUE)
API_CANDIDATE_COMPETITIONS = (*CONTINENTAL_CUPS, LIGA_F)


def competition_team_name(name: str, competition_code: str) -> str:
    return f"{name} · Liga F" if competition_code == LIGA_F else name


_PRIMARY_COMPETITION_CONFIG = {
    # code -> (nombre, pais)
    "laliga": ("La Liga", "Spain"),
    "premier_league": ("Premier League", "England"),
    "bundesliga": ("Bundesliga", "Germany"),
    "serie_a": ("Serie A", "Italy"),
    "ligue_1": ("Ligue 1", "France"),
    CHAMPIONS_LEAGUE: ("UEFA Champions League", "Europe"),
    EUROPA_LEAGUE: ("UEFA Europa League", "Europe"),
    CONFERENCE_LEAGUE: ("UEFA Conference League", "Europe"),
    LIGA_F: ("Liga F", "Spain"),
    AFC_CHAMPIONS_LEAGUE: ("AFC Champions League Elite", "Asia"),
}
PRIMARY_COMPETITIONS = tuple(_PRIMARY_COMPETITION_CONFIG)

COMPETITIONS: dict[str, tuple[str, str]] = {
    **_PRIMARY_COMPETITION_CONFIG,
    # Seccion "Selecciones" (pedido real del usuario, 2026-11): a
    # diferencia de las 5 de club, no hay mirror historico tipo
    # football-data.co.uk -- TODO su historico viene de API-Football
    # (ver ingestion/api_football/client.py::INTERNATIONAL_COMPETITION_EDITIONS
    # y cli.py::update_international). El "pais" de una competicion de
    # selecciones es una simplificacion deliberada (compite gente de todo
    # un continente/confederacion, no de un unico pais) -- no se usa para
    # logica, solo texto. Alcance decidido explicitamente por el usuario:
    # absoluta MASCULINA (Mundial, Eurocopa, Copa America, Copa Africa de
    # Naciones + sus clasificatorios, Nations League) -- deja fuera
    # femenino, categorias inferiores y amistosos (ver seccion 17 de
    # docs/architecture_audit.md).
    "uefa_nations_league": ("UEFA Nations League", "Europe"),
    "world_cup": ("World Cup", "World"),
    "world_cup_qualification_europe": ("World Cup - Qualification Europe", "Europe"),
    "world_cup_qualification_south_america": (
        "World Cup - Qualification South America",
        "South America",
    ),
    "world_cup_qualification_concacaf": ("World Cup - Qualification CONCACAF", "North America"),
    "world_cup_qualification_africa": ("World Cup - Qualification Africa", "Africa"),
    "world_cup_qualification_asia": ("World Cup - Qualification Asia", "Asia"),
    "world_cup_qualification_oceania": ("World Cup - Qualification Oceania", "Oceania"),
    "world_cup_qualification_intercontinental_playoffs": (
        "World Cup - Qualification Intercontinental Play-offs",
        "World",
    ),
    "euro_championship": ("Euro Championship", "Europe"),
    "euro_championship_qualification": ("Euro Championship - Qualification", "Europe"),
    "copa_america": ("Copa America", "South America"),
    "africa_cup_of_nations": ("Africa Cup of Nations", "Africa"),
    "africa_cup_of_nations_qualification": ("Africa Cup of Nations - Qualification", "Africa"),
    "concacaf_nations_league": ("CONCACAF Nations League", "North America"),
}


# Provider IDs and seasons verified in the API-Football coverage audit.
# Phase two remains catalogued without ingestion or scheduler activation. Phase three is the v3 rollout.
EXPERIMENTAL_CATALOG = {
    "championship": ("Championship", "England", 40, 1),
    "segunda_division": ("Segunda División", "Spain", 141, 1),
    "super_lig": ("Süper Lig", "Turkey", 203, 1),
    "eredivisie": ("Eredivisie", "Netherlands", 88, 1),
    "primeira_liga": ("Primeira Liga", "Portugal", 94, 3),
    "jupiler_pro_league": ("Jupiler Pro League", "Belgium", 144, 2),
    "bundesliga_2": ("2. Bundesliga", "Germany", 79, 3),
    "ligue_2": ("Ligue 2", "France", 62, 3),
    "serie_b": ("Serie B", "Italy", 136, 3),
    "scottish_premiership": ("Scottish Premiership", "Scotland", 179, 3),
    "swiss_super_league": ("Super League", "Switzerland", 207, 3),
    "eliteserien": ("Eliteserien", "Norway", 103, 3),
    "brasileirao_serie_a": ("Brasileirão Série A", "Brazil", 71, 3),
    # v3.1 -- Copa del Rey (id=143 confirmado contra /leagues?search=
    # "Copa del Rey" el 2026-12-01, temporadas reales [2024,2025,2026]
    # en la respuesta). Fase 3: cup cruzada entre categorias, cold start
    # explicito via backend/app/models/cross_category -- nunca comparte
    # modelo con las 5 ligas de club ni con afc_champions_league.
    "copa_del_rey": ("Copa del Rey", "Spain", 143, 3),
}
V3_EXPERIMENTAL_COMPETITIONS = tuple(code for code, entry in EXPERIMENTAL_CATALOG.items() if entry[3] == 3)
EXPERIMENTAL_COMPETITIONS = tuple(code for code, entry in EXPERIMENTAL_CATALOG.items() if entry[3] in (1, 3))
CALENDAR_YEAR_EXPERIMENTS = frozenset(("eliteserien", "brasileirao_serie_a"))
COMPETITIONS.update({code: entry[:2] for code, entry in EXPERIMENTAL_CATALOG.items()})

# AUXILIARY (v3.1): fuentes de solo-historico para el motor de fuerza
# entre categorias (backend/app/models/cross_category). A diferencia de
# PRIMARY/EXPERIMENTAL, nunca entran en ALL_COMPETITIONS, en
# `competition_scope_codes`, en el scheduler recurrente, en el selector
# ni en los bots -- solo alimentan historico de partidos/goles para
# calcular ratings de equipos de categorias inferiores. Ingestadas una
# vez (manual, `update-fixtures --competition <code>`), nunca en el
# bucle periodico. IDs confirmados contra /leagues?team=<id>&season=2026
# el 2026-12-01 para los equipos de Copa del Rey de hoy -- Primera/
# Segunda RFEF estan divididas en grupos regionales en API-Football (no
# existe un id unico "Primera RFEF"), asi que cada grupo relevante hoy
# es su propia entrada.
AUXILIARY_CATALOG = {
    "primera_rfef_g1": ("Primera División RFEF - Grupo 1", "Spain", 435),
    "primera_rfef_g2": ("Primera División RFEF - Grupo 2", "Spain", 436),
    "segunda_rfef_g1": ("Segunda División RFEF - Grupo 1", "Spain", 875),
    "segunda_rfef_g2": ("Segunda División RFEF - Grupo 2", "Spain", 876),
    "segunda_rfef_g5": ("Segunda División RFEF - Grupo 5", "Spain", 879),
    # v3.1 fase 2 -- ligas nacionales de los 36 equipos que realmente
    # participan en AFC Champions League Elite 2026/27 (auditado contra
    # /leagues?country=... el 2026-12-01, nunca un id de memoria). Igual
    # que las RFEF: solo historico/ratings, nunca en el scheduler
    # recurrente ni en predicciones automaticas.
    "saudi_pro_league": ("Saudi Pro League", "Saudi Arabia", 307),
    "uae_pro_league": ("UAE Pro League", "United Arab Emirates", 301),
    "qatar_stars_league": ("Qatar Stars League", "Qatar", 305),
    "japan_j1_league": ("J1 League", "Japan", 98),
    "korea_k_league_1": ("K League 1", "South Korea", 292),
    "china_super_league": ("Chinese Super League", "China", 169),
    "thailand_league_1": ("Thai League 1", "Thailand", 296),
    "uzbekistan_super_league": ("Uzbekistan Super League", "Uzbekistan", 369),
    "iran_persian_gulf_pro_league": ("Persian Gulf Pro League", "Iran", 290),
    "australia_a_league": ("A-League", "Australia", 188),
    "vietnam_v_league_1": ("V.League 1", "Vietnam", 340),
    "malaysia_super_league": ("Malaysia Super League", "Malaysia", 278),
    "jordan_pro_league": ("Jordan Pro League", "Jordan", 387),
    "iraq_premier_league": ("Iraqi Premier League", "Iraq", 542),
}
# J1 League y V.League 1 etiquetan su temporada con UN SOLO anho natural
# (no "YYYY/YY" como el resto) -- igual que eliteserien/brasileirao_serie_a
# en EXPERIMENTAL_CATALOG. Nunca hizo falta una lista propia tipo
# CALENDAR_YEAR_EXPERIMENTS: `update-auxiliary` siempre pasa la
# season_label habitual, y el "year" que usa la API es solo el primer
# trozo antes de "/", que sigue siendo el anho real correcto para
# ambas convenciones.
AUXILIARY_COMPETITIONS = tuple(AUXILIARY_CATALOG)
COMPETITIONS.update({code: entry[:2] for code, entry in AUXILIARY_CATALOG.items()})


def competition_scope_codes(scope):
    if scope == "experimental":
        return EXPERIMENTAL_COMPETITIONS
    if scope == "all":
        return (*PRIMARY_COMPETITIONS, *EXPERIMENTAL_COMPETITIONS)
    return PRIMARY_COMPETITIONS


def resolve_competition_id(db: Session, code: str) -> int:
    competition = db.query(Competition).filter_by(code=code).one_or_none()
    if competition is None:
        name, country = COMPETITIONS[code]
        tier = ("AUXILIARY" if code in AUXILIARY_CATALOG else
                "EXPERIMENTAL" if code in EXPERIMENTAL_CATALOG else "CORE")
        competition = Competition(code=code, name=name, country=country, tier=tier)
        db.add(competition)
        db.flush()
    elif code in (EUROPA_LEAGUE, CONFERENCE_LEAGUE) and competition.tier == "EXPERIMENTAL":
        competition.tier = "CORE"
    return competition.id


def resolve_season_id(db: Session, competition_id: int, label: str) -> int:
    season = (
        db.query(Season).filter_by(competition_id=competition_id, label=label).one_or_none()
    )
    if season is None:
        season = Season(competition_id=competition_id, label=label)
        db.add(season)
        db.flush()
    return season.id


__all__ = ["COMPETITIONS", "resolve_competition_id", "resolve_season_id", "season_label_from_date"]
