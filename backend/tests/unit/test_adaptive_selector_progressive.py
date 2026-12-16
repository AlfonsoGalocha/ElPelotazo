from datetime import date

from backend.app.services import adaptive_selector_progressive as v2


def row(identifier, profit, days):
    return dict(
        id=identifier, candidate={"id": identifier}, days=days, matches=days, periods=1,
        peak_exposure_pct=.2, footprint={(1, identifier)}, daily={"2026-12-10": profit},
        dimensions=dict(consistency=1., risk_return=.5, recent=0., robustness=0., efficiency=.5),
        runs=[dict(metrics=dict(volume_cents=1_000, net_profit_cents=profit), daily={"2026-12-10": profit})],
    )


def test_progressive_selects_with_one_period_even_below_neutral(monkeypatch):
    candidate = row("small", -100, 1)
    candidate["dimensions"] = dict.fromkeys(candidate["dimensions"], -1.)
    candidate["candidate"]["method"] = {"id": 8}
    start, end = v2.base.period("weekend", date(2026, 12, 11))
    monkeypatch.setattr(v2.base, "training", lambda *a, **k: (start, end, [], [candidate["candidate"]], [candidate]))
    monkeypatch.setattr(v2.base, "select", lambda *a: {"choice": None, "reason": "Evidencia insuficiente"})
    monkeypatch.setattr(v2.base, "fixed_reference", lambda *a: {"id": "benchmark"})
    monkeypatch.setattr(v2.base, "equilibrium_input", lambda *a, **k: None)

    result = v2.select(None, "weekend", date(2026, 12, 11), start, date(2026, 11, 23))

    assert result["choice"]["id"] == "small"
    assert result["evidence"]["score"] < 50
    assert result["evidence"]["reliability"] == 1 / 6
    assert result["variants"]["fixed"]["candidate"]["id"] == "benchmark"
    assert result["status"] == "experimental"


def test_empty_training_leaves_the_fixed_reference_separate(monkeypatch):
    day = date(2026, 12, 4)
    start, end = v2.base.period("weekend", day)
    monkeypatch.setattr(v2.base, "training", lambda *a, **k: (start, end, [], [], []))
    monkeypatch.setattr(v2.base, "select", lambda *a: {"choice": {"id": "benchmark"}, "reason": "V1"})
    monkeypatch.setattr(v2.base, "fixed_reference", lambda *a: {"id": "benchmark"})
    result = v2.select(None, "weekend", day, start, day)
    assert result["status"] == "insufficient"
    assert result["choice"] is None
    assert result["variants"]["fixed"]["candidate"]["id"] == "benchmark"


def test_regularization_downweights_sparse_positive_signal():
    small = v2.estimate(row("small", 100, 1))
    larger = v2.estimate(row("larger", 100, 5))
    assert 50 < small["variant_scores"]["progressive"] < larger["variant_scores"]["progressive"]
    assert small["confidence"] < larger["confidence"]
