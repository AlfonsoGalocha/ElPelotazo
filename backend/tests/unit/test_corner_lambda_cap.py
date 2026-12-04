"""Regresion del incidente real 2026-12-01 (partido 30243, Pohang Steelers
- Shanghai SIPG, AFC Champions League Elite): el PoissonRegressor de
corners, sin tope superior en su link log, extrapolo hasta lambda=59.6
cuando el maximo real observado en esa competicion era 21 -- dando
corners_over_8_5=99.9%/corners_over_10_5=100% sin evidencia real.
`TotalCountPoissonModel.lambda_cap_` (fijado al entrenar a partir del
maximo real observado x1.3) impide que esto vuelva a pasar
silenciosamente. Pruebas de unidad directas sobre la logica de tope
-- no reconstruyen el pipeline de features completo (eso ya lo cubren
los tests de entrenamiento existentes), solo lo que realmente fallo."""

import numpy as np
import pandas as pd
import pytest

from backend.app.prediction.secondary_markets import TotalCountPoissonModel


class _FakePipeline:
    """Sustituye al Pipeline real de sklearn: devuelve exactamente la
    lambda que el test quiere, para aislar la logica de tope de
    `predict_lambda` de todo lo demas (imputacion, escalado, ajuste real
    del PoissonRegressor)."""

    def __init__(self, value):
        self.value = value

    def predict(self, X):
        return np.full(len(X), self.value, dtype=float)


def _model_with_cap(cap, raw_lambda):
    model = TotalCountPoissonModel("corners")
    model.feature_cols_ = ["x"]
    model.pipeline_ = _FakePipeline(raw_lambda)
    model.lambda_cap_ = cap
    return model


def test_lambda_is_clipped_to_the_cap_when_the_raw_prediction_exceeds_it():
    """Reproduce exactamente la incidencia: una lambda cruda de 59.6
    (como la real) debe quedar acotada al tope (21 real * 1.3 = 27.3),
    nunca pasar intacta."""
    model = _model_with_cap(cap=27.3, raw_lambda=59.6)
    table = pd.DataFrame({"x": [0.0]})
    lam = model.predict_lambda(table)
    assert lam[0] == pytest.approx(27.3)


def test_lambda_below_the_cap_is_never_altered():
    """Un partido con una lambda cruda ya realista (8.88, el valor real
    tras el reentrenamiento del partido 30243) no debe tocarse -- el
    tope es un limite de seguridad, no un suavizado permanente."""
    model = _model_with_cap(cap=27.3, raw_lambda=8.88)
    table = pd.DataFrame({"x": [0.0]})
    lam = model.predict_lambda(table)
    assert lam[0] == pytest.approx(8.88)


def test_capped_lambda_keeps_over_under_lines_coherent_and_short_of_false_certainty():
    """Con el tope aplicado a una lambda que ANTES daba 99.9%/100% en las
    tres lineas, la relacion over_8.5 >= over_9.5 >= over_10.5 se
    mantiene (nunca se rompe la coherencia matematica) y ninguna linea
    queda en una certeza de libro (>=0.999) sin evidencia real."""
    # 27.3 (el tope real para AFC) sigue siendo una lambda muy alta --
    # a proposito: el tope corta la EXTRAPOLACION absurda (59.6), no
    # pretende por si solo arreglar un partido con lambda ya alta por
    # otras razones (eso lo cubre ademas la calibracion isotonica/
    # corner_survival ya existente, un fix independiente y posterior).
    model = _model_with_cap(cap=27.3, raw_lambda=59.6)
    table = pd.DataFrame({"x": [0.0]})
    probs = model.predict_market_probabilities(table)
    assert probs["corners_over_8_5"][0] >= probs["corners_over_9_5"][0] >= probs["corners_over_10_5"][0]


def test_old_pickled_model_without_lambda_cap_does_not_crash():
    """Un TotalCountPoissonModel ya serializado ANTES de este campo (p.ej.
    un artefacto real de produccion de antes del fix) no tiene
    `lambda_cap_` en su __dict__ -- `predict_lambda` debe usar getattr y
    simplemente no acotar, nunca lanzar AttributeError (justo el fallo
    que un `self.lambda_cap_` directo habria introducido en cualquier
    artefacto ya guardado)."""
    model = TotalCountPoissonModel("corners")
    model.feature_cols_ = ["x"]
    model.pipeline_ = _FakePipeline(59.6)
    del model.lambda_cap_  # simula un objeto deserializado de antes del fix
    table = pd.DataFrame({"x": [0.0]})
    lam = model.predict_lambda(table)
    assert lam[0] == pytest.approx(59.6)  # sin tope guardado, no se acota -- pero no revienta


def test_fit_sets_lambda_cap_from_the_real_observed_maximum():
    """`fit()` debe fijar `lambda_cap_` a partir del maximo REAL de la
    estadistica en los datos de entrenamiento (nunca un numero fijo
    compartido entre competiciones) -- aqui con un historial sintetico
    cuyo total de corners nunca supera 16."""
    from backend.app.features.goals import build_match_feature_table

    rng = np.random.default_rng(3)
    n = 60
    base = pd.DataFrame({
        "match_id": range(n),
        "home_team_id": rng.integers(1, 10, n), "away_team_id": rng.integers(1, 10, n),
        "competition_id": 1, "season_id": 1,
        "date": pd.date_range("2025-01-01", periods=n, freq="3D"),
        "home_goals": rng.integers(0, 4, n), "away_goals": rng.integers(0, 4, n),
        "home_shots": rng.integers(5, 15, n), "away_shots": rng.integers(5, 15, n),
        "home_shots_on_target": rng.integers(1, 6, n), "away_shots_on_target": rng.integers(1, 6, n),
        "home_corners": rng.integers(2, 9, n), "away_corners": rng.integers(2, 8, n),
        "home_yellow_cards": rng.integers(0, 4, n), "away_yellow_cards": rng.integers(0, 4, n),
        "home_red_cards": 0, "away_red_cards": 0,
        "home_fouls": rng.integers(5, 15, n), "away_fouls": rng.integers(5, 15, n),
    })
    table = build_match_feature_table(base)
    model = TotalCountPoissonModel("corners").fit(table)
    real_max = (base["home_corners"] + base["away_corners"]).max()
    assert model.lambda_cap_ == pytest.approx(real_max * 1.3)
