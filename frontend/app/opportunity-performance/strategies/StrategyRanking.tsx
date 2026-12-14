"use client";

import {ResponsiveTable} from "@/components/ResponsiveTable";
import {useState} from "react";
import {ArrowDown, ArrowDownUp, ArrowUp} from "lucide-react";
import Link from "next/link";
import {METHOD_LABELS} from "@/app/capital-lab/dashboard";
import {labels, money, panel, rate, tone, url, type Search} from "./dashboard";

const variants = {all: "Todos los mercados", no_corners: "Sin córners", only_corners: "Solo córners"};
type RankingRow = {strategy: string; band: string; variant: keyof typeof variants; wins: number; losses: number;
  settled: number; current_win_streak: number; accuracy: number; profit_cents: number; roi: number | null; funded?: number};
type RankedRow = RankingRow & {rank: number};
export type RankingReport = {
  ranking: RankingRow[];
  configuration_count: number;
  stake_cents: number;
  capital_method?: string | null;
};

const collator = new Intl.Collator("es");
const quota = (row: RankedRow) => row.band === "principal" ? "1.35-1.90" : row.band;
const columns: {id: string; label: string; compare: (a: RankedRow, b: RankedRow) => number; ascending?: boolean}[] = [
  {id: "rank", label: "Puesto", compare: (a, b) => a.rank - b.rank, ascending: true},
  {id: "strategy", label: "Estrategia", compare: (a, b) => collator.compare(labels[a.strategy], labels[b.strategy]), ascending: true},
  {id: "market", label: "Mercados", compare: (a, b) => collator.compare(variants[a.variant], variants[b.variant]), ascending: true},
  {id: "band", label: "Cuota", compare: (a, b) => collator.compare(quota(a), quota(b)), ascending: true},
  {id: "accuracy", label: "Acierto", compare: (a, b) => a.accuracy - b.accuracy},
  {id: "record", label: "A/F", compare: (a, b) => a.wins - b.wins || a.losses - b.losses},
  {id: "streak", label: "Racha actual", compare: (a, b) => a.current_win_streak - b.current_win_streak},
  {id: "settled", label: "Liquidadas", compare: (a, b) => a.settled - b.settled},
  {id: "funded", label: "Financiadas", compare: (a, b) => (a.funded ?? 0) - (b.funded ?? 0)},
  {id: "profit", label: "Beneficio", compare: (a, b) => a.profit_cents - b.profit_cents},
  {id: "roi", label: "ROI", compare: (a, b) => (a.roi ?? -Infinity) === (b.roi ?? -Infinity) ? 0 : (a.roi ?? -Infinity) - (b.roi ?? -Infinity)},
];

const defaultSort = [{id: "accuracy", ascending: false}];
const bandLabel = (band: string) => band === "principal" ? "Principal · 1,35–1,90" : band.replaceAll(".", ",").replace("-", "–");

export default function StrategyRanking({report, search}: {report: RankingReport | null; search: Search}) {
  const [sort, setSort] = useState(defaultSort);
  if (!report) return <section className={panel} role="status">No se pudo consultar la clasificación.</section>;
  const order = sort.map(item => ({
    ...item, compare: columns.find(column => column.id === item.id)!.compare,
  }));
  const rows = report.ranking.map((row, i) => ({...row, rank: i + 1})).sort((a, b) => {
    for (const criterion of order) {
      const result = criterion.compare(a, b);
      if (result) return criterion.ascending ? result : -result;
    }
    return a.rank - b.rank;
  });
  return <section className={panel}>
    <h2 className="text-xl font-semibold">Mejores estrategias por acierto</h2>
    <p className="mt-1 text-sm text-slate-400">
      {report.configuration_count} combinaciones evaluadas · {report.capital_method ? (METHOD_LABELS[report.capital_method] ?? report.capital_method) : `${money(report.stake_cents)} ficticios por selección`}.
    </p>
    <p className="mb-4 text-sm text-slate-400">El acierto y la racha incluyen todas las selecciones liquidadas. {report.capital_method && "El beneficio y el ROI usan las operaciones financiadas por el método elegido. "} En caso de empate, se prioriza la muestra más amplia y después el beneficio. La racha actual cuenta los aciertos consecutivos al final del periodo seleccionado, por orden de inicio del partido. Pulsa su columna para ordenar por racha.</p>
    {rows.length > 0 && <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-400">
      <p>La última columna pulsada ordena primero. Las anteriores desempatan en el orden indicado.</p>
      {sort !== defaultSort && <button type="button" className="text-violet-300 hover:underline"
        onClick={() => setSort(defaultSort)}>Restablecer orden</button>}
    </div>}
    {rows.length ? <div className="max-h-[34rem] overflow-auto" role="region" aria-label="Clasificación de estrategias" tabIndex={0}>
      <ResponsiveTable mode="matrix" className="w-full min-w-[690px] text-left text-sm tabular-nums">
        <thead className="sticky top-0 bg-surface-raised text-slate-300"><tr>
          {columns.filter(column => column.id !== "funded" || report.capital_method).map(column => {
            const priority = sort.findIndex(item => item.id === column.id);
            const criterion = sort[priority];
            const active = priority >= 0;
            const Icon = active ? (criterion.ascending ? ArrowUp : ArrowDown) : ArrowDownUp;
            return <th key={column.id} scope="col" aria-sort={priority === 0 ? (criterion.ascending ? "ascending" : "descending") : undefined}>
              <button type="button" className="inline-flex items-center gap-1 whitespace-nowrap rounded px-3 py-2 hover:text-white focus-visible:outline focus-visible:outline-accent"
                onClick={() => setSort(current => {
                  const existing = current.find(item => item.id === column.id);
                  return [{id: column.id, ascending: existing ? !existing.ascending : (column.ascending ?? false)},
                    ...current.filter(item => item.id !== column.id)];
                })}>
                {column.label}<Icon aria-hidden className={`h-3.5 w-3.5 ${active ? "text-violet-300" : "opacity-50"}`}/>
                {active && <><span aria-hidden className="text-xs text-violet-300">{priority + 1}</span>
                  <span className="sr-only">, prioridad {priority + 1}, {criterion.ascending ? "ascendente" : "descendente"}</span></>}
              </button>
            </th>;
          })}
        </tr></thead>
        <tbody>{rows.map(row => <tr key={`${row.strategy}:${row.band}:${row.variant}`}
          className={`border-t border-surface-border hover:bg-surface-raised ${row.rank === 1 ? "bg-accent/10" : ""}`}>
          <td className="px-3 py-2 font-semibold">{row.rank}</td>
          <td className="px-3 py-2"><Link className="underline decoration-accent/60 underline-offset-4" prefetch={false}
            href={url({tab:"results", scope:search.scope ?? "all", competition:search.competition, focus:row.strategy, band:row.band, capital_method:report.capital_method ?? undefined,
              market:row.variant === "all" ? undefined : row.variant, period:search.period, cohort:search.cohort,
              date_from:search.date_from, date_to:search.date_to, round_number:search.round_number})}>{labels[row.strategy]}</Link></td>
          <td className="px-3 py-2">{variants[row.variant]}</td>
          <td className="px-3 py-2">{bandLabel(row.band)}</td>
          <td className="px-3 py-2 font-semibold">{rate(row.accuracy)}</td>
          <td className="px-3 py-2">{row.wins}/{row.losses}</td>
          <td className={`px-3 py-2 font-semibold ${row.current_win_streak > 0 ? "text-emerald-300" : "text-slate-400"}`}>{row.current_win_streak}</td>
          <td className="px-3 py-2">{row.settled}</td>
          {report.capital_method && <td className="px-3 py-2">{row.funded}</td>}
          <td className={`px-3 py-2 ${tone(row.profit_cents)}`}>{money(row.profit_cents)}</td>
          <td className={`px-3 py-2 ${tone(row.roi)}`}>{rate(row.roi)}</td>
        </tr>)}</tbody>
      </ResponsiveTable>
    </div> : <p className="text-slate-400">Todavía no hay resultados liquidados en este periodo.</p>}
  </section>;
}
