import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import type {ShadowEconomics} from "@/lib/api";
import {
  METHOD_LABELS, STRATEGY_LABELS, STRESS_TEST_METHODS, money, panel, rate, tone,
  type CapitalReport, type CapitalSummary, type ComparisonRow, type EquityPoint, type RiskResult,
} from "./dashboard";

/** Adapta el resumen de Capital al formato `ShadowEconomics` del Laboratorio
 * de Estrategias, para reutilizar directamente `Equity`/`ComparisonCharts`
 * de `../opportunity-performance/strategies/Charts` sin forkear ese fichero.
 * Solo funciona cuando la clave coincide con una de las 8 estrategias
 * (comparación "por estrategia"); al comparar por método se usa `ComparisonTable` abajo. */
export function toShadowEconomics(summary: CapitalSummary, curve: EquityPoint[]): ShadowEconomics {
  const wins = summary.sports_wins ?? summary.wins;
  const losses = summary.sports_losses ?? summary.losses;
  const settled = wins + losses;
  return {
    selections: summary.operations, settled, wins, losses, void: 0,
    accuracy: settled ? wins / settled : null,
    mean_odds: null, mean_probability: null, mean_ev: null,
    profit_cents: summary.net_profit_cents, roi: summary.roi, drawdown_cents: summary.max_drawdown_cents,
    roi_interval: null,
    curve: curve.map(point => ({at: point.at, profit_cents: point.equity_cents - summary.initial_capital_cents})),
  };
}

export function SummaryCards({summary, mode}: {summary: CapitalSummary; mode: string}) {
  const cards: [string, string, string?][] = [
    ["Capital inicial", money(summary.initial_capital_cents)],
    ["Capital final", money(summary.final_capital_cents), tone(summary.net_profit_cents)],
    ["Capital disponible", money(summary.available_cents)],
    ["Capital comprometido", money(summary.committed_cents)],
    ["Beneficio neto", money(summary.net_profit_cents), tone(summary.net_profit_cents)],
    ["Crecimiento del capital", rate(summary.growth_pct), tone(summary.growth_pct)],
    ["ROI sobre volumen virtual", rate(summary.roi), tone(summary.roi)],
    ["Operaciones", String(summary.operations)],
    ["Ganadas / Perdidas", `${summary.wins} / ${summary.losses}`],
    ["Pendientes", String(summary.pending)],
    ["Abstenciones de capital", String(summary.abstained)],
    ["Caída máxima", `${money(summary.max_drawdown_cents)} (${rate(summary.max_drawdown_pct)})`],
  ];
  return <div className="space-y-2">
    <p className="text-xs text-slate-400">
      {mode === "historical" ?
        "Simulación histórica sobre capturas ya liquidadas. Nunca confundir con un resultado prospectivo real." :
        "Seguimiento prospectivo: decisiones congeladas antes de cada partido, con capital virtual propio."}
      {" "}Crecimiento y ROI son métricas distintas: crecimiento compara el capital final con el inicial; ROI lo compara con el volumen virtual total apostado.
    </p>
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
      {cards.map(([label, value, toneClass]) => <div key={label} className={panel}>
        <dt className="text-xs text-slate-400">{label}</dt>
        <dd className={`mt-1 text-lg font-semibold tabular-nums ${toneClass ?? ""}`}>{value}</dd>
      </div>)}
    </div>
  </div>;
}

export function ComparisonTable({comparison, labelFor}: {
  comparison: {compare_by: string; note: string; rows: ComparisonRow[]}; labelFor: (row: ComparisonRow) => string;
}) {
  return <section className={panel + " overflow-x-auto"}>
    <h2 className="font-semibold">Comparativa {comparison.compare_by === "strategy" ? "entre estrategias" : "entre métodos de capital"}</h2>
    <p className="my-2 text-xs text-amber-300">{comparison.note}</p>
    <ResponsiveTable mode="matrix" className="w-full min-w-[820px] whitespace-nowrap text-left text-sm">
      <thead><tr>{["Escenario", "Capital inicial", "Capital final", "Beneficio neto", "Crecimiento", "ROI", "Volumen liquidado", "Comprometido",
        "Operaciones", "Abstenciones", "Muestra", "Caída máxima"].map(label =>
        <th key={label} scope="col" className="px-2 py-2 text-xs text-slate-400">{label}</th>)}</tr></thead>
      <tbody className="divide-y divide-surface-border">{comparison.rows.map(row => <tr key={labelFor(row)} className="[&>td]:px-2 [&>td]:py-2">
        <td className="font-medium">{labelFor(row)}{STRESS_TEST_METHODS.has(row.method) && comparison.compare_by === "method" ?
          <span className="ml-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">prueba de estrés</span> : null}</td>
        <td>{money(row.initial_capital_cents)}</td><td>{money(row.final_capital_cents)}</td>
        <td className={tone(row.net_profit_cents)}>{money(row.net_profit_cents)}</td>
        <td className={tone(row.growth_pct)}>{rate(row.growth_pct)}</td><td className={tone(row.roi)}>{rate(row.roi)}</td>
        <td>{money(row.volume_cents)}</td><td>{money(row.committed_cents)}</td><td>{row.operations}</td><td>{row.abstained}</td><td>{row.sample_size}</td>
        <td>{money(row.max_drawdown_cents)}</td>
      </tr>)}</tbody>
    </ResponsiveTable>
  </section>;
}

export function RiskPanel({risk}: {risk: RiskResult}) {
  if (risk.insufficient_data) {
    return <section className={panel}><p className="text-sm text-slate-400">Muestra insuficiente para un análisis de riesgo fiable con estos filtros.</p></section>;
  }
  const cards: [string, string][] = [
    ["Capital final mediano", money(risk.median_final_cents)],
    ["Percentil 5", money(risk.p5_final_cents)], ["Percentil 25", money(risk.p25_final_cents)],
    ["Percentil 75", money(risk.p75_final_cents)], ["Percentil 95", money(risk.p95_final_cents)],
    ["Probabilidad de pérdidas", rate(risk.probability_of_loss)],
    ["Caída máxima mediana", money(risk.max_drawdown_median_cents)],
    ["Caída máxima · percentil 95", money(risk.max_drawdown_p95_cents)],
    ["CVaR (cola del 5 %)", money(risk.cvar_5pct_cents)],
  ];
  return <section className={panel + " space-y-3"}>
    <h2 className="font-semibold">Análisis de riesgo · {risk.n_paths.toLocaleString("es-ES")} trayectorias (semilla {risk.seed})</h2>
    <p className="text-xs text-slate-400">{risk.assumptions}</p>
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {cards.map(([label, value]) => <div key={label} className="rounded-lg border border-surface-border p-3">
        <dt className="text-xs text-slate-400">{label}</dt><dd className="mt-1 text-base font-semibold tabular-nums">{value}</dd>
      </div>)}
    </div>
    {risk.stress && <div className="capital-table-scroll">
      <ResponsiveTable mode="matrix" className="capital-data-table">
        <thead><tr><th>Acierto hipotético</th><th>Capital mediano</th><th>Probabilidad de pérdida</th><th>CVaR final</th></tr></thead>
        <tbody>{Object.entries(risk.stress).map(([level, row]) => <tr key={level}>
          <td>{level} %</td><td>{money(row.median_final_cents)}</td><td>{rate(row.probability_of_loss)}</td>
          <td>{money(row.cvar_5pct_cents)}</td>
        </tr>)}</tbody>
      </ResponsiveTable>
    </div>}
    {risk.evidence_by_sample_size && Object.keys(risk.evidence_by_sample_size).length > 0 && <div>
      <h3 className="mb-1 font-medium">Evolución de la evidencia por tamaño de muestra</h3>
      <p className="mb-2 text-xs text-slate-400">Un tamaño mayor no es una garantía automática de significación estadística.</p>
      <ResponsiveTable mode="matrix" className="w-full max-w-md whitespace-nowrap text-left text-sm">
        <thead><tr>{["n", "Acierto", "Beneficio", "ROI"].map(label => <th key={label} className="px-2 py-1 text-xs text-slate-400">{label}</th>)}</tr></thead>
        <tbody className="divide-y divide-surface-border">
          {Object.values(risk.evidence_by_sample_size).map(row => <tr key={row.n} className="[&>td]:px-2 [&>td]:py-1">
            <td>{row.n}</td><td>{rate(row.accuracy)}</td><td className={tone(row.profit_cents)}>{money(row.profit_cents)}</td>
            <td className={tone(row.roi)}>{rate(row.roi)}</td>
          </tr>)}
        </tbody>
      </ResponsiveTable>
    </div>}
  </section>;
}

export function LiveTracking({report}: {report: CapitalReport}) {
  const live = report.live;
  return <section className={panel + " space-y-3"}>
    <h2 className="font-semibold">Seguimiento en directo</h2>
    <p className="text-xs text-slate-400">
      {live?.created_at ? `Inicio del escenario ${new Date(live.created_at).toLocaleString("es-ES",{timeZone:"Europe/Madrid"})}.` :
        "La tabla muestra los escenarios persistidos para esta combinación."}
      {" "}Cada escenario conserva su capital y sus decisiones.
    </p>
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <div className="rounded-lg border border-surface-border p-3"><dt className="text-xs text-slate-400">Capital disponible</dt>
        <dd className="mt-1 text-lg font-semibold">{money(report.summary.available_cents)}</dd></div>
      <div className="rounded-lg border border-surface-border p-3"><dt className="text-xs text-slate-400">Capital comprometido</dt>
        <dd className="mt-1 text-lg font-semibold">{money(report.summary.committed_cents)}</dd></div>
      <div className="rounded-lg border border-surface-border p-3"><dt className="text-xs text-slate-400">Operaciones</dt>
        <dd className="mt-1 text-lg font-semibold">{report.summary.operations}</dd></div>
      <div className="rounded-lg border border-surface-border p-3"><dt className="text-xs text-slate-400">Pendientes</dt>
        <dd className="mt-1 text-lg font-semibold">{report.summary.pending}</dd></div>
    </div>
    {!!live?.scenarios?.length && <div className="overflow-auto"><ResponsiveTable mode="matrix" className="w-full whitespace-nowrap text-left text-xs">
      <thead><tr>{["Escenario","Inicio","Última actualización","Inicial","Actual","Disponible","Comprometido","Neto","Pendientes","Liquidadas","Estado"].map(c=><th className="p-2" key={c}>{c}</th>)}</tr></thead>
      <tbody>{live.scenarios.map(row=><tr key={row.id} className="border-t border-surface-border">
        {[row.scope||"Acumulado",new Date(row.created_at).toLocaleString("es-ES",{timeZone:"Europe/Madrid"}),
          new Date(row.updated_at).toLocaleString("es-ES",{timeZone:"Europe/Madrid"}),money(row.initial_capital_cents),
          money(row.equity_cents),money(row.available_cents),money(row.committed_cents),money(row.equity_cents-row.initial_capital_cents),
          row.selected-row.settled,row.settled,row.selected?"Con operaciones":"En espera"].map((item,i)=><td key={i} className="p-2">{item}</td>)}
      </tr>)}</tbody>
    </ResponsiveTable></div>}
    <div>
      <h3 className="mb-1 font-medium">Decisiones recientes</h3>
      {live?.recent_tickets.length ? <ul className="space-y-1 text-sm">
        {live.recent_tickets.map((t, i) => <li key={`${t.match_id}-${i}`} className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border/60 py-1">
          <Link href={`/matches/${t.match_id}`} className="hover:text-accent">{t.match}</Link>
          <span className="text-xs text-slate-400">{t.market ?? "sin selección"} · {money(t.stake_cents)} · {t.status}</span>
        </li>)}
      </ul> : <p className="text-sm text-slate-400">Sin decisiones recientes para este escenario.</p>}
    </div>
  </section>;
}

export {METHOD_LABELS, STRATEGY_LABELS};
