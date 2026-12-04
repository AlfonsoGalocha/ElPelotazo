"""Analyse the frozen 29 November Laboratory reports without re-evaluating any picks."""

import argparse
import datetime as dt
import html
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path
import random
from statistics import mean
from zoneinfo import ZoneInfo

from backend.app.services.strategy_shadow import economics

BAND = "1.35-1.50"
SCOPES = ("primary", "experimental")
MADRID = ZoneInfo("Europe/Madrid")


def group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return groups


def losses(p, won):
    actual = p if won else 1 - p
    return (p - won) ** 2, -math.log(max(1e-12, actual))


def payout(row):
    return round(row["price"] * 1000) - 1000 if row["outcome"] == "won" else -1000


def settled(rows):
    return [r for r in rows if r["outcome"] in ("won", "lost")]


def summarize(rows):
    output = economics(rows)
    picks = settled(rows)
    if picks:
        brier, log = zip(*(losses(r["probability"], r["outcome"] == "won") for r in picks))
        output.update(brier=mean(brier), log_loss=mean(log))
    return output


def block_intervals(rows):
    blocks = group(settled(rows), lambda r: r["day"])
    if len(blocks) < 5:
        return None
    rng = random.Random(42)
    draws = defaultdict(list)
    for _ in range(5000):
        sample = list(itertools.chain.from_iterable(rng.choices(list(blocks.values()), k=len(blocks))))
        score = summarize_without_intervals(sample)
        for name, value in score.items():
            draws[name].append(value)
    return {key: [sorted(values)[124], sorted(values)[4874]] for key, values in draws.items()}


def summarize_without_intervals(rows):
    brier, log = zip(*(losses(r["probability"], r["outcome"] == "won") for r in rows))
    return {"roi": mean(payout(r) / 1000 for r in rows),
            "accuracy": mean(r["outcome"] == "won" for r in rows), "brier": mean(brier), "log_loss": mean(log)}


def paired_probability_intervals(rows):
    blocks = group(rows, lambda r: r["day"])
    if len(blocks) < 5:
        return None
    deltas = [
        [tuple(b - a for a, b in zip(
            losses(r["probabilities"]["original"], r["outcome"] == "won"),
            losses(r["probabilities"]["corregida"], r["outcome"] == "won"),
        )) for r in block] for block in blocks.values()
    ]
    rng = random.Random(42)
    draws = []
    for _ in range(5000):
        sample = itertools.chain.from_iterable(rng.choices(deltas, k=len(deltas)))
        draws.append(tuple(mean(metric) for metric in zip(*sample)))
    return {key: [sorted(values)[124], sorted(values)[4874]]
            for key, values in zip(("brier", "log_loss"), zip(*draws))}


def compare_all_configs(configs):
    """Exploratory day-block sign-flips under joint sign symmetry."""
    days = sorted({r["day"] for rows in configs.values() for r in settled(rows)})
    blocks = {key: [sum(payout(r) for r in settled(rows) if r["day"] == day) for day in days]
              for key, rows in configs.items()}
    norms = {key: math.sqrt(sum(v * v for v in values)) for key, values in blocks.items()}
    focus = f"corregida:{BAND}"
    if not norms[focus]:
        return None
    target = sum(blocks[focus]) / norms[focus]
    hits = max_hits = total = 0
    for signs in itertools.product((-1, 1), repeat=len(days)):
        stats = {key: sum(a * b for a, b in zip(values, signs)) / norms[key]
                 for key, values in blocks.items() if norms[key]}
        hits += stats[focus] >= target - 1e-12
        max_hits += max(stats.values()) >= target - 1e-12
        total += 1
    return dict(days=days, permutations=total, configurations=len(configs),
                with_settled_selections=sum(bool(settled(rows)) for rows in configs.values()),
                p_one_sided=hits / total, p_max_adjusted=max_hits / total)


def collect(report, metadata):
    configs, by_fixture = {}, {}
    for band, band_report in report["all"].items():
        for strategy in band_report["strategies"]:
            configs[f"{strategy}:{band}"] = []
        for scope in SCOPES:
            source = report[scope][band]
            assert len(source["history"]) == source["fixtures"], "Input history is truncated"
            for fixture in source["history"]:
                details = metadata["matches"][str(fixture["match_id"])]
                kickoff = dt.datetime.fromisoformat(fixture["kickoff"].replace("Z", "+00:00")).astimezone(MADRID)
                for strategy, pick in fixture["decisions"].items():
                    if not pick:
                        continue
                    model_id = pick["corrected_model_version_id"] if strategy == "corregida" else pick["model_version_id"]
                    row = dict(pick, scope=scope, day=kickoff.date().isoformat(), kickoff=kickoff.isoformat(),
                               round=details["round_name"] or details["matchday"], season=details["season"],
                               scored_model_id=model_id, model_version=metadata["versions"].get(str(model_id)))
                    configs[f"{strategy}:{band}"].append(row)
                    by_fixture[band, row["match_id"], strategy] = row
    assert metadata["n"] == sum(report[scope]["principal"]["fixtures"] for scope in SCOPES)
    assert not metadata["odds_missing_or_price_mismatch"]
    return configs, by_fixture


def paired_decisions(configs, by_fixture, band):
    ids = sorted({r["match_id"] for strategy in ("original", "corregida") for r in configs[f"{strategy}:{band}"]})
    differences, original, corrected = [], [], []
    for match_id in ids:
        a, b = (by_fixture.get((band, match_id, strategy)) for strategy in ("original", "corregida"))
        if a and b and a["outcome"] in ("won", "lost") and b["outcome"] in ("won", "lost"):
            original.append(a)
            corrected.append(b)
        if (a["quote_id"] if a else None) != (b["quote_id"] if b else None):
            differences.append(dict(original=a, corrected=b))
    return dict(original=summarize(original), corrected=summarize(corrected), differences=differences)


def analyse(report, metadata):
    configs, fixtures = collect(report, metadata)
    breakdown = {}
    for key, rows in configs.items():
        breakdown[key] = {"overall": summarize(rows)}
        for name, key_fn in {
            "market": lambda r: r["market"], "competition": lambda r: r["league"],
            "model_version": lambda r: str(r["scored_model_id"]),
            "round": lambda r: f"{r['league']} · {r['season']} · {r['round'] or 'sin jornada'}",
            "day": lambda r: r["day"],
        }.items():
            breakdown[key][name] = {k: summarize(v) for k, v in group(rows, key_fn).items()}
    focus = configs[f"corregida:{BAND}"]
    complete = settled(focus)
    with_reference = [r for r in complete if r["reference"]]
    discrepancy = group(with_reference, lambda r: (
        "≥10 pp" if abs(r["probability"] - r["reference"]["probability"]) >= .10 else "<10 pp"
    ))
    discrepancy["Sin referencia"] = [r for r in complete if not r["reference"]]
    versions = ("original", "corregida", "mercado")
    same_market = {}
    for key in versions:
        comparable = with_reference if key == "mercado" else complete
        pairs = [(r["reference"]["probability"] if key == "mercado" else r["probabilities"][key],
                  r["outcome"] == "won") for r in comparable]
        brier, log = zip(*(losses(p, y) for p, y in pairs))
        same_market[key] = dict(n=len(comparable), brier=mean(brier), log_loss=mean(log))
    joint = {}
    for key in versions:
        brier, log = zip(*(losses(
            r["reference"]["probability"] if key == "mercado" else r["probabilities"][key],
            r["outcome"] == "won") for r in with_reference))
        joint[key] = dict(n=len(with_reference), brier=mean(brier), log_loss=mean(log))

    return dict(
        capture_count=metadata["n"], archived_quotes_verified=True, breakdown=breakdown, selections=configs,
        protocol={"prospective_from": "2026-11-30T00:00:00+01:00", "primary_observation": f"corregida:{BAND}",
                  "comparison": "original in the same band", "unit": "fixture", "resampling_block": "Madrid calendar day",
                  "evaluation": "Compare ROI on common settled fixtures and Brier/Log Loss on common events. Keep the 48 existing policies unchanged."},
        focus=dict(overall=summarize(focus), intervals=block_intervals(focus),
                   without_29=summarize([r for r in focus if r["day"] != "2026-11-29"]),
                   on_29=summarize([r for r in focus if r["day"] == "2026-11-29"]),
                   scopes={k: summarize(v) for k, v in group(focus, lambda r: r["scope"]).items()},
                   discrepancy={k: summarize(v) for k, v in discrepancy.items()},
                   same_market=same_market, same_market_with_reference=joint,
                   paired_probability_intervals=paired_probability_intervals(complete)),
        paired={band: paired_decisions(configs, fixtures, band) for band in report["all"]},
        multiple_testing=compare_all_configs(configs),
    )


def render(data):
    def table(headers, rows):
        def cell(tag, value):
            return f"<{tag}>{html.escape(str(value) if value is not None else '—')}</{tag}>"
        return ("<table><tr>" + "".join(cell("th", h) for h in headers) + "</tr>"
                + "".join("<tr>" + "".join(cell("td", v) for v in row) + "</tr>" for row in rows) + "</table>")

    def percent(value):
        return f"{value:.1%}" if value is not None else "—"

    def number(value):
        return f"{value:.3f}" if value is not None else "—"

    def scores(groups):
        return table(("Grupo", "Selecciones", "A", "F", "Cuota media", "Prob. media", "Brier", "Log Loss",
                      "ROI", "Intervalo ROI", "Beneficio €", "Drawdown €"), (
            (name, m["selections"], m["wins"], m["losses"], number(m["mean_odds"]), percent(m["mean_probability"]),
             number(m.get("brier")), number(m.get("log_loss")), percent(m["roi"]),
             " a ".join(map(percent, m["roi_interval"])) if m["roi_interval"] else None,
             f'{m["profit_cents"]/100:.2f}', f'{m["drawdown_cents"]/100:.2f}') for name, m in groups.items()
        ))

    rows = data["selections"][f"corregida:{BAND}"]
    focus = table(("Partido", "Liga", "Jornada", "Corte UTC", "Mercado", "Original", "Corregida", "Mercado sin margen",
                   "Cuota", "Casa", "ID cuota", "EV", "Resultado", "Versión original / corregida"), (
        (r["match"], r["league"], r["round"], r["capture"], r["market"], percent(r["probabilities"]["original"]),
         percent(r["probabilities"]["corregida"]), percent(r["reference"]["probability"]) if r["reference"] else "—",
         r["price"], r["bookmaker"], r["quote_id"], percent(r["ev"]), r["outcome"],
         f'{r["model_version_id"]} / {r["corrected_model_version_id"]}') for r in sorted(rows, key=lambda r: r["kickoff"])
    ))
    sections = []
    for config, dimensions in data["breakdown"].items():
        sections.append(f"<details><summary>{html.escape(config)}</summary>"
                        + scores({"Global": dimensions["overall"]})
                        + "".join(f"<h3>{heading}</h3>{scores(dimensions[field])}" for field, heading in (
                            ("market", "Mercado"), ("competition", "Competición"), ("model_version", "Versión del modelo"),
                            ("round", "Jornada oficial"), ("day", "Fecha de juego")))
                        + "</details>")
    focus_summary = data["focus"]
    interval_rows = [(name, number(values[0]), number(values[1]))
                     for name, values in (focus_summary["intervals"] or {}).items()]
    daily = data["breakdown"][f"corregida:{BAND}"]["day"]
    cumulative = 0
    trajectory = []
    for day, values in sorted(daily.items()):
        cumulative += values["profit_cents"]
        trajectory.append((day, values["settled"], values["wins"], values["losses"],
                           f'{values["profit_cents"]/100:.2f}', f'{cumulative/100:.2f}'))
    differences = data["paired"][BAND]["differences"]

    def describe(row):
        return f'{row["market"]} · {row["price"]:.2f} · {row["outcome"]}' if row else "Sin selección"

    return ("""<!doctype html><html lang="es"><meta charset="utf-8"><title>Auditoría del Laboratorio</title>
<style>body{font:15px system-ui;margin:2rem;color:#152536}table{border-collapse:collapse;font-size:.9rem}
th,td{border:1px solid #d6dfe6;padding:.42rem;text-align:left}th{background:#eaf2f7}
section{overflow-x:auto}details{margin:.7rem 0}summary{cursor:pointer}</style>
<h1>Laboratorio · Referencia del 29 de noviembre de 2026</h1>
<p>Capturas sin reconstrucción. Cierre a medianoche de Madrid. Los pendientes se excluyen de métricas liquidadas.</p>
<h2>Calibración corregida · 1,35–1,50</h2><section>""" + focus + "</section>"
            + "<h2>Resultado, sensibilidad por fecha y ámbito</h2>" + scores({
                "Global": focus_summary["overall"], "Hasta el 28": focus_summary["without_29"],
                "29 de noviembre": focus_summary["on_29"], **focus_summary["scopes"],
            })
            + "<h3>Evolución acumulada por fecha de juego</h3>"
            + table(("Fecha Madrid", "Liquidadas", "A", "F", "Beneficio €", "Acumulado €"), trajectory)
            + "<h3>Intervalos descriptivos por bloques de fecha</h3>"
            + table(("Métrica", "Límite inferior", "Límite superior"), interval_rows)
            + "<h3>Discrepancia absoluta frente al mercado independiente</h3>"
            + scores(focus_summary["discrepancy"])
            + "<h2>Comparación con el original · selecciones distintas</h2>" + table(
                ("Partido", "Original", "Corregida"),
                (((r["original"] or r["corrected"])["match"], describe(r["original"]), describe(r["corrected"]))
                 for r in differences))
            + "<h2>48 configuraciones y desgloses</h2><section>" + "".join(sections) + "</section></html>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Frozen strategy_report output by scope and band")
    parser.add_argument("metadata", type=Path, help="Fixture rounds, model versions and archived-quote verification")
    parser.add_argument("output", type=Path, help="Output path without extension")
    args = parser.parse_args()
    data = analyse(json.loads(args.report.read_text()), json.loads(args.metadata.read_text()))
    args.output.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    args.output.with_suffix(".html").write_text(render(data))


if __name__ == "__main__":
    main()
