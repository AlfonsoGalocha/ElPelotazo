import {EarlyPayoutSummary} from "@/components/LabSettlement";
import Link from "next/link";
import {Suspense} from "react";
import {Activity, BarChart3, ChartNoAxesCombined, Gauge, Info, PiggyBank, Radio} from "lucide-react";
import {apiFetch, getCompetitions} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import Filters from "./Filters";
import History from "./History";
import Ranking from "./Ranking";
import AdaptiveCapital from "./AdaptiveCapital";
import CapitalCurve from "./CapitalCurve";
import CapitalWorkbench from "./CapitalWorkbench";
import OptimalCapitalization from "./OptimalCapitalization";
import FreezeButton from "./FreezeButton";
import {ComparisonTable, LiveTracking, RiskPanel} from "./Panels";
import {METHOD_LABELS, METHOD_FAMILY, OPTIMAL_RETROSPECTIVE_METHOD_NAME, STRATEGY_LABELS, STRATEGY_SHORT, money, rate,
  tone, panel, reportQuery, tabs, url, type CapitalReport, type CapitalSummary, type Search, type View} from "./dashboard";
import "../opportunity-performance/strategies/lab.css";
import "./capital.css";

const icons: Record<View, typeof Gauge> = {simulator:Gauge,comparison:BarChart3,evolution:ChartNoAxesCombined,risk:Activity,live:Radio};
const descriptions: Record<string,string> = {
  fixed:"Utiliza un importe fijo cuando la exposición y el capital disponible lo permiten.",
  percent:"Calcula el importe como porcentaje del capital disponible. El capital ya comprometido queda fuera de la base.",
  reinvestment:"Usa el importe base durante la fase inicial. Después reinvierte la fracción configurada del beneficio neto realizado positivo, hasta el importe base.",
  reserve:"Mantiene una reserva protegida separada del capital disponible.",
  cai:"Dimensiona conjuntamente las selecciones conocidas y ajusta la exposición según resultados liquidados, incertidumbre y drawdown. Usa banca acumulada.",
  kelly:"Aplica Kelly fraccionado sobre el patrimonio, con confianza estadística, ajuste por drawdown y mínimo configurado.",
  optimal_fraction:"Calcula matemáticamente qué porcentaje constante habría maximizado el crecimiento compuesto sobre los resultados ya conocidos. Óptimo retrospectivo dentro de muestra -- nunca una predicción.",
};

function CapitalSummaryCard({s}:{s:CapitalSummary}) {
  const parts=[["Disponible",s.available_cents,"bg-violet-400"],["Comprometido",s.committed_cents,"bg-amber-400"],
    ["Reserva protegida",s.protected_reserve_cents,"bg-sky-400"]] as const;
  const total=parts.reduce((sum,[,value])=>sum+value,0);
  return <section className="capital-summary" aria-label="Capital virtual">
    <dl>{([["Capital inicial",money(s.initial_capital_cents),""],["Capital actual",money(s.final_capital_cents),""],
      ["Beneficio neto",money(s.net_profit_cents),tone(s.net_profit_cents)],["Crecimiento",rate(s.growth_pct),tone(s.growth_pct)]]).map(([label,value,color])=>
      <div key={label}><dt>{label}</dt><dd className={color}>{value}</dd></div>)}</dl>
    <div className="capital-composition">
      <div className="flex h-1.5 overflow-hidden rounded-full bg-slate-800" aria-hidden="true">
        {parts.map(([label,value,color])=><i key={label} className={color} style={{width:total>0?`${value/total*100}%`:"0%"}}/>)}
      </div>
      <ul className="mt-2 flex flex-wrap gap-4 text-xs text-slate-300">{parts.filter(([label,value])=>value||label!=="Reserva protegida").map(([label,value,color])=>
        <li key={label}><i className={`mr-2 inline-block h-2 w-2 rounded-full ${color}`}/>{label} <strong>{money(value)}</strong></li>)}</ul>
      {total!==s.final_capital_cents && <p className="mt-1 text-xs text-amber-300">La composición registrada no coincide con el capital contable.</p>}
    </div>
  </section>;
}
function CompactStats({s}:{s:CapitalSummary}) {
  const sportsWins=s.sports_wins ?? s.wins;
  const n=sportsWins+(s.sports_losses ?? s.losses);
  return <section className="lab-panel capital-compact">
    <h2>Resultados de las operaciones</h2>
    <div className="p-3">
      {!!s.operations && <div className="flex h-1.5 overflow-hidden rounded-full bg-slate-600" aria-hidden="true">
        {[[s.wins,"bg-emerald-400"],[s.losses,"bg-red-400"],[s.pending,"bg-amber-400"]].map(([value,color],i)=>
          <i className={String(color)} key={i} style={{width:`${Number(value)/s.operations*100}%`}}/>)}</div>}
      <dl className="mt-2 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        {[["Acierto deportivo",rate(n?sportsWins/n:null)],["Ganadas / perdidas",`${s.wins} / ${s.losses}`],["Pendientes",s.pending],
          ["Operaciones",s.operations],["Abstenciones",s.abstained],["ROI sobre volumen",rate(s.roi)],
          ["Caída máxima",money(s.max_drawdown_cents)]].map(([label,value])=><div key={label}><dt className="text-slate-400">{label}</dt><dd className="mt-1 text-sm font-semibold">{value}</dd></div>)}
      </dl>
      <EarlyPayoutSummary stats={s.early_payout}/>
    </div>
  </section>;
}

async function DeferredRisk({query}: {query: string}) {
  const report = await apiFetch<CapitalReport>(`/capital-lab/report?${query}&compact=true`).catch(() => null);
  return report?.risk ? <RiskPanel risk={report.risk}/> : report?.needs_freeze ? null :
    <p role="status">No se pudo consultar la simulación de riesgo.</p>;
}

function LoadingPanel({label}: {label:string}) {
  return <section className={panel} role="status" aria-busy="true">
    <p>{label}</p>
    <div aria-hidden className="mt-3 h-3 w-2/3 rounded bg-slate-700 motion-safe:animate-pulse"/>
    <div aria-hidden className="mt-2 h-3 w-1/3 rounded bg-slate-700 motion-safe:animate-pulse"/>
  </section>;
}

async function DeferredReport({query, search, view}: {query:string; search:Search; view:View}) {
  const projection = view === "comparison" ? "&compact=true" : "";
  const report = await apiFetch<CapitalReport>(`/capital-lab/report?${query}${projection}`).catch(() => null);
  if (!report) return <p role="status" className={panel}>No se pudo consultar el análisis.</p>;
  const {method} = report;
  return <>
      {report.adaptive && <AdaptiveCapital data={report.adaptive}/>}
      {view==="simulator" && <div className="lab-panels">
        <div className="min-w-0 space-y-3">
          <CapitalCurve key={url(search)} report={report}/><CompactStats s={report.summary}/>
          {report.optimal_capitalization && <OptimalCapitalization data={report.optimal_capitalization}/>}
        </div>
        {report.history && <History page={report.history} search={search}/>}
      </div>}
      {view==="evolution" && <><CapitalCurve key={url(search)} report={report}/><CompactStats s={report.summary}/>
        {report.optimal_capitalization && <OptimalCapitalization data={report.optimal_capitalization}/>}</>}
      {view==="comparison" && report.comparison && <div className="space-y-3">
        <nav className="lab-secondary-nav" aria-label="Eje de comparación">
          {([["method","Por método"],["strategy","Por estrategia"]] as const).map(([key,label])=><Link key={key} href={url({...search,compare_by:key})}
            aria-current={(search.compare_by??"method")===key?"page":undefined}>{label}</Link>)}
        </nav>
        <ComparisonTable comparison={report.comparison} labelFor={row => report.comparison!.compare_by==="strategy" ?
          STRATEGY_LABELS[row.strategy]??row.strategy : METHOD_LABELS[row.method]??row.method}/>
      </div>}
      {view==="live" && <>
        {method===OPTIMAL_RETROSPECTIVE_METHOD_NAME ? <section className={panel}>
          <p className="mb-3 text-sm text-slate-300">
            Este es el cálculo retrospectivo que se recalcula cada vez -- nunca tiene su propio seguimiento en
            directo. Congela una configuración concreta para que empiece a seguir las próximas selecciones con su
            propio capital virtual, a partir de este momento.
          </p>
          <FreezeButton search={{...search, tab: "live", strategy:report.strategy, method}}/>
        </section> : <>
          <p className="text-sm text-slate-300">{report.live?.ledger_exists ?
            `Inicio ${formatMatchDateTime(report.live.created_at!)} · Última actualización ${formatMatchDateTime(report.live.updated_at!)} · Banda ${report.band} · ${report.summary.sample_size} liquidadas` :
            "Sin ledger acumulado para esta combinación. El seguimiento por jornada depende de la existencia del ledger de cada competición y jornada."}</p>
          <LiveTracking report={report}/>
        </>}
        {report.history && <History page={report.history} search={search}/>}
      </>}
  </>;
}

export default async function CapitalLabPage({searchParams}: {searchParams: Search}) {
  const legacyView = Object.hasOwn(tabs, searchParams.tab ?? "") ? searchParams.tab : undefined;
  const rankingOnly = (searchParams.tab as string | undefined) === "ranking";
  const overview = !searchParams.tab || rankingOnly;
  const view = legacyView ?? "simulator";
  const search: Search = {
    ...searchParams,
    scope: searchParams.scope ?? "all",
    market_scope: searchParams.market_scope ?? "no_corners",
    tab: view,
    mode: searchParams.mode ?? (view === "live" ? "prospective" : undefined),
  };
  const query = reportQuery(search, view).toString();
  const [report, competitions, customMethods] = await Promise.all([
    overview ? null : apiFetch<CapitalReport>(`/capital-lab/report?${query}&part=summary`).catch(() => null),
    getCompetitions().catch(() => []),
    overview ? apiFetch<string[]>("/capital-lab/methods").catch(() => []) : null,
  ]);
  const {history_search, history_status, history_sort, history_direction, history_page, history_size, tab, ...filters} = search;
  const strategy = report?.strategy ?? search.strategy ?? "original";
  const method = report?.method ?? search.method ?? "fijo_10";
  const prospective=report?.mode==="prospective";
  return <main className="lab-shell capital-shell">
    <header className="lab-hero"><Link href="/opportunity-performance/strategies" className="lab-breadcrumb">Laboratorio de estrategias ↗</Link>
      <div className="lab-heading"><span className="lab-flask"><PiggyBank aria-hidden/></span><div>
        <h1>Laboratorio de capital</h1><p>Simulación y evolución del capital virtual.</p></div></div></header>
    <nav className="capital-main-nav" aria-label="Vistas de Capital">
      <Link href={url({...search,tab:undefined})} prefetch={false} aria-current={overview && !rankingOnly ? "page" : undefined}><BarChart3 size={17} aria-hidden/> Comparativa</Link>
      <Link href={url({...search,tab:undefined})+"&tab=ranking"} prefetch={false} aria-current={rankingOnly ? "page" : undefined}>Clasificación</Link>
      <Link href={url({...search,tab:"simulator"})} prefetch={false} aria-current={!overview ? "page" : undefined}><Activity size={17} aria-hidden/> Análisis detallado</Link>
    </nav>
    {!overview && <nav aria-label="Estrategias de Capital" className="lab-strategy-selector">
      {Object.keys(STRATEGY_LABELS).map((key,i)=><Link key={key} href={url({...search,strategy:key,history_page:undefined})}
        aria-current={key===strategy?"page":undefined} prefetch={false} scroll={false}>{STRATEGY_SHORT[i]}</Link>)}
    </nav>}
    <Filters key={url(filters)} filters={filters} competitions={competitions} tab={rankingOnly ? "ranking" : overview ? "" : view} customMethods={customMethods ?? report?.custom_methods ?? []}/>
    {overview ? <><Ranking search={filters}/>
      {!rankingOnly && <CapitalWorkbench search={filters} customMethods={customMethods ?? []}/>}</> : <>
    <nav aria-label="Pestañas del Laboratorio de Capital" className="lab-secondary-nav">
      {(Object.entries(tabs) as [View,string][]).map(([key,title])=>{
        const Icon=icons[key];
        return <Link key={key} href={url({...search,tab:key,mode:key==="live"?"prospective":searchParams.mode})}
          aria-current={key===view?"page":undefined} prefetch={false} scroll={false}><Icon aria-hidden/>{title}</Link>;
      })}
    </nav>
    {!report ? <section role="status" className={panel}>No se pudo consultar el Laboratorio de Capital.</section> : <>
      <div className="capital-context">
        <strong>{STRATEGY_LABELS[strategy]??strategy}</strong><span>· {METHOD_LABELS[method]??method}</span>
        <span className={prospective?"capital-live":"capital-historical"}>{prospective?"Seguimiento prospectivo":"Simulación histórica"}</span>
        {report.is_stress_test && <span className="text-amber-300">Prueba de estrés</span>}
        <details><summary aria-label="Metodología del escenario" title="Metodología del escenario"><Info className="h-4 w-4" aria-hidden/></summary>
          <p>{descriptions[report.method_family]}</p><p>{prospective
            ? "Se muestran los importes persistidos del escenario. Los filtros históricos y el importe del simulador no rehacen sus decisiones."
            : "Reconstrucción virtual sobre selecciones prepartido archivadas. Crecimiento sobre capital inicial; ROI sobre importe liquidado."}</p></details>
      </div>
      {prospective && <p className="text-xs text-slate-400">Escenario persistido. Ámbito, competición, periodo y capital inicial del formulario corresponden a la simulación histórica.</p>}
      <CapitalSummaryCard s={report.summary}/>
      {view==="risk" ? <>
        <CompactStats s={report.summary}/>
        {report.method_family!=="cai" && (prospective || search.bankroll_mode==="per_round" || search.period==="round" || search.date_from || search.date_to) &&
          <p className="capital-note">El simulador de riesgo existente utiliza un replay histórico acumulado. Su cálculo no aplica las fechas personalizadas ni el número de jornada.</p>}
        <Suspense key={query} fallback={<LoadingPanel label="Calculando simulación de riesgo…"/>}>
          <DeferredRisk query={query}/>
        </Suspense>
      </> : <Suspense key={query} fallback={<LoadingPanel label="Cargando análisis…"/>}>
        <DeferredReport query={query} search={search} view={view}/>
      </Suspense>}
    </>}
    </>}
  </main>;
}
