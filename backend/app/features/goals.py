"""Ensambla la tabla de features final usada por los modelos de goles.

Pipeline: matches (ancho) -> team_match_long -> form/home_away/rest ->
strength (sobre matches) -> merge de vuelta a ancho (home_*/away_*) ->
columnas de diferencia.

Este es el UNICO punto de entrada que deben usar entrenamiento y prediccion,
para garantizar que ambos ven exactamente las mismas features calculadas de
la misma forma (evita skew train/serving).
"""

from __future__ import annotations

import pandas as pd

from backend.app.features.base import build_team_match_long
from backend.app.features.form import FORM_STATS, compute_form_features
from backend.app.features.home_away import compute_home_away_split_features
from backend.app.features.rest import compute_rest_days
from backend.app.features.strength import compute_strength_features

# Ventana usada como feature "principal" de forma reciente (equilibrio entre
# reactividad y tamanho de muestra). Las demas ventanas quedan calculadas y
# disponibles pero no todas se usan por defecto en el modelo baseline.
PRIMARY_WINDOW = 5
HOME_AWAY_WINDOW = 10

DIFFERENCE_STATS = ["goals_for_avg_last5", "goals_against_avg_last5",
                     "shots_for_avg_last5"]


def build_match_feature_table(matches: pd.DataFrame) -> pd.DataFrame:
    """`matches`: una fila por partido (match_id, date, home_team_id,
    away_team_id, home_goals, away_goals, columnas home_*/away_* de stats).

    Devuelve una fila por partido con features home_/away_ + diferencias,
    lista para alimentar cualquier modelo (Poisson, Dixon-Coles, ML).
    """
    matches = matches.copy()
    matches["date"] = pd.to_datetime(matches["date"])

    # The reconciled total is a label. Keep it on the match table, away from
    # the team expansion that would otherwise prefix it with home_/away_.
    team_long = build_team_match_long(matches.drop(columns=["observed_total_corners"], errors="ignore"))
    team_long = compute_form_features(team_long)
    team_long = compute_home_away_split_features(team_long, window=HOME_AWAY_WINDOW)
    team_long = compute_rest_days(team_long)

    strength = compute_strength_features(
        matches[["match_id", "date", "home_team_id", "away_team_id", "home_goals", "away_goals"]]
    )

    # IMPORTANTE anti-leakage: `FORM_STATS` (goals_for, shots_for, corners_for,
    # yellow_cards_for, ...) son los nombres SIN ventana en team_long, es
    # decir, la estadistica CRUDA de ESE partido (conocida solo despues del
    # pitido final). Se excluyen todas aqui, no solo goals_for/against: solo
    # las derivadas via rolling con shift(1) (p.ej. "shots_for_avg_last5")
    # son features legitimas para predecir el propio partido. Se conservan
    # en `team_long` unicamente porque hacen falta para calcular, en OTROS
    # partidos futuros de ese equipo, esas mismas medias moviles.
    raw_stat_columns = set(FORM_STATS)
    feature_cols = [c for c in team_long.columns if c not in {
        "match_id", "team_id", "opponent_id", "date", "is_home",
        "competition_id", "season_id", "matchday", "referee_id",
        *raw_stat_columns,
    } and not c.endswith("_n_prior")]
    # nos quedamos tambien con *_n_prior para calcular data quality despues
    n_prior_cols = [c for c in team_long.columns if c.endswith("_n_prior")]

    home_view = team_long[team_long["is_home"]][["match_id", *feature_cols, *n_prior_cols]]
    home_view = home_view.rename(columns={c: f"home_{c}" for c in [*feature_cols, *n_prior_cols]})

    away_view = team_long[~team_long["is_home"]][["match_id", *feature_cols, *n_prior_cols]]
    away_view = away_view.rename(columns={c: f"away_{c}" for c in [*feature_cols, *n_prior_cols]})

    table = matches.merge(home_view, on="match_id", how="left")
    table = table.merge(away_view, on="match_id", how="left")
    table = table.merge(strength, on="match_id", how="left")

    for stat in DIFFERENCE_STATS:
        home_col, away_col = f"home_{stat}", f"away_{stat}"
        if home_col in table.columns and away_col in table.columns:
            table[f"{stat}_difference"] = table[home_col] - table[away_col]

    table["attack_strength_difference"] = table["home_attack_strength"] - table["away_defense_strength"]
    table["defense_strength_difference"] = table["away_attack_strength"] - table["home_defense_strength"]

    if "observed_total_corners" in matches:
        # Older artifacts may expect these names. Supply missing values,
        # never the final score of the same market.
        table["home_observed_total_corners"] = float("nan")
        table["away_observed_total_corners"] = float("nan")

    return table



# Estadisticas crudas DEL PROPIO PARTIDO (conocidas solo DESPUES del pitido
# final). `build_match_feature_table` las conserva en la tabla resultante
# porque vienen del dataframe `matches` de entrada (necesarias para poder
# calcular luego, en OTROS partidos, las features de forma via shift(1)).
# Pero NUNCA deben usarse como feature de ESTE partido: usar
# "home_shots_on_target" (el resultado real del partido a predecir) para
# predecir el propio partido es leakage severo, no una feature legitima.
# Las versiones legitimas son las derivadas via rolling con shift(1):
# "home_shots_on_target_for_avg_last5", etc. (estas SI se conservan).
RAW_MATCH_DAY_STAT_COLUMNS = {
    "home_shots", "away_shots",
    "home_shots_on_target", "away_shots_on_target",
    "home_corners", "away_corners", "observed_total_corners",
    "home_observed_total_corners", "away_observed_total_corners",
    "home_fouls", "away_fouls",
    "home_yellow_cards", "away_yellow_cards",
    "home_red_cards", "away_red_cards",
    "home_xg", "away_xg",
}


def feature_columns(table: pd.DataFrame) -> list[str]:
    """Lista de columnas numericas de features (excluye ids/goles/metadatos
    Y las estadisticas crudas del propio partido, ver RAW_MATCH_DAY_STAT_COLUMNS).

    Causa raiz real (incidencia de corners, 2026-12-01, partido 30243):
    las columnas `*_n_prior` (cuantas observaciones previas respaldan
    cada media -- ver linea 67/68 de este fichero) se conservan en la
    tabla A PROPOSITO para calcular `data_quality`/incertidumbre
    despues (ver prediction/data_quality.py, prediction/uncertainty.py
    -- ambos las leen directamente de la fila, nunca via esta funcion),
    pero hasta ahora SI se devolvian aqui, asi que todos los modelos
    (TotalCountPoissonModel de corners/tarjetas, el Poisson/ML de goles,
    el clasificador multinomial, gradient boosting) las usaban tambien
    como ENTRADA de regresion. Son contadores de muestra, no una senhal
    causal del resultado -- y, al ser un recuento ACUMULATIVO (crece
    sin limite con mas temporadas registradas), un equipo con mucho
    historial (p.ej. Shanghai SIPG) se convierte en un valor atipico
    extremo en z-score frente al resto del dataset de entrenamiento,
    aunque el valor en si no tenga nada de raro futbolisticamente.
    Confirmado con el calculo real: `away_red_cards_against_n_prior`/
    `away_red_cards_for_n_prior` (z-score +23, valor crudo=42) aportaban
    +0.54 al log(lambda) del partido 30243 -- una parte sustancial del
    log(lambda)=3.45 (lambda=31.5) que disparo la incidencia."""
    excluded = {
        "match_id", "provider", "provider_id", "competition_id", "season_id",
        "matchday", "date", "home_team_id", "away_team_id", "referee_id",
        "home_goals", "away_goals", "home_goals_ht", "away_goals_ht", "status",
        *RAW_MATCH_DAY_STAT_COLUMNS,
    }
    return [c for c in table.columns if c not in excluded and not c.endswith("_n_prior")
            and table[c].dtype.kind in "fi"]
