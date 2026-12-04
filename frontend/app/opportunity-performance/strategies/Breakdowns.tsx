import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import type {ShadowEconomics} from "@/lib/api";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {ComparisonCharts} from "./Charts";
import {labels, money, number, panel, rate, tone, url, type Dashboard, type Search} from "./dashboard";

const columns = [
  ["selections", "Selecciones"], ["settled", "Liquidadas"], ["wins", "A/F"], ["accuracy", "Acierto"],
  ["profit_cents", "Neto"], ["roi", "ROI"], ["drawdown_cents", "Caída máx."],
  ["mean_odds", "Cuota media"], ["mean_probability", "Prob. media"], ["mean_ev", "EV medio"],
] as const;
const value = (row: ShadowEconomics, key: typeof columns[number][0]) => {
  if (key === "wins") return `${row.wins}/${row.losses}`;
  if (key === "profit_cents" || key === "drawdown_cents") return money(row.settled ? row[key] : null);
  if (key === "selections" || key === "settled") return row[key];
  return key === "mean_odds" ? number(row[key]) : rate(row[key]);
};

export function Comparison({report, search}: {report: Dashboard; search: Search}) {
  const sort = columns.find(([key]) => key === search.compare_sort)?.[0];
  const direction = search.compare_direction === "asc" ? "asc" : "desc";
  const entries = Object.keys(labels).filter(key => key in report.strategies).map(key => [key, report.strategies[key]] as const);
  if (sort) {
    const field = (row: ShadowEconomics) => (sort === "drawdown_cents" || sort === "profit_cents") && !row.settled ? null : row[sort];
    entries.sort(([, a], [, b]) => {
      const first = field(a), second = field(b);
      if (first === null || second === null) return Number(first === null) - Number(second === null);
      return (direction === "asc" ? 1 : -1) * (first - second);
    });
  } else if (search.compare_sort === "strategy") {
    entries.sort(([a], [b]) => (direction === "asc" ? 1 : -1) * labels[a].localeCompare(labels[b], "es"));
  }
  return <div className="space-y-4">
    <section className={panel}>
      <h2 className="font-semibold">Resultados a cuota ejecutable</h2>
      <p className="my-2 text-sm text-slate-400">Consulta el número de selecciones liquidadas junto al ROI y al acierto.</p>
      <div className="overflow-x-auto">
        <ResponsiveTable mode="matrix" className="w-full whitespace-nowrap text-left text-sm">
          <thead><tr>{([["strategy", "Estrategia"], ...columns] as const).map(([key, title]) =>
            <th key={key} scope="col" className="px-3 py-2" aria-sort={search.compare_sort === key ?
              direction === "asc" ? "ascending" : "descending" : undefined}>
              <Link className="hover:text-accent" href={url({...search, compare_sort: key,
                compare_direction: search.compare_sort === key && direction === "desc" ? "asc" : "desc"})} prefetch={false} scroll={false}>
                {title}{search.compare_sort === key ? direction === "asc" ? " ↑" : " ↓" : ""}
              </Link>
            </th>)}</tr></thead>
          <tbody className="divide-y divide-surface-border">{entries.map(([key, row]) =>
            <tr key={key} className="relative hover:bg-surface-raised/60 [&>td]:px-3 [&>td]:py-2.5">
              <td><Link className="font-medium text-accent hover:underline after:absolute after:inset-0" prefetch={false}
                href={url({...search, tab: "results", focus: key, history_page: undefined})}>{labels[key]}</Link></td>
              {columns.map(([metric]) => <td key={metric} className={metric === "roi" ? tone(row.roi) : ""}>{value(row, metric)}</td>)}
            </tr>)}</tbody>
        </ResponsiveTable>
      </div>
    </section>
    <ComparisonCharts strategies={report.strategies}/>
    <section className={panel + " overflow-x-auto"}>
      <h2 className="font-semibold">Calidad probabilística en mercados comunes</h2>
      <p className="my-2 text-sm text-slate-400">Observaciones compartidas por las estrategias, con independencia del rango de cuota.</p>
      <ResponsiveTable mode="matrix" className="w-full whitespace-nowrap text-left text-sm">
        <thead><tr>{["Estrategia", "Observaciones", "Brier", "Log Loss"].map(title => <th key={title} scope="col" className="p-2">{title}</th>)}</tr></thead>
        <tbody className="divide-y divide-surface-border">{entries.map(([key, row]) =>
          <tr key={key} className="[&>td]:p-2"><td>{labels[key]}</td><td>{row.common_quality.n}</td>
            <td>{number(row.common_quality.brier)}</td><td>{number(row.common_quality.log_loss)}</td></tr>)}</tbody>
      </ResponsiveTable>
    </section>
  </div>;
}

export function MarketBreakdown({stats, names, search}: {
  stats: Dashboard["strategies"][string]; names: Record<string, string>; search: Search;
}) {
  const sections = [
    {title: "Por mercado", label: "Mercado", rows: stats.by_market,
      display: (key: string) => MARKET_DISPLAY_NAMES[key] ?? key,
      link: (key: string) => url({...search, tab: "history", history_market: key, history_page: undefined})},
    {title: "Por competición", label: "Competición", rows: Object.fromEntries(Object.entries(stats.by_league).filter(([, row]) => row.selections)),
      display: (key: string) => names[key] ?? key,
      link: (key: string) => url({...search, tab: "history", competition: key, history_page: undefined})},
  ];
  return <div className="space-y-4">{sections.map(section =>
    <section key={section.title} className={panel}>
      <h2 className="font-semibold">{section.title}</h2>
      {Object.keys(section.rows).length ? <div className="mt-2 overflow-x-auto">
        <ResponsiveTable mode="matrix" className="w-full whitespace-nowrap text-left text-sm">
          <thead><tr>{[section.label, "Selecciones", "Liquidadas", "Aciertos", "Fallos", "Acierto", "Cuota media", "Prob. media", "EV medio", "Neto", "ROI"]
            .map(title => <th key={title} scope="col" className="p-2">{title}</th>)}</tr></thead>
          <tbody className="divide-y divide-surface-border">{Object.entries(section.rows).sort(([, a], [, b]) => b.selections - a.selections).map(([key, row]) =>
            <tr key={key} className="[&>td]:p-2">
              <td><Link prefetch={false} className="font-medium text-accent hover:underline" href={section.link(key)}>{section.display(key)}</Link></td>
              <td>{row.selections}</td><td>{row.settled}</td><td>{row.wins}</td><td>{row.losses}</td><td>{rate(row.accuracy)}</td>
              <td>{number(row.mean_odds)}</td><td>{rate(row.mean_probability)}</td><td>{rate(row.mean_ev)}</td>
              <td>{money(row.settled ? row.profit_cents : null)}</td><td className={tone(row.roi)}>{rate(row.roi)}</td>
            </tr>)}</tbody>
        </ResponsiveTable>
      </div> : <p className="mt-2 text-sm text-slate-400">No hay selecciones para estos filtros.</p>}
    </section>)}</div>;
}

export function Metrics({stats}: {stats: ShadowEconomics}) {
  const pending = stats.selections - stats.settled - stats.void;
  const items = [
    ["Selecciones", stats.selections], ["Liquidadas", stats.settled], ["Aciertos", stats.wins, "text-emerald-400"],
    ["Fallos", stats.losses, "text-red-400"], ["Pendientes", pending, "text-amber-300"], ["Acierto", rate(stats.accuracy)],
    ["Beneficio neto", money(stats.settled ? stats.profit_cents : null), stats.settled ? tone(stats.profit_cents) : ""],
    ["ROI", rate(stats.roi), tone(stats.roi)], ["Caída máxima", money(stats.settled ? stats.drawdown_cents : null)],
    ["Cuota media", number(stats.mean_odds)], ["Prob. media", rate(stats.mean_probability)], ["EV medio", rate(stats.mean_ev)],
  ];
  const distribution = [["Aciertos", stats.wins, "bg-emerald-400"], ["Fallos", stats.losses, "bg-red-400"],
    ["Pendientes", pending, "bg-amber-300"], ["Anuladas", stats.void, "bg-slate-500"]] as const;
  return <section className={panel}>
    <h2 className="font-semibold">Resultados de la estrategia</h2>
    <dl className="my-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
      {items.map(([label, amount, color]) => <div key={label} className="rounded-lg border border-surface-border bg-surface-raised/40 p-3">
        <dt className="text-xs text-slate-400">{label}</dt>
        <dd className={`mt-1 text-lg font-semibold tabular-nums ${color ?? ""}`}>{amount}</dd>
      </div>)}
    </dl>
    {stats.selections > 0 && <>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-surface-raised" aria-hidden="true">
        {distribution.map(([label, count, color]) => <div key={label} className={color} style={{width: `${100 * count / stats.selections}%`}}/>)}
      </div>
      <ul className="mt-2 flex flex-wrap gap-3 text-xs text-slate-400">{distribution.map(([label, count, color]) =>
        <li key={label} className="flex items-center gap-1.5"><span className={`h-2 w-2 rounded-full ${color}`}/>{label} {count}</li>)}</ul>
    </>}
    {stats.roi_interval && <p className="mt-2 text-xs text-slate-400">Intervalo del ROI · {rate(stats.roi_interval[0])} a {rate(stats.roi_interval[1])}</p>}
  </section>;
}
