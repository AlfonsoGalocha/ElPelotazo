"""Generate the reproducible Markdown audit from materialized Strategy Lab results."""

from datetime import date
from pathlib import Path
import json
import os
import sys

import numpy as np
from scipy.stats import spearmanr

from backend.app.services import historical_snapshots as snapshots
from backend.app.services.historical_equilibrium import WEIGHTS

LABELS = {
    "original": "Original", "corregida": "Corregida", "mixta_80_20": "80/20", "mixta_65_35": "65/35",
    "mixta_50_50": "50/50", "mixta_35_65": "35/65", "mixta_20_80": "20/80", "mercado": "Mercado",
}
MARKETS = {"all": "Todos", "no_corners": "Sin córners", "corners_only": "Solo córners"}
MINIMUM = 30


def money(cents):
    return f"{cents/100:,.2f} €"


def pct(value):
    return f"{value:.1%}" if value is not None else "ND"


def dec(value):
    return f"{value:.3f}" if value is not None else "ND"


def label(row, include_method=True):
    band = "1,35–1,90" if row["band"] == "principal" else row["band"].replace(".", ",")
    bits = [LABELS[row["strategy"]], band, MARKETS[row["market_scope"]]]
    if include_method:
        bits.append(row["method"])
    return " · ".join(bits)


def eligible(data):
    return [r for r in data["rows"] if r.get("historical") and r["historical"]["sample"] >= MINIMUM]


def top(rows, selector, count=10):
    known = [(value, r) for r in rows if (value := selector(r)) is not None]
    return [r for value, r in sorted(known, key=lambda pair: (
        pair[0], pair[1]["confidence"]["sample"], pair[1]["id"]), reverse=True)[:count]]


def portfolio_table(rows):
    print("| Configuración | Fin. | Beneficio | ROI | Caída | Exposición | Equilibrio |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        h, m = r["historical"], r["metrics"]
        print(f"| {label(r)} | {h['sample']} | {money(m['net_profit_cents'])} | {pct(m['roi'])} | "
              f"{pct(m['max_drawdown_pct'])} | {pct(h['peak_exposure_pct'])} | {dec(h['score'])} |")
    print()


def read(scope="all", period="all", **values):
    params = snapshots.parameters(scope, period, **values)
    loaded = snapshots.read(params)
    if not loaded:
        raise RuntimeError(f"Falta una instantánea para {params}")
    return loaded


def report():
    data = read()
    rows = eligible(data)
    criteria = dict(equilibrio=lambda r: r["historical"]["score"], beneficio=lambda r: r["metrics"]["net_profit_cents"],
                    ROI=lambda r: r["metrics"]["roi"], recuperación=lambda r: r["historical"]["recovery_factor"],
                    crecimiento_ajustado=lambda r: r["historical"].get("risk_adjusted_growth"))
    leaders = {k: top(rows, v) for k, v in criteria.items()}
    print(f"# Resultados de la auditoría histórica\n\nCorte UTC {data['end']}. Inicio UTC {data['start']}. "
          f"Banca independiente 300 €. {len(data['rows']):,} combinaciones y {len(rows):,} con al menos {MINIMUM} "
          "financiadas en Todas las ligas. Los rankings son retrospectivos y los resultados se solapan entre selecciones. "
          "ND indica no disponible.\n")
    for k in ("equilibrio", "beneficio", "ROI"):
        print(f"## Top 10 por {k}\n")
        portfolio_table(leaders[k])
    print("## Top 10 predictivo con importe fijo de referencia\n")
    print("Orden por mejora Brier sobre 1/cuota. Las cifras predictivas incluyen selecciones deportivas liquidadas de la estrategia, "
          "aunque el replay de 10 € se haya abstenido. La comparación emparejada sin margen aparece por separado.\n")
    print("| Selección | A/F deportivas | Brier | Log Loss | Δ Brier 1/cuota | Δ Brier sin margen (n) | P media − acierto |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    predictions = [r for r in data["rows"] if r["method"] == "fijo_10" and
                   (r.get("prediction_quality") or {}).get("sample", 0) >= MINIMUM]
    for r in top(predictions, lambda r: r["prediction_quality"]["implied_brier_gain"]):
        p = r["prediction_quality"]
        print(f"| {label(r, False)} | {p['wins']}/{p['losses']} | {dec(p['brier'])} | {dec(p['log_loss'])} | "
              f"{dec(p['implied_brier_gain'])} | {dec(p['market_brier_gain'])} ({p['market_sample']}) | {pct(p['calibration_gap'])} |")
    print("\n## Sensibilidad, distribuciones y rankings alternativos\n")
    base = {r["id"] for r in leaders["equilibrio"]}
    for key, items in leaders.items():
        if key == "equilibrio" or not items:
            continue
        print(f"- **{key.replace('_',' ')}** · {label(items[0])}. Coinciden con Equilibrio {len(base & {r['id'] for r in items})}/10.")
    matched = [r for r in rows if (r.get("evidence", {}).get("supervisor") or {}).get("out_of_sample_z") is not None]
    supervisory = top(matched, lambda r: r["evidence"]["supervisor"]["out_of_sample_z"])
    if supervisory:
        print(f"- **Supervisor compatible (Z fuera de muestra)** · {len(matched)} coincidencias. Primero {label(supervisory[0])}. "
              f"Coinciden con Equilibrio {len(base & {r['id'] for r in supervisory})}/10. "
              "La cifra identifica coincidencias de configuraciones, no ensayos independientes.")
    else:
        print("- **Supervisor compatible (Z fuera de muestra)** · ninguna coincidencia evaluable con el umbral aplicado. "
              "Un modelo de riesgo retrospectivo no sustituye esta referencia.")
    s = data["sensitivity"]
    print(f"- **±20 % por peso, renormalizando** · mínimo {s['minimum_top10_overlap']}/{s['base_size']} coincidencias. "
          + ", ".join(f"{key}={value}" for key, value in s["overlaps"].items()) + ".")
    print(f"- **Pareto** · {sum(bool(r['historical'].get('pareto')) for r in rows)} filas del universo completo siguen en la frontera "
          "tras aplicar el mínimo del informe. Resultados idénticos comparten condición.")
    print("\n| Indicador | n | P10 | Mediana | P90 |\n|---|---:|---:|---:|---:|")
    for key in WEIGHTS:
        vals = [r["historical"]["indicators"][key] for r in rows if r["historical"]["indicators"][key] is not None]
        if vals:
            q = np.quantile(vals, [.10,.50,.90])
            print(f"| {key} | {len(vals)} | {dec(q[0])} | {dec(q[1])} | {dec(q[2])} |")
    print("\nCorrelaciones Spearman absolutas ≥0,6 entre dimensiones brutas con variación y cobertura común:")
    keys = list(WEIGHTS)
    pairs = []
    for i, x in enumerate(keys):
        for y in keys[i+1:]:
            joint = [(r["historical"]["indicators"][x], r["historical"]["indicators"][y]) for r in rows
                     if r["historical"]["indicators"][x] is not None and r["historical"]["indicators"][y] is not None]
            if len(joint) > 10:
                xx, yy = zip(*joint)
                if len(set(xx)) > 1 and len(set(yy)) > 1:
                    rho = spearmanr(xx, yy).statistic
                    if abs(rho) >= .6:
                        pairs.append(f"{x}/{y} {rho:.2f} (n={len(joint)})")
    print(", ".join(pairs) if pairs else "Ninguna en esta muestra.")
    adjusted = sorted({key for row in rows for key in row["historical"].get("adjusted_dimensions", [])})
    if adjusted:
        print("\nEl criterio usa percentiles de los residuos respecto a rentabilidad ajustada en estas dimensiones: "
              + ", ".join(adjusted) + ". Así limita el peso repetido del mismo resultado en este periodo.")
    if observed_file := os.environ.get("ELPELOTAZO_OBSERVED_WINNERS"):
        observed = json.loads(Path(observed_file).read_text(encoding="utf-8"))
        window = observed["periods"]["historical"]
        print("\n### Contraste con Centro de Bots observado\n")
        print(f"Periodo UTC {window['start']} a {window['end']}. {window['eligible']} bots elegibles. "
              "Se usa la puntuación general existente del Centro de Bots, que incluye consistencia, protección y evidencia del Supervisor. "
              "El universo de bots y las fechas difieren del replay de estrategias.\n")
        print("| Estrategia | Cuota | Ámbito | Método | N | Puntuación | Estado Supervisor |")
        print("|---|---|---|---|---:|---:|---|")
        for r in window["rows"]:
            method = r["name"].rsplit(":", 1)[-1]
            print(f"| {LABELS.get(r['strategy'], r['strategy'])} | {r['band']} | {r['competition_scope']} | {method} | "
                  f"{r['valid_settlements']} | {dec(r['score'])} | {r['supervisor_state']} |")
        print()
    print("\n## Capital sobre la misma selección\n")
    winner = leaders["equilibrio"][0]
    universe = ("strategy", "band", "market_scope")
    same = [r for r in rows if all(r[k] == winner[k] for k in universe)]
    portfolio_table(top(same, criteria["equilibrio"]))
    print("La tabla anterior cambia el método con la misma señal disponible, pero cada método puede financiar un subconjunto. "
          "La tabla siguiente fija las apuestas financiadas de cada fila a 10 €. El control de pico y volumen solo aparece si el motor lo pudo emparejar.\n")
    print("| Método | ROI real | Fijo 10 € mismas financiadas | Δ ROI control pico/volumen |\n|---|---:|---:|---:|")
    for r in top(same, criteria["equilibrio"]):
        h = r["historical"]
        print(f"| {r['method']} | {pct(r['metrics']['roi'])} | {pct(h['fixed_roi'])} | "
              f"{pct((h['matched_control'] or {}).get('delta_roi'))} |")
    surviving = [r for r in rows if r["metrics"]["net_profit_cents"] > 0 and min(r["historical"]["leave_out"].values()) > 0]
    print(f"\n## Pruebas de dependencia y estabilidad\n\n{len(surviving)} combinaciones permanecen positivas en las cuatro exclusiones planteadas.\n")
    portfolio_table(top(surviving, criteria["equilibrio"], 5))
    print("Mayores puntuaciones de consistencia temporal bruta, exigiendo beneficio positivo:\n")
    portfolio_table(top([r for r in rows if r["metrics"]["net_profit_cents"] > 0],
                        lambda r: r["historical"]["indicators"]["consistency"], 5))
    print("Mayor beneficio con caída de al menos 25 %:\n")
    portfolio_table(top([r for r in rows if r["metrics"]["max_drawdown_pct"] >= .25 and r["metrics"]["net_profit_cents"] > 0],
                        criteria["beneficio"], 5))
    print("## Diferencias por ámbito y estrategia\n")
    for scope in snapshots.SCOPES:
        sub = eligible(read(scope))
        best = top(sub, criteria["equilibrio"], 1)
        if best:
            r = best[0]
            print(f"- **{scope}** · {label(r)}, {money(r['metrics']['net_profit_cents'])}, ROI {pct(r['metrics']['roi'])}, "
                  f"caída {pct(r['metrics']['max_drawdown_pct'])}, {r['confidence']['sample']} financiadas. "
                  "Los percentiles se normalizan dentro del ámbito.")
    for strategy in ("mixta_50_50", "mixta_65_35", "original", "corregida"):
        sub = top([r for r in rows if r["strategy"]==strategy], criteria["equilibrio"], 1)
        if sub:
            r = sub[0]
            print(f"- **{LABELS[strategy]}** · {label(r)}, {money(r['metrics']['net_profit_cents'])}, "
                  f"ROI {pct(r['metrics']['roi'])}, caída {pct(r['metrics']['max_drawdown_pct'])}.")
    discovery = read(period="custom", lower=date(2026,11,23), upper=date(2026,12,7))
    holdout = read(period="custom", lower=date(2026,12,8), upper=date(2026,12,14))
    by_id = {r["id"]:r for r in holdout["rows"]}
    choices = top(eligible(discovery), criteria["equilibrio"])
    print("\n## Comprobación temporal única\n\nSelección del 23 nov. al 7 dic. Evaluación del 8 al 14 dic. "
          "Ambas ventanas reinician la banca. Se exige constancia temporal de la liquidación en el tramo. "
          "El ID se congela antes de consultar el tramo posterior.\n")
    print("| Combinación del primer tramo | N inicial | Beneficio inicial | N posterior | Beneficio posterior | ROI posterior |")
    print("|---|---:|---:|---:|---:|---:|")
    for r in choices:
        later = by_id.get(r["id"])
        if later:
            print(f"| {label(r)} | {r['confidence']['sample']} | {money(r['metrics']['net_profit_cents'])} | "
                  f"{later['confidence']['sample']} | {money(later['metrics']['net_profit_cents'])} | {pct(later['metrics']['roi'])} |")
    print("\nEs una única semana de comprobación y muchas filas comparten partidos. No hay evidencia suficiente para declarar "
          "una ventaja generalizable ni promover ninguna combinación. Los intervalos son descriptivos, sin ajuste por búsqueda múltiple.")
 

if __name__ == "__main__":
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open("w", encoding="utf-8") as file:
            from contextlib import redirect_stdout

            with redirect_stdout(file):
                report()
    else:
        report()
