"""Regresion del incidente real de 2026-12-01 (v3.1 fase 2): el primer
ciclo del scheduler tras anhadir "copa_del_rey" a EXPERIMENTAL_COMPETITIONS
lo proceso con el entrenador generico por-liga (Dixon-Coles), creando un
ModelVersion y 420 Predictions sin sentido estadistico para una cup que
mezcla La Liga con Segunda RFEF en el mismo pool de ratings. Se limpio a
mano y se anhadio el guard `CROSS_CATEGORY_COMPETITIONS` en
`experimental_leagues.refresh_experiment`. Estos tests impiden que una
competicion cruzada entre categorias vuelva a pasar por ese pipeline, sin
tocar red real (todo lo que golpea la API o el motor de rating se stubea)."""

from unittest import mock

from backend.app.services import experimental_leagues


def test_cross_category_competition_never_reaches_the_generic_trainer():
    """copa_del_rey (y cualquier otra CROSS_CATEGORY_COMPETITIONS) debe
    desviarse SIEMPRE al motor dedicado -- train_due/
    generate_predictions_for_competition nunca deben ejecutarse para
    ella, bajo ningun camino de codigo."""
    assert "copa_del_rey" in experimental_leagues.CROSS_CATEGORY_COMPETITIONS

    with mock.patch.object(experimental_leagues, "import_league",
                            return_value={"competition": "copa_del_rey", "status": "imported",
                                          "fixtures_refreshed": {}, "statistics_updated": 0}) as m_import, \
         mock.patch.object(experimental_leagues, "refresh_live_odds", return_value=3) as m_odds, \
         mock.patch("backend.app.services.cross_category_predictions.generate_cross_category_predictions",
                    return_value=[1, 2, 3]) as m_cross, \
         mock.patch("backend.app.services.continuous_learning.train_due") as m_train, \
         mock.patch("backend.app.services.prediction_service.generate_predictions_for_competition") as m_generate:
        report = experimental_leagues.refresh_experiment(db=mock.Mock(), code="copa_del_rey")

    m_import.assert_called_once()
    m_odds.assert_called_once()
    m_cross.assert_called_once()
    m_train.assert_not_called()
    m_generate.assert_not_called()
    assert report["training"][0]["status"] == "cross_category_engine"
    assert report["forecasts"] == 3


def test_ordinary_experimental_competition_still_uses_the_generic_trainer():
    """Control negativo: una liga experimental NORMAL (no cruzada entre
    categorias) debe seguir pasando por train_due/
    generate_predictions_for_competition exactamente como antes -- el
    guard no debe desviar nada que no este en CROSS_CATEGORY_COMPETITIONS."""
    assert "championship" not in experimental_leagues.CROSS_CATEGORY_COMPETITIONS

    with mock.patch.object(experimental_leagues, "import_league",
                            return_value={"competition": "championship", "status": "imported",
                                          "fixtures_refreshed": {}, "statistics_updated": 0}), \
         mock.patch.object(experimental_leagues, "refresh_live_odds", return_value=0), \
         mock.patch("backend.app.services.cross_category_predictions.generate_cross_category_predictions") as m_cross, \
         mock.patch("backend.app.services.continuous_learning.train_due", return_value=[]) as m_train, \
         mock.patch("backend.app.services.evaluation_service.settle_finished_predictions", return_value=0), \
         mock.patch("backend.app.services.prediction_service.generate_predictions_for_competition",
                    return_value=[]) as m_generate:
        experimental_leagues.refresh_experiment(db=mock.Mock(), code="championship")

    m_train.assert_called_once()
    m_generate.assert_called_once()
    m_cross.assert_not_called()
