"""Compara staking plano (el que usa hoy el laboratorio, 10EUR fijos por
seleccion) contra Kelly fraccional, sobre datos REALES ya liquidados --
nunca datos sinteticos ni hipoteticos.

Reutiliza exactamente la misma consulta que `strategy_shadow.py::strategy_report`
(mismo filtro de banda, mismas estrategias, misma definicion de "liquidada")
para que la comparacion sea sobre el mismo universo que ya ves en el
Laboratorio -- este script NUNCA escribe nada en la base de datos, solo lee.

Uso (dentro del contenedor backend):
    docker compose exec backend python scripts/kelly_staking_analysis.py
    docker compose exec backend python scripts/kelly_staking_analysis.py --band 1.35-1.50 --bankroll 1000
"""

from __future__ import annotations

import argparse

from backend.app.db.database import session_scope
from backend.app.services.strategy_shadow import BANDS, in_band

STRATEGIES = ("original", "corregida")


def settled_rows(db, band: str):
    """Mismas filas que ve `strategy_report`, ya liquidadas (won/lost),
    para las dos estrategias pedidas, ordenadas por kickoff real."""
    from backend.app.db.models.core import Competition
    from backend.app.db.models.matches import Match
    from backend.app.db.models.publication import StrategyCapture
    from backend.app.normalization.competitions import CONTINENTAL_CHAMPIONS
    from backend.app.prediction.eligibility import observed_corner_total
    from backend.app.services.publication_service import selection_outcome

    query = (
        db.query(StrategyCapture, Match, observed_corner_total())
        .join(Match, Match.id == StrategyCapture.match_id)
        .join(Competition)
        .filter(StrategyCapture.captured_at < Match.kickoff_utc)
        .filter(Match.status == "finished")
    )
    rows = []
    for capture, match, corners in query.order_by(Match.kickoff_utc, Match.id).all():
        stats = match.statistics
        if corners is None and stats and stats.home_corners is not None and stats.away_corners is not None:
            if min(stats.home_corners, stats.away_corners) >= 0:
                corners = stats.home_corners + stats.away_corners
        for name in STRATEGIES:
            decision = capture.payload["decisions"].get(f"{name}:{band}")
            if not decision:
                continue
            settled = selection_outcome(decision["market"], match.home_goals, match.away_goals, corners)
            if settled is None:
                continue
            rows.append({
                "strategy": name,
                "match": f"{match.home_team.canonical_name} - {match.away_team.canonical_name}",
                "kickoff": match.kickoff_utc.isoformat(),
                "market": decision["market"],
                "price": decision["price"],
                "probability": decision["probability"],
                "ev": decision["ev"],
                "won": bool(settled),
            })
    return rows


def kelly_fraction(probability: float, price: float, k: float, cap: float) -> float:
    """f* = EV / (cuota-1); fraccional (k) y con techo duro (cap)."""
    edge = probability * price - 1
    net_odds = price - 1
    if net_odds <= 0:
        return 0.0
    f = max(0.0, edge / net_odds)
    return min(k * f, cap)


def simulate(rows, bankroll0, mode, k=None, cap=None):
    """`mode` = "flat" (10EUR fijos) o "kelly" (fraccion k, techo cap)."""
    bankroll = bankroll0
    peak = bankroll0
    max_drawdown = 0.0
    total_staked = 0.0
    curve = []
    for row in rows:
        if mode == "flat":
            stake = 10.0
        else:
            stake = bankroll * kelly_fraction(row["probability"], row["price"], k, cap)
        total_staked += stake
        profit = stake * (row["price"] - 1) if row["won"] else -stake
        bankroll += profit
        peak = max(peak, bankroll)
        max_drawdown = max(max_drawdown, peak - bankroll)
        curve.append(bankroll)
    return {
        "final_bankroll": bankroll,
        "profit": bankroll - bankroll0,
        "roi_over_bankroll0": (bankroll - bankroll0) / bankroll0 if bankroll0 else None,
        "total_staked": total_staked,
        "roi_over_staked": (bankroll - bankroll0) / total_staked if total_staked else None,
        "max_drawdown": max_drawdown,
        "min_bankroll": min(curve) if curve else bankroll0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--band", default="1.35-1.50", choices=list(BANDS))
    parser.add_argument("--bankroll", type=float, default=1000.0)
    args = parser.parse_args()

    with session_scope() as db:
        rows = settled_rows(db, args.band)

    print(f"Banda: {args.band} ({BANDS[args.band][0]}-{BANDS[args.band][1]})")
    print(f"Banca de referencia inicial: {args.bankroll:.2f} EUR\n")

    for strategy in STRATEGIES:
        strategy_rows = [r for r in rows if r["strategy"] == strategy]
        n = len(strategy_rows)
        wins = sum(r["won"] for r in strategy_rows)
        print(f"=== Estrategia: {strategy} ({n} liquidadas, {wins} ganadas, {wins/n*100:.1f}% acierto si n>0) ===" if n else f"=== Estrategia: {strategy} (0 liquidadas en esta banda) ===")
        if not n:
            print()
            continue

        print(f"{'#':>3} {'Partido':35s} {'Mercado':14s} {'Cuota':>6s} {'Prob.':>6s} {'EV':>6s} {'Result.':>7s}")
        for i, r in enumerate(strategy_rows, 1):
            print(f"{i:>3} {r['match'][:35]:35s} {r['market'][:14]:14s} {r['price']:6.2f} {r['probability']*100:5.1f}% {r['ev']*100:5.1f}% {'GANA' if r['won'] else 'pierde':>7s}")

        flat = simulate(strategy_rows, args.bankroll, "flat")
        half_kelly = simulate(strategy_rows, args.bankroll, "kelly", k=0.5, cap=0.10)
        quarter_kelly = simulate(strategy_rows, args.bankroll, "kelly", k=0.25, cap=0.05)

        print()
        print(f"{'Metodo':18s} {'Apostado':>10s} {'Banca final':>12s} {'Beneficio':>10s} {'ROI/banca0':>10s} {'ROI/apostado':>12s} {'Caida max':>10s}")
        for label, result in (("Plano 10EUR", flat), ("Kelly 1/2 (tope 10%)", half_kelly), ("Kelly 1/4 (tope 5%)", quarter_kelly)):
            print(f"{label:18s} {result['total_staked']:10.2f} {result['final_bankroll']:12.2f} {result['profit']:10.2f} "
                  f"{(result['roi_over_bankroll0'] or 0)*100:9.1f}% {(result['roi_over_staked'] or 0)*100:11.1f}% {result['max_drawdown']:10.2f}")
        print()


if __name__ == "__main__":
    main()
