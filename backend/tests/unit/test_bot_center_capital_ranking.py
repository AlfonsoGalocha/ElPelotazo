"""Comparacion justa de metodos de capital (Fase 6, Parte 2). Mismo estilo
que `test_bot_center_arena.py`: BD real, motor real (`capture_bot_center_due`/
`settle_bot_center_due`), nunca datos inventados a mano."""

import math
from datetime import timedelta

from backend.app.services.bot_center_capital_ranking import (
    EXPOSURE_TIERS, exposure_tier, insufficient_sample_warning, multiple_comparison_warning,
    progression_after_loss, progression_warning, rank_capital_methods,
)
from backend.app.services.bot_center_engine import capture_bot_center_due, create_bot, start_bot
from backend.app.services.bot_center_supervisor import correlation_adjustment
from backend.tests.unit.test_bot_center import NOW, capture_for, decision, make_league, make_match


def test_exposure_tier_boundaries():
    assert exposure_tier(None) is None
    assert exposure_tier(0.0) == "<5%"
    assert exposure_tier(0.049) == "<5%"
    assert exposure_tier(0.05) == "5-10%"
    assert exposure_tier(0.099) == "5-10%"
    assert exposure_tier(0.10) == "10-20%"
    assert exposure_tier(0.25) == ">20%"
    assert [name for name, *_ in EXPOSURE_TIERS] == ["<5%", "5-10%", "10-20%", ">20%"]


def test_progression_after_loss_detects_a_systematic_rise_in_stake():
    """Caso a mano: tras cada perdida, la apuesta siguiente sube muy por
    encima de la media tras un acierto -- comportamiento tipo martingala,
    detectado por DATOS (nunca por nombre de metodo, ver capital_methods.py:
    ningun metodo real de hoy escala tras perder)."""
    stake_after_win, stake_after_loss = 1000, 4000
    profits = [-500 if i % 2 == 0 else 300 for i in range(12)]
    stakes = [1000] + [stake_after_loss if profits[i - 1] < 0 else stake_after_win for i in range(1, 12)]
    rows = [(NOW, 50000, 0, stakes[i], profits[i], NOW) for i in range(12)]
    result = progression_after_loss(rows, min_pairs=1)
    assert result["detected"] is True
    assert result["mean_stake_after_loss_cents"] > result["mean_stake_after_win_cents"]


def test_progression_after_loss_never_fires_on_a_flat_stake():
    rows = [(NOW, 50000, 0, 1000, 300 if i % 2 else -300, NOW) for i in range(12)]
    result = progression_after_loss(rows, min_pairs=1)
    assert result["detected"] is False


def test_progression_after_loss_requires_enough_pairs():
    rows = [(NOW, 50000, 0, 1000, -300, NOW), (NOW, 50000, 0, 9000, 300, NOW)]
    result = progression_after_loss(rows, min_pairs=10)
    assert result["detected"] is False
    assert result["reason"] == "muestra_insuficiente"


def _percent_bot(db, league, season, *, name, fraction, strategy="original", band="1.35-1.50"):
    bot, _, ledger = create_bot(
        db, name=name, family="static", strategy=strategy, band=band, capital_method="percent",
        capital_method_params={"fraction": fraction}, initial_capital_cents=100_000, now=NOW,
    )
    start_bot(db, bot.id, now=NOW)
    return bot, ledger


def test_rank_capital_methods_groups_by_category_method_and_tier_and_orders_by_log_growth(db_session):
    db = db_session
    league, season = make_league(db)
    small, _ = _percent_bot(db, league, season, name="Percent 2%", fraction=.02)
    big, _ = _percent_bot(db, league, season, name="Percent 4%", fraction=.04)

    kickoff = NOW + timedelta(hours=2)
    match = make_match(db, league, season, kickoff=kickoff)
    cut = NOW + timedelta(minutes=5)
    db.add(capture_for(match, captured_at=cut, decisions={
        "original:1.35-1.50": decision(probability=.7, price=1.5)}))
    db.flush()
    capture_bot_center_due(db, now=cut)
    match.status, match.home_goals, match.away_goals = "finished", 2, 0
    db.flush()
    from backend.app.services.bot_center_engine import settle_bot_center_due
    settle_bot_center_due(db, now=kickoff + timedelta(hours=3))

    groups = rank_capital_methods(db)
    key = ("original:1.35-1.50:all", "percent", "<5%")
    assert key in groups
    group = groups[key]
    assert group["n_bots"] == 2
    assert [entry["bot_id"] for entry in group["bots"]] == [big.id, small.id]
    assert group["bots"][0]["rank"] == 1 and group["bots"][1]["rank"] == 2
    assert group["bots"][0]["mean_log_growth_per_bet"] > group["bots"][1]["mean_log_growth_per_bet"]
    assert group["correlation_adjustment"] == correlation_adjustment(2) == math.sqrt(2 * math.log(2))
    assert multiple_comparison_warning(group) is not None
    assert insufficient_sample_warning(group["bots"][0]) is not None
    assert progression_warning(group["bots"][0]) is None
