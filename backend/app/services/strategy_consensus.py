"""Descriptive agreement derived from immutable Laboratory captures."""

import datetime as dt
from collections import Counter, defaultdict
from statistics import mean
from zoneinfo import ZoneInfo

from backend.app.services.lab_settlement import economic_outcome

MADRID = ZoneInfo("Europe/Madrid")
PROSPECTIVE_START = dt.datetime(2026, 12, 2, 10, 10, tzinfo=dt.timezone.utc)


def market_in_variant(code, market):
    if market == "no_corners":
        return not code.startswith("corners_")
    if market == "only_corners":
        return code.startswith("corners_")
    return not market or code == market


def event_key(pick):
    # The Lab uses canonical market codes, including side/team for team totals
    # and phase for distinct markets. Keep ambiguous metadata separate as well.
    return (pick["market"], pick.get("line"), pick.get("selection"), pick.get("team_id"),
            pick.get("period", "regulation"), pick.get("settlement_rule", "laboratory"))


def agreements(row):
    grouped = defaultdict(dict)
    for strategy, pick in row["decisions"].items():
        if pick:
            grouped[event_key(pick)][strategy] = pick
    return sorted(grouped.values(), key=lambda picks: (-len(picks), tuple(picks)))


def _cluster_interval(rows):
    import random

    blocks = defaultdict(list)
    for row in rows:
        day = dt.datetime.fromisoformat(row["kickoff"].replace("Z", "+00:00")).astimezone(MADRID).date()
        blocks[day].append(economic_outcome(row) == "won")
    if len(blocks) < 5:
        return None, len(blocks)
    samples = list(blocks.values())
    rng = random.Random(42)
    distribution = sorted(mean(outcome for block in rng.choices(samples, k=len(samples)) for outcome in block)
                          for _ in range(500))
    return [distribution[12], distribution[-13]], len(blocks)


def research_report(history, band, market, economics, probability_metrics, calibration, stake_cents):
    groups, patterns, segments = defaultdict(list), defaultdict(list), defaultdict(list)
    features, model_versions = defaultdict(list), defaultdict(list)
    fixtures = []
    baseline = 0
    availability = Counter()
    for cut in history:
        if dt.datetime.fromisoformat(cut["capture"].replace("Z", "+00:00")) < PROSPECTIVE_START:
            baseline += 1
            continue
        events = []
        unavailable = []
        abstain = []
        for strategy, pick in cut["decisions"].items():
            if not pick:
                reason = cut["decision_reasons"].get(strategy)
                target = unavailable if reason in (None, "no_prediction", "no_valid_quotes", "no_independent_reference") else abstain
                target.append(strategy)
        availability.update({"unavailable": len(unavailable), "abstain": len(abstain)})
        for votes in agreements(cut):
            first = next(iter(votes.values()))
            bucket = (len(votes) - 1) // 2 * 2 + 1
            groups[f"{bucket}–{bucket+1}"].append(votes)
            patterns[" + ".join(votes)].append(votes)
            segments[(cut["league"], first["market"])].append(votes)
            reference = first.get("reference")
            probabilities = first.get("probabilities") or {}
            model_versions[str(first.get("model_version_id") or "sin versión")].append(votes)
            features[("Referencia", "Disponible" if reference else "Ausente")].append(votes)
            quality = first.get("research_quality") or {}
            for key, title, cutoff in (("data_quality", "Cobertura de datos", .75),
                                        ("confidence", "Confianza de datos", .75),
                                        ("quote_confirmation_age_minutes", "Antigüedad de confirmación", 60)):
                value = quality.get(key)
                if value is not None:
                    features[(title, f"Menor de {cutoff}" if value < cutoff else f"Desde {cutoff}")].append(votes)
            if "original" in probabilities and "mercado" in probabilities:
                gap = abs(probabilities["original"] - probabilities["mercado"])
                features[("Distancia modelo–mercado", "Menor de 10 pp" if gap < .10 else "Desde 10 pp")].append(votes)
            events.append({"strategies": list(votes), "market": first["market"], "line": first.get("line"),
                           "selection": first.get("selection"), "outcome": economic_outcome(first)})
        fixtures.append({"match_id": cut["match_id"], "match": cut["match"], "league": cut["league"],
                         "capture": cut["capture"], "kickoff": cut["kickoff"], "events": events,
                         "abstain": abstain, "unavailable": unavailable})

    def summarize(events, *, detailed=False):
        rows = [next(iter(votes.values())) for votes in events]
        settled = [row for row in rows if row["outcome"] in ("won", "lost")]
        stats = economics(rows, stake_cents=stake_cents)
        interval, blocks = _cluster_interval(settled)
        result = {key: stats[key] for key in ("selections", "settled", "wins", "losses", "accuracy", "roi",
                                              "mean_probability", "mean_odds")}
        result.update(matches=len({row["match_id"] for row in rows}), date_blocks=blocks, accuracy_interval=interval)
        if detailed:
            result["curve"] = stats["curve"]
            strata = defaultdict(list)
            for votes in events:
                for key, row in votes.items():
                    strata[key].append(row)
            result["by_strategy"] = {key: {**calibration(tickets, probability_metrics),
                "roi": economics(tickets, stake_cents=stake_cents)["roi"]} for key, tickets in strata.items()}
            common = [row for row in rows if len(row.get("probabilities", {})) == 8]
            result["paired"] = {
                key: calibration([{**row, "probability": row["probabilities"][key]} for row in common], probability_metrics)
                for key in (common[0]["probabilities"] if common else ())
            }
        return result

    total = sum(len(events) for events in groups.values())
    return {"start": PROSPECTIVE_START.isoformat(), "band": band, "market": market, "baseline_cuts": baseline,
            "cuts": len(fixtures), "availability": dict(availability), "unique_selections": total,
            "reviews": [50, 100, 200, 300, 500],
            "groups": {key: summarize(groups[key], detailed=True) for key in ("1–2", "3–4", "5–6", "7–8")},
            "patterns": [{"pattern": key, **summarize(rows)} for key, rows in sorted(patterns.items(), key=lambda x: -len(x[1]))],
            "segments": [{"league": league, "market": code, **summarize(rows)}
                         for (league, code), rows in sorted(segments.items(), key=lambda x: -len(x[1]))],
            "features": [{"feature": key, "value": value, **summarize(rows)}
                         for (key, value), rows in features.items()],
            "model_versions": [{"version": key, **summarize(rows)} for key, rows in model_versions.items()],
            "latest": fixtures[:50]}
