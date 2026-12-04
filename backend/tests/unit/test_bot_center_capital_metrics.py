import datetime as dt
import math

import pytest

from backend.app.services import adaptive_capital as cai
from backend.app.services import bot_center_capital_metrics as metrics


def _obs(match_id, kickoff, won, stake, profit):
    opportunity = cai.Opportunity(match_id, "laliga", "over_2_5", kickoff, .6, 1.8)
    return cai.Observation(opportunity, kickoff + dt.timedelta(hours=2), won, stake, profit)


def test_betting_day_moves_an_early_morning_match_to_the_previous_evening():
    """Partido real reportado por el usuario: Brasil a la 01:30 hora de
    Madrid debe caer en la jornada de la tarde/noche anterior, no abrir
    una jornada nueva, con el corte por defecto a las 06:00."""
    kickoff_utc = dt.datetime(2026, 12, 4, 0, 30)  # 01:30 Madrid (CET, sin DST en diciembre)
    assert metrics.betting_day(kickoff_utc) == dt.date(2026, 12, 3)


def test_betting_day_keeps_a_daytime_match_on_the_same_calendar_day():
    kickoff_utc = dt.datetime(2026, 12, 4, 17, 0)  # 18:00 Madrid
    assert metrics.betting_day(kickoff_utc) == dt.date(2026, 12, 4)


def test_betting_day_cutoff_is_configurable():
    kickoff_utc = dt.datetime(2026, 12, 4, 0, 30)  # 01:30 Madrid
    assert metrics.betting_day(kickoff_utc, cutoff_hours=0) == dt.date(2026, 12, 4)


def test_jornada_blocks_groups_in_real_chronological_order_without_reordering():
    day1 = dt.datetime(2026, 12, 4, 17, 0)
    day1b = dt.datetime(2026, 12, 4, 19, 0)
    day2 = dt.datetime(2026, 12, 5, 17, 0)
    observations = [_obs(1, day1, True, 100, 80), _obs(2, day1b, False, 100, -100), _obs(3, day2, True, 100, 80)]
    blocks = metrics.jornada_blocks(observations)
    assert len(blocks) == 2
    assert [row.opportunity.match_id for row in blocks[0]] == [1, 2]
    assert [row.opportunity.match_id for row in blocks[1]] == [3]


def test_effective_sample_size_counts_distinct_matches_and_jornadas_not_decisions():
    day1 = dt.datetime(2026, 12, 4, 17, 0)
    day2 = dt.datetime(2026, 12, 5, 17, 0)
    observations = [_obs(1, day1, True, 100, 80), _obs(1, day1, True, 100, 80), _obs(2, day2, True, 100, 80)]
    sample = metrics.effective_sample_size(observations)
    assert sample == {"settled_selections": 3, "distinct_matches": 2, "distinct_jornadas": 2}


def test_insufficient_sample_flags_below_either_threshold():
    few = [_obs(i, dt.datetime(2026, 12, 4, 17, 0) + dt.timedelta(days=i), True, 100, 80) for i in range(5)]
    assert metrics.insufficient_sample(few) is True
    assert metrics.insufficient_sample([]) is True


def test_drawdown_series_tracks_current_drawdown_and_time_underwater():
    """Caso a mano: +100, -150, +50 en tres jornadas distintas. El pico
    (100) ocurre en la primera jornada; el drawdown MAXIMO es 150 (de
    pico 100 a -50); el drawdown ACTUAL al final es 100 (de pico 100 a 0),
    y hay 2 apuestas y 2 jornadas desde ese pico."""
    day0, day1, day2 = (dt.datetime(2026, 12, 4 + i, 17, 0) for i in range(3))
    observations = [_obs(1, day0, True, 100, 100), _obs(2, day1, False, 100, -150), _obs(3, day2, True, 100, 50)]
    series = metrics.drawdown_series(observations)
    assert series["max_drawdown_cents"] == 150
    assert series["current_drawdown_cents"] == 100
    assert series["bets_since_peak"] == 2
    assert series["jornadas_since_peak"] == 2


def test_drawdown_series_is_none_safe_without_observations():
    series = metrics.drawdown_series([])
    assert series["current_drawdown_cents"] is None
    assert series["bets_since_peak"] is None


def test_exposure_metrics_uses_available_plus_committed_as_the_bankroll_base():
    """Caso a mano: banca base 900 en ambas filas (nunca cambia el
    denominador salvo que el bot lo reporte distinto). Fila 1: 0 ya
    comprometido + 100 de esta apuesta = 100/900. Fila 2: 200 ya
    comprometido + 100 = 300/900."""
    day = dt.datetime(2026, 12, 4, 17, 0)
    rows = [(day, 900, 0, 100, 80, day), (day, 700, 200, 100, -100, day)]
    result = metrics.exposure_metrics(rows)
    assert result["max_exposure"] == pytest.approx(300 / 900)
    assert result["avg_exposure"] == pytest.approx((100 / 900 + 300 / 900) / 2)
    assert result["worst_jornada_exposure"] == pytest.approx(300 / 900)


def test_exposure_metrics_skips_rows_without_a_positive_bankroll_base():
    day = dt.datetime(2026, 12, 4, 17, 0)
    rows = [(day, 0, 0, 0, 0, day)]
    result = metrics.exposure_metrics(rows)
    assert result == {"max_exposure": None, "avg_exposure": None, "worst_jornada_exposure": None}


def test_log_growth_compounds_over_the_real_bankroll_and_sums_within_a_jornada():
    """Caso a mano: dos apuestas el mismo dia sobre banca base 900:
    ln(1+100/900) + ln(1-50/900) -- la jornada es la suma, no la media de
    las apuestas."""
    day = dt.datetime(2026, 12, 4, 17, 0)
    rows = [(day, 900, 0, 100, 100, day), (day, 900, 0, 100, -50, day)]
    result = metrics.log_growth(rows)
    g1, g2 = math.log(1 + 100 / 900), math.log(1 - 50 / 900)
    assert result["mean_log_growth_per_bet"] == pytest.approx((g1 + g2) / 2)
    assert result["mean_log_growth_per_jornada"] == pytest.approx(g1 + g2)


def test_log_growth_is_none_safe_without_rows():
    assert metrics.log_growth([]) == {"mean_log_growth_per_bet": None, "mean_log_growth_per_jornada": None}
