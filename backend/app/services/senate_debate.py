"""Bounded deterministic debate over paired events."""
from collections import defaultdict

from backend.app.services.senate_research import MIN_MATERIAL_DELTA, summarize

MAX_THREADS = 16


def _segments(rows, field):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[field]].append(row)
    summaries = [{"segment": key, **summarize(values)} for key, values in sorted(grouped.items())]
    return sorted(summaries, key=lambda value: (-value["matches"], value["segment"]))


def debate(comparisons, representatives):
    """Run two plenaries with a separate investigation between them."""
    threads = []
    used = set()
    for pair in sorted(comparisons, key=lambda row: (-row["matches"], row["id"])):
        rivals = (pair["left"], pair["right"])
        if rivals in used or pair["matches"] < 3 or not pair["brier_delta"]:
            continue
        champion, challenger = rivals if pair["brier_delta"] < 0 else rivals[::-1]
        defender = representatives.get(champion, [])
        critic = representatives.get(challenger, [])
        if not defender or not critic:
            continue
        used.add(rivals)
        sign = -1 if champion == pair["left"] else 1
        original = sign * pair["brier_delta"]
        adjusted = pair["without_day_delta"]
        sensitivity = sign * adjusted if adjusted is not None else None
        leagues = _segments(pair["rows"], "competition")
        policies = _segments(pair["rows"], "policy")
        observed_leagues = [row for row in leagues if row["matches"] >= 3 and row["segment"] != "sin identificar"]
        contradict = [row["segment"] for row in observed_leagues
                      if sign * row["brier_delta"] <= -MIN_MATERIAL_DELTA]
        if sensitivity is None:
            state = "no concluyente"
        elif sensitivity <= 0 or contradict:
            state = "crítica respaldada"
        elif sensitivity < original / 2:
            state = "crítica parcialmente respaldada"
        else:
            state = "ventaja conservada en la sensibilidad"
        threads.append({
            "comparison_id": pair["id"], "defender": champion, "challenger": challenger,
            "matches": pair["matches"], "days": pair["days"], "status": state,
            "interventions": [
                {"phase": 3, "kind": "defensa", "bot_id": defender[0]["bot_id"], "strategy": champion,
                 "text": "El Brier observado es menor sobre los pronósticos coincidentes del segmento.",
                 "effect": original},
                {"phase": 3, "kind": "crítica", "bot_id": critic[0]["bot_id"], "strategy": challenger,
                 "text": "¿Se mantiene la diferencia sin el día de mayor contribución y al separar las competiciones?"},
                {"phase": 4, "kind": "investigación", "bot_id": defender[0]["bot_id"], "strategy": champion,
                 "text": "Se recalculó el Brier emparejado al retirar ese día y al separar ligas y políticas.",
                 "day_removed": pair["strongest_day"], "remaining_effect": sensitivity},
                {"phase": 5, "kind": "réplica", "bot_id": defender[0]["bot_id"], "strategy": champion,
                 "text": "La sensibilidad describe esta muestra. La confirmación requiere nuevos resultados."},
            ],
            "competitions": leagues, "policies": policies, "opposite_competitions": contradict,
        })
        if len(threads) >= MAX_THREADS:
            break
    return threads
