import Link from "next/link";
import {Activity, BarChart3, ChartNoAxesCombined, Gauge, Radio} from "lucide-react";
import {apiFetch, getCompetitions} from "@/lib/api";
import {Equity, ComparisonCharts} from "../opportunity-performance/strategies/Charts";
import Filters, {type CapitalFilters} from "./Filters";
import History from "./History";
import {ComparisonTable, LiveTracking, RiskPanel, SummaryCards, toShadowEconomics} from "./Panels";
import {
  METHOD_LABELS, STRATEGY_LABELS, panel, reportQuery, tabs, url, type CapitalReport, type Search, type View,
} from "./dashboard";

const icons: Record<View, typeof Gauge> = {
  simulator: Gauge, comparison: BarChart3, evolution: ChartNoAxesCombined, risk: Activity, live: Radio,
};

export default async function CapitalLabPage({searchParams}: {searchParams: Search}) {
  const view = Object.hasOwn(tabs, searchParams.tab ?? "") ? searchParams.tab! : "simulator";
  const search: Search = {...searchParams, tab: view};
  const query = reportQuery(search, view);
  const [report, competitions] = await Promise.all([
    apiFetch<CapitalReport>(`/capital-lab/report?${query}`).catch(() => null),
    getCompetitions().catch(() => []),
  ]);
  const {history_search, history_status, history_sort, history_direction, history_page, history_size, tab,
    ...filterState} = search;
  const strategy = report?.strategy ?? search.strategy ?? "original";
  const method = report?.method ?? search.method ?? "fijo_10";

  return <div className="mx-auto max-w-[1400px] space-y-4 p-4 sm:p-6">
    <header>
      <h1 className="text-xl font-semibold">Laboratorio de Capital</h1>
      <p className="text-sm text-slate-400">
        Investigación con capital exclusivamente virtual sobre las selecciones ya congeladas del Laboratorio de
        Estrategias. Nunca modifica las 8 estrategias, sus fórmulas, las 6 bandas de cuota, los modelos ni el
        selector oficial.
      </p>
    </header>
    <Filters key={url(filterState as CapitalFilters)} filters={filterState as CapitalFilters} competitions={competitions}/>
    <nav aria-label="Pestañas del Laboratorio de Capital" className="flex flex-wrap gap-2">
      {(Object.entries(tabs) as [View, string][]).map(([key, title]) => {
        const Icon = icons[key];
        return <Link key={key} href={url({...search, tab: key})} prefetch={false} scroll={false}
          aria-current={view === key ? "page" : undefined}
          className={`flex items-center gap-1.5 rounded-md border px-3 py-2 text-sm ${view === key ?
            "border-accent/70 bg-accent/20 text-white" : "border-surface-border text-slate-300 hover:bg-surface-raised"}`}>
          <Icon className="h-4 w-4" aria-hidden/>{title}
        </Link>;
      })}
    </nav>

    {!report ? <section role="status" className={panel}>No se pudo consultar el Laboratorio de Capital. Revisa la conexión o vuelve a aplicar los filtros.</section> : <>
      <p className="text-sm text-slate-400">
        {STRATEGY_LABELS[strategy] ?? strategy} · {METHOD_LABELS[method] ?? method} · banda {report.band} ·
        {" "}{report.mode === "historical" ? "simulación histórica" : "seguimiento prospectivo"}
        {report.is_stress_test && <span className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 text-xs text-amber-300">prueba de estrés</span>}
      </p>

      <div className="grid gap-4 lg:grid-cols-[1.1fr_1fr]">
        <div className="space-y-4">
          <SummaryCards summary={report.summary} mode={report.mode}/>
          {view === "simulator" && <Equity key={strategy} selected={strategy}
            strategies={{[strategy]: toShadowEconomics(report.summary, report.equity_curve ?? [])}}/>}
          {view === "evolution" && <Equity key={strategy} selected={strategy}
            strategies={{[strategy]: toShadowEconomics(report.summary, report.equity_curve ?? [])}} rounds={{}}/>}
          {view === "comparison" && report.comparison &&
            <ComparisonTable comparison={report.comparison} labelFor={row =>
              report.comparison!.compare_by === "strategy" ? (STRATEGY_LABELS[row.strategy] ?? row.strategy) :
                (METHOD_LABELS[row.method] ?? row.method)}/>}
          {view === "risk" && report.risk && <RiskPanel risk={report.risk}/>}
          {view === "live" && <LiveTracking report={report}/>}
        </div>
        <div className="space-y-4">
          {view === "comparison" ? <ComparisonCharts strategies={{[strategy]: toShadowEconomics(report.summary, report.equity_curve ?? [])}}/> :
            <section className={panel}>
              <h2 className="font-semibold">Nota metodológica</h2>
              <p className="mt-2 text-sm text-slate-400">
                Las operaciones se congelan antes del partido y se liquidan con el mismo resultado real que usa el
                Laboratorio de Estrategias. Nunca se recalculan decisiones pasadas al conocerse el resultado.
              </p>
            </section>}
        </div>
      </div>

      {report.history && <History page={report.history} search={search}/>}
    </>}
  </div>;
}
