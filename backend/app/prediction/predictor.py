"""Orquesta: features -> modelo(s) -> probabilidad -> mercado -> edge -> confianza.

Funcion pura (no toca la BD) para poder testear sin infra y para que
entrenamiento/backtesting/prediccion en produccion compartan exactamente la
misma logica.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from backend.app.models.base import GoalsModel
from backend.app.models.calibration.corners import correct_probability
from backend.app.models.goals.ml_classifier import MarketClassifierModel
from backend.app.prediction.confidence import ConfidenceInputs, confidence_score
from backend.app.prediction.data_quality import compute_data_quality
from backend.app.prediction.edge import compute_edge, compute_expected_value
from backend.app.prediction.explanation import explain_logistic_pipeline, explain_statistical_inputs
from backend.app.prediction.fair_odds import fair_odds
from backend.app.prediction.market_labels import (
    MARKET_DEFINITIONS,
    renormalize_mutually_exclusive_groups,
)
from backend.app.prediction.probability import market_probabilities
from backend.app.prediction.secondary_markets import (
    SECONDARY_MARKET_DEFINITIONS,
    TotalCountPoissonModel,
)
from backend.app.prediction.shap_explanation import explain_lightgbm_estimator
from backend.app.prediction.uncertainty import compute_uncertainty_interval

# "home_xg_for_avg_last5"/"away_xg_for_avg_last5" quitados a proposito
# (pedido del usuario, ver features/form.py): nunca existieron de verdad
# (ninguna fuente trae xG), asi que llevaban desde siempre restando
# artificialmente 2 de 6 al numerador de completeness_score sin que
# faltara ningun dato real -- quitarlos hace el score mas preciso, no
# solo mas silencioso.
KEY_FEATURES_FOR_QUALITY = [
    "home_goals_for_avg_last5",
    "away_goals_for_avg_last5",
    "home_attack_strength",
    "away_attack_strength",
]
# Incidencia 2026-12-01 (partido 30243): usar las de arriba (goles) para
# el mercado de CORNERS hacia que `data_quality`/`confidence` no dijeran
# nada sobre cuantos partidos con dato real de corners respaldaban la
# prediccion -- justo el 2/10 de cobertura real que reporto el usuario,
# invisible en un data_quality=0.90 calculado sobre goles.
KEY_FEATURES_FOR_CORNERS_QUALITY = [
    "home_corners_for_avg_last5",
    "away_corners_for_avg_last5",
]
CORNERS_N_PRIOR_COLUMNS = ("home_corners_for_n_prior", "away_corners_for_n_prior")


@dataclass
class MarketPredictionOutput:
    match_id: int
    market: str
    model_probability: float
    fair_odds: float
    market_probability: float | None
    market_odds: float | None
    vig_removed: bool | None
    edge: float | None
    expected_value: float | None
    confidence: float
    data_quality: float
    explanation: list[dict]
    market_probability_source: str | None = None
    bookmakers_count: int | None = None
    bookmakers_used: int | None = None
    market_odds_min: float | None = None
    market_odds_max: float | None = None
    market_odds_median: float | None = None
    market_odds_average: float | None = None
    calibrated_probability: float | None = None
    uncertainty_low: float | None = None
    uncertainty_high: float | None = None
    risk_adjusted_expected_value: float | None = None
    calibration_source: str | None = None


def apply_coherent_calibration(outputs, config):
    """Apply the validated policy only to artifacts that opt into the new format."""
    from collections import defaultdict

    from backend.app.models.calibration.coherent import corrected_forecasts

    by_match = defaultdict(dict)
    for row in outputs:
        by_match[row.match_id][row.market] = row
    for rows in by_match.values():
        probabilities = corrected_forecasts(
            {m: row.model_probability for m, row in rows.items()},
            {m: row.calibrated_probability for m, row in rows.items()},
            config.get("temperature"),
        )
        for market, (probability, source) in probabilities.items():
            row = rows[market]
            if source == "validated_marginal" and market.startswith("corners_"):
                # The coherent under inherits the method used for its over.
                over_market = market.replace("corners_under_", "corners_over_", 1)
                marginal = rows.get(over_market)
                if marginal and marginal.calibration_source:
                    source = marginal.calibration_source
            if source == "original_derived_1x2":
                row.model_probability = probability
                row.fair_odds = float(fair_odds(probability))
                row.edge = compute_edge(probability, row.market_probability)
                row.expected_value = compute_expected_value(probability, row.market_odds)
            row.calibrated_probability = probability if not source.startswith("original") else None
            row.calibration_source = source
    return outputs


def apply_corner_survival_correction(outputs, artifact):
    """Aplica `corner_survival` (auditoria v2.8.2) -- la UNICA correccion
    monotona compartida por las 4 lineas de corners
    (`models/calibration/corners.py`) -- SOLO a los mercados
    `corners_over_*` cuya eleccion guardada en el artefacto
    (`corner_calibration_choice`, decidida en `model_service.py`
    comparando de verdad contra el calibrador isotonico generico, nunca
    asumida) sea `"corner_survival"`. REEMPLAZA `calibrated_probability`
    -- nunca la combina con el isotonico, porque ese mercado ya se retiro
    de `calibrators` en `model_service.py` precisamente para que esto sea
    un reemplazo, no una doble calibracion. `corners_under_9_5` se deja
    intacto aqui a proposito: `apply_coherent_calibration` (llamada justo
    despues en `_predict_fixture_markets`) ya lo recalcula como
    `1 - corners_over_9_5` a partir del valor YA corregido, reusando la
    coherencia over/under que ya existia (`coherent.py::COMPLEMENTS`) en
    vez de duplicarla aqui."""
    choice = artifact.get("corner_calibration_choice") or {}
    params = artifact.get("corner_survival")
    if not params:
        return outputs
    for row in outputs:
        if choice.get(row.market) != "corner_survival":
            continue
        row.calibrated_probability = float(correct_probability(row.model_probability, params, under=False))
        row.calibration_source = params.get("version", "corner_survival")
    return outputs


def predict_markets_for_table(
    table: pd.DataFrame,
    statistical_model: GoalsModel,
    ml_model: MarketClassifierModel | None = None,
    ensemble_weights: dict[str, float] | None = None,
    calibration_errors: dict[str, float] | None = None,
    market_quotes: dict[tuple[int, str], dict] | None = None,
    calibrators: dict[str, object] | None = None,
) -> list[MarketPredictionOutput]:
    """`market_quotes`: opcional, {(match_id, market_key): {"market_probability", "market_odds", "vig_removed"}}.

    `calibrators`: opcional, {market_key: objeto con `.transform(np.ndarray) -> np.ndarray`}
    (ver models/calibration/calibrators.py), ajustado en el holdout de
    entrenamiento (nunca sobre estos mismos datos). Si no se provee para un
    mercado, `calibrated_probability` queda `None` en vez de inventarse.
    """
    stat_probs = market_probabilities(statistical_model, table)
    ml_probs = ml_model.predict_market_probabilities(table) if ml_model is not None else {}

    # PASO 1: probabilidad "cruda" del ensemble por mercado (posiblemente
    # inconsistente entre mercados mutuamente excluyentes -- ver
    # market_labels.py::MUTUALLY_EXCLUSIVE_GROUPS para la raiz del problema).
    p_model_by_market: dict[str, np.ndarray] = {}
    model_agreement_by_market: dict[str, np.ndarray] = {}
    for market_key in MARKET_DEFINITIONS:
        p_stat = stat_probs[market_key]
        p_ml = ml_probs.get(market_key)

        if p_ml is not None and ensemble_weights and market_key in ensemble_weights:
            w = ensemble_weights[market_key]
            p_model_by_market[market_key] = w * p_stat + (1 - w) * p_ml
            model_agreement_by_market[market_key] = 1.0 - np.abs(p_stat - p_ml)
        else:
            p_model_by_market[market_key] = p_stat
            model_agreement_by_market[market_key] = np.full(len(table), np.nan)

    # PASO 2: forzar que los grupos mutuamente excluyentes vuelvan a sumar 1
    # (correccion de raiz documentada en market_labels.py, no un parche de UI).
    p_model_by_market = renormalize_mutually_exclusive_groups(p_model_by_market)

    outputs: list[MarketPredictionOutput] = []
    for market_key in MARKET_DEFINITIONS:
        p_model = p_model_by_market[market_key]
        model_agreement = model_agreement_by_market[market_key]
        calibration_error = (calibration_errors or {}).get(market_key)
        calibrator = (calibrators or {}).get(market_key)
        calibrated_probs = (
            calibrator.transform(np.asarray(p_model, dtype=float))
            if calibrator is not None
            else None
        )

        for i, (_, row) in enumerate(table.iterrows()):
            quote = (market_quotes or {}).get((row["match_id"], market_key))
            market_probability = quote["market_probability"] if quote else None
            market_odds = quote["market_odds"] if quote else None
            vig_removed = quote.get("vig_removed") if quote else None
            bookmakers_used = quote.get("bookmakers_used") if quote else None

            data_quality = compute_data_quality(row, KEY_FEATURES_FOR_QUALITY)
            agreement = model_agreement[i] if not np.isnan(model_agreement[i]) else None
            n_prior_avg = np.nanmean(
                [
                    row.get("home_goals_for_n_prior", np.nan),
                    row.get("away_goals_for_n_prior", np.nan),
                ]
            )
            sample_size_score = float(np.clip((n_prior_avg or 0) / 10.0, 0.0, 1.0))

            confidence = confidence_score(
                ConfidenceInputs(
                    calibration_error=calibration_error,
                    sample_size_score=sample_size_score,
                    model_agreement=agreement,
                    data_quality=data_quality,
                    bookmakers_used=bookmakers_used,
                )
            )

            if ml_model is not None and market_key in ml_model.pipelines_:
                pipeline = ml_model.pipelines_[market_key]
                if hasattr(pipeline, "named_steps"):
                    # class_label/invert: solo los modelos que comparten un
                    # pipeline entre varios mercados (clasificador conjunto
                    # por grupo, ver models/goals/multinomial_classifier.py
                    # y models/goals/model_selection.py) exponen estos
                    # metodos; el resto (MarketClassifierModel) usa los
                    # valores por defecto, comportamiento idéntico al de antes.
                    label_getter = getattr(ml_model, "class_label_for_explanation", lambda _k: None)
                    invert_getter = getattr(ml_model, "invert_for_market", lambda _k: False)
                    explanation = explain_logistic_pipeline(
                        pipeline,
                        ml_model.feature_cols_,
                        row,
                        class_label=label_getter(market_key),
                        invert=invert_getter(market_key),
                    )
                else:
                    # Sin `named_steps`: es un estimator LightGBM "pelado"
                    # (ver models/goals/gradient_boosting.py), sin coef_
                    # lineales que explicar -- se usa SHAP en su lugar.
                    explanation = explain_lightgbm_estimator(pipeline, ml_model.feature_cols_, row)
            else:
                explanation = explain_statistical_inputs(row)

            uncertainty_low, uncertainty_high = compute_uncertainty_interval(
                float(p_model[i]), n_prior_avg, agreement
            )

            outputs.append(
                MarketPredictionOutput(
                    match_id=int(row["match_id"]),
                    market=market_key,
                    model_probability=float(p_model[i]),
                    fair_odds=float(fair_odds(p_model[i])),
                    market_probability=market_probability,
                    market_odds=market_odds,
                    vig_removed=vig_removed,
                    edge=compute_edge(float(p_model[i]), market_probability),
                    expected_value=compute_expected_value(float(p_model[i]), market_odds),
                    risk_adjusted_expected_value=compute_expected_value(
                        uncertainty_low, market_odds
                    ),
                    confidence=confidence,
                    data_quality=data_quality,
                    explanation=explanation,
                    market_probability_source=(
                        quote.get("market_probability_source") if quote else None
                    ),
                    bookmakers_count=quote.get("bookmakers_count") if quote else None,
                    bookmakers_used=bookmakers_used,
                    market_odds_min=quote.get("market_odds_min") if quote else None,
                    market_odds_max=quote.get("market_odds_max") if quote else None,
                    market_odds_median=quote.get("market_odds_median") if quote else None,
                    market_odds_average=quote.get("market_odds_average") if quote else None,
                    calibrated_probability=(
                        float(calibrated_probs[i]) if calibrated_probs is not None else None
                    ),
                    uncertainty_low=uncertainty_low,
                    uncertainty_high=uncertainty_high,
                )
            )
    return outputs


def predict_secondary_markets_for_table(
    table: pd.DataFrame,
    corners_model: TotalCountPoissonModel,
    market_quotes: dict[tuple[int, str], dict] | None = None,
    calibrators: dict | None = None,
) -> list[MarketPredictionOutput]:
    """Mercado de corners (seccion 18/19). `market_quotes`: igual forma
    que en `predict_markets_for_table` — opcional, porque las fuentes
    principales de datos no traen estas cuotas (The Odds API no las
    ofrece, ver docs/data_sources.md); si se proveen (p.ej. via
    API-Football), se usan igual que en goles. Sin ellas,
    `market_probability`/`edge` quedan `None` explicitamente en vez de
    inventar un valor.

    Tarjetas se quito del todo (pedido real del usuario): ninguna casa
    agregada por API-Football ofrece ese mercado para estas ligas -- ver
    docstring de secondary_markets.py.
    """
    outputs: list[MarketPredictionOutput] = []
    for model in (corners_model,):
        probs_by_market = model.predict_market_probabilities(table)
        # Fijado por la MISMA llamada de arriba (incidencia 2026-12-01):
        # que fila de `table` extrapolo mas alla de `lambda_cap_` -- ver
        # secondary_markets.py::predict_market_probabilities. Alineado 1:1
        # con las filas de `table` (nunca con `probs`, que es por mercado).
        extrapolated_rows = getattr(model, "last_extrapolated_", None)
        for market_key, probs in probs_by_market.items():
            calibrator = (calibrators or {}).get(market_key)
            calibrated = calibrator.transform(np.asarray(probs)) if calibrator is not None else None
            for i, (_, row) in enumerate(table.iterrows()):
                quote = (market_quotes or {}).get((row["match_id"], market_key))
                market_probability = quote["market_probability"] if quote else None
                market_odds = quote["market_odds"] if quote else None
                bookmakers_used = quote.get("bookmakers_used") if quote else None
                is_extrapolated = bool(extrapolated_rows[i]) if extrapolated_rows is not None else False

                data_quality = compute_data_quality(
                    row, KEY_FEATURES_FOR_CORNERS_QUALITY, CORNERS_N_PRIOR_COLUMNS
                )
                n_prior_avg = np.nanmean(
                    [row.get(CORNERS_N_PRIOR_COLUMNS[0], np.nan), row.get(CORNERS_N_PRIOR_COLUMNS[1], np.nan)]
                )
                sample_size_score = float(np.clip((n_prior_avg or 0) / 10.0, 0.0, 1.0))
                # Una lambda extrapolada (mas alla de lo que el propio
                # entrenamiento respalda) se trata igual que la maxima
                # discrepancia posible entre submodelos: nunca se sirve
                # con la confianza normal ni con el intervalo de
                # incertidumbre normal -- reutiliza EXACTAMENTE el mismo
                # mecanismo de `model_agreement` que ya existia para
                # cuando dos modelos no coinciden, en vez de un sistema
                # de penalizacion aparte.
                model_agreement = 0.0 if is_extrapolated else None
                confidence = confidence_score(
                    ConfidenceInputs(
                        calibration_error=None,
                        sample_size_score=sample_size_score,
                        model_agreement=model_agreement,
                        data_quality=data_quality,
                        bookmakers_used=bookmakers_used,
                    )
                )
                explanation = explain_logistic_pipeline(model.pipeline_, model.feature_cols_, row)
                if is_extrapolated:
                    explanation = [{
                        "feature": "lambda_extrapolation", "display_name": "Extrapolación detectada",
                        "contribution": None, "direction": "extrapolation_warning", "raw_value": None,
                    }, *explanation]
                uncertainty_low, uncertainty_high = compute_uncertainty_interval(
                    float(probs[i]), n_prior_avg, model_agreement=model_agreement
                )
                outputs.append(
                    MarketPredictionOutput(
                        match_id=int(row["match_id"]),
                        market=market_key,
                        model_probability=float(probs[i]),
                        calibrated_probability=float(calibrated[i]) if calibrated is not None else None,
                        fair_odds=float(fair_odds(probs[i])),
                        market_probability=market_probability,
                        market_odds=market_odds,
                        vig_removed=(
                            quote.get("market_probability_source", "").endswith("no_vig")
                            if quote
                            else None
                        ),
                        edge=compute_edge(float(probs[i]), market_probability),
                        expected_value=compute_expected_value(float(probs[i]), market_odds),
                        risk_adjusted_expected_value=compute_expected_value(
                            uncertainty_low, market_odds
                        ),
                        confidence=confidence,
                        data_quality=data_quality,
                        explanation=explanation,
                        market_probability_source=(
                            quote.get("market_probability_source") if quote else None
                        ),
                        bookmakers_count=quote.get("bookmakers_count") if quote else None,
                        bookmakers_used=bookmakers_used,
                        market_odds_min=quote.get("market_odds_min") if quote else None,
                        market_odds_max=quote.get("market_odds_max") if quote else None,
                        market_odds_median=quote.get("market_odds_median") if quote else None,
                        market_odds_average=quote.get("market_odds_average") if quote else None,
                        uncertainty_low=uncertainty_low,
                        uncertainty_high=uncertainty_high,
                    )
                )
    return outputs
