import Link from "next/link";
import { Activity, BarChart3, ChartNoAxesCombined, Gauge, ListChecks } from "lucide-react";
import { apiFetch, getCompetitions, getShadowOperations } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import UpcomingStrategyPicks from "@/components/UpcomingStrategyPicks";
import Operations from "./Operations";
import Filters from "./Filters";
import History from "./History";
import { Equity, Reliability } from "./Charts";
import { Comparison, MarketBreakdown, Metrics } from "./Breakdowns";
import {active, chip, idle, labels, money, panel, rate, reportQuery, short, tabs, url, type Dashboard, type Search, type View} from "./dashboard";

const icons = {results: ListChecks, comparison: BarChart3, evolution: ChartNoAxesCombined, markets: Activity, calibration: Gauge};

export default async function StrategiesPage({searchParams}: {searchParams: Search}) {
  const view = Object.hasOwn(tabs, searchParams.tab ?? "") ? searchParams.tab! : "results";
  const focus = [searchParams.strategy, searchParams.focus].find(key => key && Object.hasOwn(labels, key)) ?? "original";
  const {query, period} = reportQuery(searchParams, view, focus);
  const scope = searchParams.scope === "experimental" ? "experimental" : "primary";
  const [report, competitions, operations, experimentalOperations] = await Promise.all([
    apiFetch<Dashboard>(`/publications/strategies?${query}`).catch(() => null),
    getCompetitions().catch(() => []),
    view === "results" ? getShadowOperations(scope).catch(() => null) : null,
    view === "results" && searchParams.scope === "all" ? getShadowOperations("experimental").catch(() => null) : null,
  ]);
  const search = {...searchParams, tab: view, focus};
  const stats = report?.strategies[focus];
  const band = report?.band ?? searchParams.band ?? "principal";
  const {history_page, history_size, history_search, history_market, history_outcome, history_sort,
    history_direction, compare_sort, compare_direction, ...filterState} = search;
  return <main className="min-w-0 space-y-4">
    <header>
      <Link href="/model" className="text-sm text-accent">Volver a Rendimiento del modelo</Link>
      <h1 className="mt-1 text-2xl font-bold sm:text-3xl">Laboratorio de estrategias</h1>
      <p className="mt-1 text-sm text-slate-400">Simulación prospectiva · {money(report?.stake_cents ?? 1000)} virtuales por selección</p>
    </header>
    <Filters key={url(filterState)} filters={{...filterState, period}} competitions={competitions} strategies={labels} band={band}/>
    {report && <nav aria-label="Rango de cuotas experimental" className="flex flex-wrap gap-2">
      {Object.keys(report.bands).map(value => <Link key={value} href={url({...search, band: value, history_page: undefined})}
        prefetch={false} scroll={false} aria-current={band === value ? "page" : undefined}
        className={`rounded border px-3 py-1 text-sm ${band === value ? "border-accent text-accent" : "border-surface-border text-slate-300"}`}>
        {value === "principal" ? "Principal · 1,35–1,90" : value.replaceAll(".", ",").replace("-", "–")}
      </Link>)}
    </nav>}
    <nav aria-label="Vistas del Laboratorio" className="flex gap-1 overflow-x-auto border-y border-surface-border py-2">
      {(Object.entries(tabs) as [View, string][]).map(([key, title]) => {
        const Icon = icons[key];
        return <Link key={key} href={url({...search, tab: key})} prefetch={false} scroll={false}
          aria-current={view === key ? "page" : undefined} className={`${chip} flex items-center gap-2 ${view === key ? active : idle}`}>
          <Icon aria-hidden className="h-4 w-4"/>{title}
        </Link>;
      })}
    </nav>
    <nav aria-label="Estrategia activa" className="flex gap-1.5 overflow-x-auto pb-1">
      {Object.keys(labels).map((key, index) => <Link key={key} href={url({...search, focus: key,
        strategy: search.strategy ? key : undefined, history_page: undefined})} prefetch={false} scroll={false}
        aria-current={focus === key ? "page" : undefined} title={labels[key]}
        className={`${chip} ${focus === key ? active : idle}`}>{short[index]}</Link>)}
    </nav>
    {!report || !stats ? <section role="status" className={panel}>No se pudo consultar el Laboratorio. Revisa la conexión o vuelve a aplicar los filtros.</section> : <>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{tabs[view]} <span className="text-sm font-normal text-slate-400">· {labels[focus]}</span></h2>
        <span className="text-sm text-slate-400">{report.period_summary ?
          `${report.period_summary.captured} de ${report.period_summary.scheduled} partidos del calendario con corte` :
          `${report.fixtures} partidos con corte prepartido`}</span>
      </div>
      {search.cohort === "baseline" && <p className="text-sm text-slate-400">Cortes anteriores al 30 de noviembre a las 00:00, hora de Madrid.</p>}
      {search.cohort === "prospective" && <p className="text-sm text-slate-400">Cortes desde el 30 de noviembre a las 00:00, hora de Madrid.</p>}
      {report.period_summary?.missing.length ? <details className={panel + " text-sm text-slate-300"}>
        <summary className="cursor-pointer">Partidos sin corte · {report.period_summary.missing.length}</summary>
        <ul className="mt-2 max-h-52 space-y-1 overflow-auto">{report.period_summary.missing.map(row =>
          <li key={row.match_id}><Link className="hover:text-accent" href={`/matches/${row.match_id}`}>{row.match}</Link>
            {" · "}{formatMatchDateTime(row.kickoff)}{row.status === "cancelled" ? " · Cancelado" : ""}</li>)}</ul>
      </details> : null}
      {view === "results" && <>
        <Metrics stats={stats}/>
        <Equity key={focus} selected={focus} strategies={{[focus]: stats}}/>
        {report.selection_history && <History key={url(search)} page={report.selection_history} search={search}/>}
        {search.cohort !== "baseline" && period !== "weekend" && period !== "round" && <details className={panel}>
          <summary className="mb-2 cursor-pointer font-semibold">Próximas selecciones del Laboratorio</summary>
          <UpcomingStrategyPicks upcoming={report.upcoming ?? []} names={{[focus]: labels[focus]}}/>
          <Link href="/bot-bankroll" className="mt-2 inline-block text-sm text-accent">Ver la banca de los bots</Link>
        </details>}
        <details className={panel + " space-y-3"}>
          <summary className="cursor-pointer font-semibold">Estado operativo</summary>
          {operations ? <Operations report={operations} title={scope === "experimental" ? "Experimentales" : "Principales"}/> :
            <p className="text-sm text-slate-400">Estado operativo temporalmente no disponible.</p>}
          {experimentalOperations && <Operations report={experimentalOperations} title="Experimentales"/>}
        </details>
      </>}
      {view === "comparison" && <Comparison report={report} search={search}/>}
      {view === "evolution" && <Equity key={focus} selected={focus} strategies={report.strategies} rounds={report.rounds ?? {}}/>}
      {view === "markets" && <>
        <p className="text-sm text-slate-400">Principales · {stats.by_scope.primary.selections} selecciones · ROI {rate(stats.by_scope.primary.roi)}
          {" / "}Experimentales · {stats.by_scope.experimental.selections} selecciones · ROI {rate(stats.by_scope.experimental.roi)}</p>
        <MarketBreakdown stats={stats} names={Object.fromEntries(competitions.map(row => [row.code, row.name]))} search={search}/>
      </>}
      {view === "calibration" && report.selection_calibration && <Reliability calibration={report.selection_calibration} stats={stats}/>}
    </>}
  </main>;
}
