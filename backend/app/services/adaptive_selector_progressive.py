"""Frozen progressive selector and parallel research variants."""
from math import tanh
from statistics import mean

from backend.app.services import adaptive_selector as base, historical_equilibrium as eq

VERSION = "selector-v2"
LABELS = {
    "restrictive": "A · V1 restrictivo",
    "progressive": "B · Confianza progresiva",
    "equilibrium": "C · Equilibrio histórico",
    "recent": "D · Rendimiento reciente",
    "fixed": "E · Referencia fija",
    "robust": "F · Consistencia y robustez",
    "adaptive": "G · Histórico y reciente",
}


def estimate(row):
    # One confidence factor, measured in funded days rather than repeated
    # selections on the same day. The prior has zero return and five days.
    confidence = row["days"] / (row["days"] + 5)
    dimension = row["dimensions"]
    active = [r for r in row["runs"] if r["metrics"]["volume_cents"]]
    returns = [r["metrics"]["net_profit_cents"] / base.BANK for r in active]
    recent = tanh(mean(returns[-2:]) / .10)
    history = sum(weight * dimension[key] for key, weight in base.WEIGHTS.items() if key != "recent") / 70
    exposure_penalty = row["peak_exposure_pct"] / 2
    recent_days = len({d for run in active[-2:] for d in run["daily"]})
    # Estimate recent weight from coverage, shrink towards an even split.
    weight = (recent_days + 5) / (row["days"] + 10)
    signals = {
        "progressive": .25 * dimension["consistency"] + .20 * dimension["risk_return"] +
        .15 * dimension["recent"] + .15 * dimension["robustness"] + .10 * dimension["efficiency"] - .15 * exposure_penalty,
        "recent": recent,
        "robust": (dimension["consistency"] + dimension["robustness"]) / 2,
        "adaptive": (1 - weight) * history + weight * recent,
    }
    return {**row, "confidence": confidence, "recent_weight": weight,
            "variant_scores": {key: 50 + 50 * confidence * value for key, value in signals.items()}}


def ordering(rows, key):
    return sorted(rows, key=lambda row: (row["variant_scores"][key], row["id"]), reverse=True)


def distinct(rows):
    representatives = []
    for row in rows:
        if not any(base.correlated(row, other) for other in representatives):
            representatives.append(row)
    return representatives


def decision(row, key, reason, *, score=None):
    if row is None:
        return dict(candidate=None, score=None, confidence=None, reason=reason)
    return dict(candidate=row["candidate"], score=row["variant_scores"].get(key) if score is None else score,
                confidence=row["confidence"], matches=row["matches"], days=row["days"], periods=row["periods"],
                dimensions=row["dimensions"], reason=reason)


def select(archive, kind, day, cutoff, first):
    start, end, windows, universe, raw = base.training(archive, kind, day, cutoff, first, partial=True)
    rows = [estimate(row) for row in raw]
    ranked = ordering(rows, "progressive")
    groups = distinct(ranked)
    fixed = base.fixed_reference(archive, cutoff)
    old = base.select(archive, kind, day, cutoff, first)
    balanced = []
    for representative in groups:
        result = base.equilibrium_input(representative["candidate"], representative["runs"], cutoff, minimum=1)
        if result:
            balanced.append({**result, "source": representative})
    eq.score_rows(balanced)
    equilibrium = max((row for row in balanced if row["historical"].get("score") is not None),
                      key=lambda row: row["historical"]["score"], default=None)
    variants = {
        "restrictive": dict(candidate=old["choice"], score=(old.get("evidence") or {}).get("score"),
                            confidence=(old.get("evidence") or {}).get("reliability"), reason=old["reason"]),
        "fixed": dict(candidate=fixed, score=None, confidence=None, reason="Referencia congelada de importe fijo."),
        "equilibrium": decision(equilibrium["source"] if equilibrium else None, "equilibrium",
                                "Mayor Equilibrio histórico entre familias de selecciones distintas.",
                                score=equilibrium["historical"]["score"] if equilibrium else None),
    }
    reasons = {
        "progressive": "Mayor puntuación regularizada entre las combinaciones con resultados verificables.",
        "recent": "Mayor retorno reciente moderado por la evidencia disponible.",
        "robust": "Mejor combinación de periodos positivos y rendimiento al retirar el mejor bloque.",
        "adaptive": "Mejor mezcla regularizada de retorno reciente y evidencia histórica.",
    }
    for key, reason in reasons.items():
        ordered = ordering(rows, key)
        variants[key] = decision(ordered[0] if ordered else None, key,
                                 reason if ordered else "No hay operaciones verificables anteriores al corte.")
    best = ranked[0] if ranked else None
    evidence = None if best is None else {
        **base.summarize_candidate(best), "score": best["variant_scores"]["progressive"],
        "reliability": best["confidence"], "group_size": sum(
            other is best or base.correlated(best, other) for other in rows),
    }
    return dict(
        kind=kind, day=day.isoformat(), start=base.stamp(start), end=base.stamp(end), cutoff=base.stamp(cutoff),
        choice=variants["progressive"]["candidate"], evidence=evidence, variants=variants,
        status="experimental" if best else "insufficient", reason=variants["progressive"]["reason"],
        alternatives=[base.summarize_candidate(row) for row in groups[1:3]], universe_size=len(universe),
        scored=len(rows), groups=len(groups), training_periods=len(windows), context_enabled=False,
        references=dict(fixed=fixed, equilibrium=variants["equilibrium"]["candidate"],
                        previous=variants["recent"]["candidate"]),
        candidate_methods=sorted({candidate["method"]["id"] for candidate in universe}),
        ranking_evidence=[dict(id=row["id"], scores=row["variant_scores"], confidence=row["confidence"],
                               matches=row["matches"], days=row["days"], periods=row["periods"]) for row in ranked],
    )
