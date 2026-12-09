import {EarlyPayoutSummary} from "@/components/LabSettlement";
import Link from "next/link";
import { Activity, BarChart3, CalendarClock, ChartNoAxesCombined, Gauge, Layers3, ListChecks, ScrollText, Trophy } from "lucide-react";
import { apiFetch, getCompetitions, getShadowOperations } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import ConsensusResearch from "./ConsensusResearch";
import ExperimentalCalibration from "./ExperimentalCalibration";
import NextMatches from "./NextMatches";
import Operations from "./Operations";
import Filters from "./Filters";
import History from "./History";
import StrategyRanking, {type RankingReport} from "./StrategyRanking";
import ResultsOverview, {FootballHeader} from "./ResultsOverview";
import "./lab.css";
import { Equity, Reliability } from "./Charts";
import { Comparison, MarketBreakdown, Metrics } from "./Breakdowns";
import {active, chip, idle, labels, panel, rate, reportQuery, short, tabs, url, type Dashboard, type Search, type View} from "./dashboard";

const icons = {upcoming: CalendarClock, results: ListChecks, history: ScrollText, comparison: BarChart3, evolution: ChartNoAxesCombined, markets: Activity, calibration: Gauge, consensus: Layers3, ranking: Trophy};

export default async function StrategiesPage({searchParams}: {searchParams: Search}) {
  const view = Object.hasOwn(tabs, searchParams.tab ?? "") ? searchParams.tab! : "results";
  const focus = [searchParams.strategy, searchParams.focus].find(key => key && Object.hasOwn(labels, key)) ?? "original";
  const filters = {
    ...((view === "upcoming" || view === "ranking") && !searchParams.scope ? {...searchParams, scope: "all"} : searchParams),
    capital_method: searchParams.capital_method ?? "fijo_10",
  };
  const {query, period} = reportQuery(filters, view, focus);
  const scope = filters.scope === "experimental" ? "experimental" : "primary";
  const wantsOperations = view === "upcoming" || view === "history";
  const [report, competitions, operations, experimentalOperations, ranking, capitalMethods] = await Promise.all([
    view === "ranking" ? Promise.resolve(null) : apiFetch<Dashboard>(`/publications/strategies?${query}`).catch(() => null),
    getCompetitions().catch(() => []),
    wantsOperations ? getShadowOperations(scope).catch(() => null) : null,
    wantsOperations && filters.scope === "all" ? getShadowOperations("experimental").catch(() => null) : null,
    view === "ranking" ? apiFetch<RankingReport>(`/publications/strategies?${query}`).catch(() => null) : null,
    apiFetch<string[]>("/capital-lab/methods").catch(() => []),
  ]);
  const search = {...filters, tab: view, focus};
  const stats = report?.strategies[focus];
  const band = report?.band ?? searchParams.band ?? "principal";
  const {history_page, history_size, history_search, history_market, history_outcome, history_sort,
    history_direction, compare_sort, compare_direction, upcoming_page, ...filterState} = search;
  return <div className="lab-shell">
    <FootballHeader/>
    <div className="my-3"><ExperimentalCalibration/></div>
    <Filters key={url(filterState)} filters={{...filterState, period}} competitions={competitions} strategies={labels}
      band={band} bands={Object.keys(report?.bands ?? {principal: 1, "1.20-1.34": 1, "1.35-1.50": 1, "1.51-1.70": 1, "1.71-1.90": 1, "1.20-1.90": 1, "1.30-1.70": 1})}
      capitalMethods={capitalMethods}/>
    {view !== "upcoming" && view !== "consensus" && view !== "ranking" && <nav aria-label="Estrategia activa" className="lab-strategy-selector">
      {Object.keys(labels).map((key, index) => <Link key={key} href={url({...search, focus: key,
        strategy: search.strategy ? key : undefined, history_page: undefined, upcoming_page: undefined,
        strategy_only: undefined})} prefetch={false} scroll={false}
        aria-current={focus === key ? "page" : undefined} title={labels[key]}>{short[index]}</Link>)}
    </nav>}
    {/* La pestaña "Proximos partidos" de aqui SIEMPRE lleva a la
        comparativa de las 8 estrategias (nunca filtrada) -- solo el boton
        propio del box de una estrategia en Resultados manda
        `strategy_only`, ver ResultsOverview.tsx. */}
    <nav aria-label="Vistas del Laboratorio" className={`lab-secondary-nav ${view === "results" ? "lab-secondary-footer" : ""}`}>
      {(Object.entries(tabs) as [View, string][]).map(([key, title]) => {
        const Icon = icons[key];
        return <Link key={key} href={url({...search, tab: key, strategy_only: undefined})} prefetch={false} scroll={false}
          aria-current={view === key ? "page" : undefined}><Icon aria-hidden/>{title}</Link>;
      })}
    </nav>
    {view === "ranking" ? <StrategyRanking report={ranking} search={search}/> : !report || !stats ? <section role="status" className={panel}>No se pudo consultar el Laboratorio. Revisa la conexión o vuelve a aplicar los filtros.</section> : <>
      {view !== "results" && <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{tabs[view]} {(view !== "upcoming" || search.strategy_only === "1") &&
          <span className="text-sm font-normal text-slate-400">· {labels[focus]}</span>}</h2>
        <span className="text-sm text-slate-400">{report.period_summary ?
          `${report.period_summary.captured} de ${report.period_summary.scheduled} partidos del calendario con corte` :
          `${report.fixtures} partidos con corte prepartido`}</span>
      </div>}
      {view !== "results" && search.cohort === "baseline" && <p className="text-sm text-slate-400">Cortes anteriores al 30 de noviembre a las 00:00, hora de Madrid.</p>}
      {view !== "results" && search.cohort === "prospective" && <p className="text-sm text-slate-400">Cortes desde el 30 de noviembre a las 00:00, hora de Madrid.</p>}
      {view === "history" && report.period_summary?.missing.length ? <details className={panel + " text-sm text-slate-300"}>
        <summary className="cursor-pointer">Partidos del periodo sin evaluación registrada · {report.period_summary.missing.length}</summary>
        <p className="mt-2">El Laboratorio aún no tiene una evaluación prepartido guardada para estos encuentros.</p>
        <ul className="mt-2 max-h-52 space-y-1 overflow-auto">{report.period_summary.missing.map(row =>
          <li key={row.match_id}><Link className="hover:text-accent" href={`/matches/${row.match_id}`}>{row.match}</Link>
            {" · "}{formatMatchDateTime(row.kickoff)}{row.status === "cancelled" ? " · Cancelado" : ""}</li>)}</ul>
      </details> : null}
      {view === "upcoming" && <div className="space-y-3">
        <nav className="flex flex-wrap gap-2" aria-label="Accesos rápidos al calendario">
          <Link className={`${chip} ${idle}`} href={url({...search, scope: "all", competition: undefined,
            period: "season", cohort: undefined, upcoming_page: undefined, strategy_only: undefined})}>Todos los próximos</Link>
          <Link className={`${chip} ${idle}`} href={url({...search, scope: "experimental", competition: "copa_del_rey",
            period: "season", cohort: undefined, upcoming_page: undefined, strategy_only: undefined})}>Copa del Rey</Link>
        </nav>
        <NextMatches
        operations={search.cohort === "baseline" || period === "round" || period === "weekend" ? [] : [operations, experimentalOperations]}
        captured={report.upcoming ?? []} names={Object.fromEntries(competitions.map(row => [row.code, row.name]))}
        search={{...search, date_from: period === "custom" ? search.date_from : undefined,
          date_to: period === "custom" ? search.date_to : undefined}}
        recentPeriod={search.cohort === "baseline" || period === "round" || period === "weekend"}/>
      </div>}
      {view === "results" && <ResultsOverview report={report} stats={stats} focus={focus} search={search} competitions={competitions}/>}
      {view === "history" && <>
        <EarlyPayoutSummary stats={stats?.early_payout}/>
        {report.selection_history && <History key={url(search)} page={report.selection_history} search={search}/>}
        <details className={panel + " space-y-3"}>
          <summary className="cursor-pointer font-semibold">Estado operativo</summary>
          {operations ? <Operations report={operations} title={scope === "experimental" ? "Experimentales" : "Principales"}/> :
            <p className="text-sm text-slate-400">Estado operativo temporalmente no disponible.</p>}
          {experimentalOperations && <Operations report={experimentalOperations} title="Experimentales"/>}
        </details>
      </>}
      {view === "consensus" && <ConsensusResearch search={search}/>}
      {(view === "comparison" || view === "evolution" || view === "markets") && <EarlyPayoutSummary stats={stats?.early_payout}/>}
      {view === "comparison" && <Comparison report={report} search={search}/>}
      {view === "evolution" && <><Equity key={focus} selected={focus} strategies={report.strategies} rounds={report.rounds ?? {}}/><Metrics stats={stats}/></>}
      {view === "markets" && <>
        <p className="text-sm text-slate-400">Principales · {stats.by_scope.primary.selections} selecciones · ROI {rate(stats.by_scope.primary.roi)}
          {" / "}Experimentales · {stats.by_scope.experimental.selections} selecciones · ROI {rate(stats.by_scope.experimental.roi)}</p>
        <MarketBreakdown stats={stats} names={Object.fromEntries(competitions.map(row => [row.code, row.name]))} search={search}/>
      </>}
      {view === "calibration" && report.selection_calibration && <Reliability calibration={report.selection_calibration} stats={stats}/>}
    </>}
  </div>;
}
