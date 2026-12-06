"""Analisis de sensibilidad del reloj historico de liquidacion (spec 4).

Cuando falta la hora de liquidacion verificada, `replay_historical` estima
inicio + `fallback_hours` (2 horas por defecto, identificado explicitamente
como estimado en cada ticket via `settlement_clock`). Este script mide
cuanto cambiarian los resultados si esa estimacion fuera distinta -- nunca
cambia el valor por defecto en produccion, solo lo audita.

Lectura unicamente: no escribe en la base de datos. Reutiliza las mismas
selecciones historicas para las 8 configuraciones de referencia (no vuelve
a consultarlas por cada duracion), sobre un par de bandas representativas
para mantener el tiempo de ejecucion razonable.
"""
from argparse import ArgumentParser
import json
from time import perf_counter

from sqlalchemy import text

from backend.app.db.database import SessionLocal
from backend.app.services.capital_lab import HistoricalInputs, replay_historical
from backend.app.services.capital_methods import REFERENCE_METHOD_SEEDS

DURATIONS = (1, 2, 3, 4)
BANDS = ("principal", "1.20-1.90")


def main():
    parser = ArgumentParser()
    parser.add_argument("--out")
    parser.add_argument("--strategy", default="original")
    args = parser.parse_args()
    start = perf_counter()
    rows = []
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        inputs = HistoricalInputs(db)
        for band in BANDS:
            for seed in REFERENCE_METHOD_SEEDS:
                by_hours = {}
                for hours in DURATIONS:
                    replay = replay_historical(
                        db, strategy=args.strategy, method=seed["method"], params=seed["params"], band=band,
                        market_scope="all", scope="all", inputs=inputs, fallback_hours=hours,
                    )
                    summary = replay.summary()
                    estimated = sum(1 for t in replay.tickets if t.get("settlement_clock") == "estimated")
                    by_hours[hours] = dict(band=band, method=seed["name"], fallback_hours=hours,
                               estimated_tickets=estimated, total_tickets=len(replay.tickets),
                               final_cents=summary["final_capital_cents"], profit_cents=summary["net_profit_cents"],
                               roi=summary["roi"], max_drawdown_cents=summary["max_drawdown_cents"])
                # Las deltas se miden contra las 2h de produccion (el valor
                # por defecto real), nunca contra la primera duracion probada.
                two_hour = by_hours[2]
                for hours in DURATIONS:
                    row = by_hours[hours]
                    row["delta_profit_cents_vs_2h"] = row["profit_cents"] - two_hour["profit_cents"]
                    row["delta_roi_vs_2h"] = (
                        None if row["roi"] is None or two_hour["roi"] is None else row["roi"] - two_hour["roi"])
                    rows.append(row)
    duration_s = round(perf_counter() - start, 2)
    report = {"duration_s": duration_s, "rows": rows,
              "max_abs_delta_profit_cents": max((abs(r["delta_profit_cents_vs_2h"]) for r in rows), default=0)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        import csv

        with open(args.out, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
