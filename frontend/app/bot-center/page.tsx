import Link from "next/link";
import {Activity, Bot as BotIcon, Calculator, Gauge, GitBranch, ListChecks, ScrollText, Swords, Trophy, Wrench} from "lucide-react";
import {apiFetch} from "@/lib/api";
import Summary from "../../components/bot-center/Summary";
import ActiveBots from "../../components/bot-center/ActiveBots";
import Builder from "../../components/bot-center/Builder";
import History from "../../components/bot-center/History";
import Arena from "../../components/bot-center/Arena";
import SupervisorView from "../../components/bot-center/Supervisor";
import Elite from "../../components/bot-center/Elite";
import Evolution from "../../components/bot-center/Evolution";
import CapitalMethods from "../../components/bot-center/CapitalMethods";
import {CapitalFields, Filters, Pager, SelectField} from "../../components/bot-center/ListControls";
import Favorites from "../../components/bot-center/Favorites";
import {
  tabs, url, type ArenaPage, type Bot, type Catalog, type CatalogStatus, type CapitalComparePayload,
  type CapitalEvaluationPage, type CapitalMethodGroup, type ChampionRow, type DecisionPage,
  type EvolutionProposalRow, type SupervisorPage, type View, type BotTotals, type Paged, type Query,
  options, BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, STRATEGY_LABELS, STATUS_LABELS, SUPERVISOR_STATE_LABELS,
} from "./dashboard";
import "../opportunity-performance/strategies/lab.css";
import "../capital-lab/capital.css";
import "./bot-center.css";

const icons: Record<View, typeof Gauge> = {
  summary: Gauge, bots: ListChecks, builder: Wrench, arena: Swords, supervisor: Activity, elite: Trophy,
  evolution: GitBranch, capital: Calculator, history: ScrollText,
};

const botSort = {id:"Identificador", name:"Nombre", capital:"Capital", profit:"Beneficio", status:"Estado"};
const evidenceSort = {recent:"Última evaluación", evidence:"Evidencia", name:"Nombre", sample:"Muestra"};
const orderLabels = {desc:"Descendente",asc:"Ascendente"};
const decisionSort = {kickoff:"Inicio", stake:"Importe", odds:"Cuota", profit:"Beneficio"};
function request(query:Query, keys:string[]) {
  return new URLSearchParams(Object.entries(query).filter(([k,v])=>v && keys.includes(k)) as [string,string][]);
}

export default async function BotCenterPage({searchParams}: {searchParams: Query}) {
  const view: View = Object.hasOwn(tabs, searchParams.tab ?? "") ? (searchParams.tab as View) : "summary";
  const pageSize = [10,25,50,100].includes(Number(searchParams.page_size)) ? searchParams.page_size : "25";
  const query:Query = {...searchParams, tab:view, page:String(Math.max(1, Number.parseInt(searchParams.page ?? "1",10)||1)), page_size:pageSize};
  const pageKeys = ["page","page_size","q","order"];
  const botKeys = ["strategy","band","capital_family","capital_method","market_scope","status","ids","sort_by"];
  const isList = view==="bots" || view==="summary" || view==="builder";
  const botQuery = request(query,[...pageKeys,...botKeys]);
  if(view==="builder") botQuery.set("experimental_group","catalog");
  const historyQuery = request(query,[...pageKeys,"decision","result","market","bot_id","sort_by"]);
  const arenaQuery = request(query,[...pageKeys,...botKeys,"period"]);
  const supervisorQuery = request(query,[...pageKeys,"strategy","band","capital_family","capital_method","state","sort_by"]);
  const evolutionQuery = request(query,[...pageKeys,"status"]);
  const championQuery = new URLSearchParams({
    page: searchParams.champion_page ?? "1", page_size: searchParams.champion_size ?? "25",
    q: searchParams.category ?? "", order: searchParams.category_order ?? "asc",
  });
  const capitalCategoriesQuery = request(query, ["strategy", "band", "capital_method"]);
  const insideCapitalGroup = view === "capital" && !!query.cm_category;
  // `exposure_tier` se omite del todo cuando no hay tramo (categoria "cai"/
  // "kelly", que no tienen tramo de exposicion) -- mandar "" obligaria al
  // backend a comparar contra el string vacio en vez de contra `None`.
  const capitalEvaluationQuery = request(
    {category: query.cm_category, capital_method: query.cm_method, exposure_tier: query.cm_tier},
    ["category", "capital_method", "exposure_tier"],
  );

  const [catalog, bots, historyData, arenaData, catalogStatus, supervisorData, eliteData, championsData, proposalsData, totals,
    capitalGroups, capitalEvaluation, capitalCompare] = await Promise.all([
      apiFetch<Catalog>("/bot-center/catalog").catch(() => null),
      isList ? apiFetch<Paged<Bot>>(`/bot-center/bots?${botQuery}`).catch(() => null) : null,
      view === "history" ? apiFetch<DecisionPage>(`/bot-center/decisions?${historyQuery}`).catch(() => null) : null,
      view === "arena" ? apiFetch<ArenaPage>(`/bot-center/arena?${arenaQuery}`).catch(() => null) : null,
      view === "builder" || view === "summary" ? apiFetch<CatalogStatus>("/bot-center/catalog/status").catch(() => null) : null,
      view === "supervisor" ? apiFetch<SupervisorPage>(`/bot-center/supervisor?${supervisorQuery}`).catch(() => null) : null,
      view === "elite" || view === "summary" ? apiFetch<SupervisorPage>(view === "elite" ? `/bot-center/elite?${supervisorQuery}` :
        "/bot-center/elite?page_size=1").catch(() => null) : null,
      view === "evolution" ? apiFetch<Paged<ChampionRow>>(`/bot-center/champions?${championQuery}`).catch(() => null) : null,
      view === "evolution" ? apiFetch<Paged<EvolutionProposalRow>>(`/bot-center/evolution/proposals?${evolutionQuery}`).catch(() => null) : null,
      view === "summary" ? apiFetch<BotTotals>("/bot-center/summary").catch(() => null) : null,
      view === "capital" && !insideCapitalGroup ?
        apiFetch<{rows: CapitalMethodGroup[]}>(`/bot-center/capital-methods/categories?${capitalCategoriesQuery}`).catch(() => null) : null,
      insideCapitalGroup ?
        apiFetch<CapitalEvaluationPage>(`/bot-center/capital-methods/evaluation?${capitalEvaluationQuery}`).catch(() => null) : null,
      insideCapitalGroup && query.cm_bot_a && query.cm_bot_b ?
        apiFetch<CapitalComparePayload>(`/bot-center/capital-methods/compare?bot_a=${query.cm_bot_a}&bot_b=${query.cm_bot_b}`)
          .catch(() => null) : null,
    ]);
  const strategyFields = catalog && <>
    <SelectField name="strategy" title="Estrategia" options={options(catalog.strategies,STRATEGY_LABELS)} value={query.strategy}/>
    <SelectField name="band" title="Rango" options={options(catalog.bands,BAND_LABELS)} value={query.band}/>
    <CapitalFields catalog={catalog} filters={query}/>
  </>;

  return <div className="lab-shell bot-center">
    <header className="lab-hero">
      <p className="lab-breadcrumb">ElPelotazo · Inteligencia artificial</p>
      <h1 className="lab-heading"><span className="lab-flask" aria-hidden><BotIcon/></span>Centro de Bots</h1>
      <p className="max-w-2xl text-sm text-slate-400">
        Experimentación virtual autónoma sobre el Laboratorio de Estrategias y el Laboratorio de Capital. Ninguna
        operación es real -- siempre simulación con banca virtual independiente por bot.
      </p>
    </header>
    <nav aria-label="Vistas del Centro de Bots" className="lab-secondary-nav">
      {(Object.entries(tabs) as [View, string][]).map(([key, title]) => {
        const Icon = icons[key];
        return <Link key={key} href={url(key)} prefetch={false} scroll={false} aria-current={view === key ? "page" : undefined}>
          <Icon aria-hidden/>{title}
        </Link>;
      })}
    </nav>
    {!catalog ? <section role="status" className="lab-panel p-4">
      No se pudo consultar el Centro de Bots. Revisa la conexión con el backend.
    </section> : <>
      <div className="space-y-3">
        {view==="summary" && <Summary totals={totals} catalogStatus={catalogStatus} eliteTotal={eliteData?.total ?? null}/>}
        {view==="builder" && <Builder catalog={catalog} catalogStatus={catalogStatus}/>}
        {isList && <>
          <Filters query={query} tab={view}>{strategyFields}
            <SelectField name="market_scope" title="Mercado" options={options(catalog.market_scopes,MARKET_SCOPE_LABELS)} value={query.market_scope}/>
            <SelectField name="status" title="Estado" options={{"":"Todos",...STATUS_LABELS}} value={query.status}/>
            <SelectField name="sort_by" title="Ordenar por" options={botSort} value={query.sort_by}/>
            <SelectField name="order" title="Orden" options={{asc:"Ascendente",desc:"Descendente"}} value={query.order}/>
          </Filters>
          {bots && <Favorites rows={bots.rows} query={query}>
            <ActiveBots bots={bots.rows} catalog={catalog}/>
            <Pager data={bots} query={query} label="bots"/>
          </Favorites>}
        </>}
        {view==="arena" && <Arena page={arenaData} query={query} catalog={catalog}/>}
        {(view==="supervisor" || view==="elite") && <>
          <Filters query={query} tab={view}>{strategyFields}
            {view==="supervisor" && <SelectField name="state" title="Estado" options={{"":"Todos",...SUPERVISOR_STATE_LABELS}} value={query.state}/>}
            <SelectField name="sort_by" title="Ordenar por" options={evidenceSort} value={query.sort_by ?? (view==="elite"?"evidence":"recent")}/>
            <SelectField name="order" title="Orden" options={orderLabels} value={query.order}/>
          </Filters>
          {view==="supervisor" ? <SupervisorView page={supervisorData}/> : <Elite page={eliteData}/>}
          {(view==="supervisor"? supervisorData : eliteData) && <Pager data={(view==="supervisor"?supervisorData:eliteData)!} query={query}/>}
        </>}
        {view==="evolution" && <>
          <Filters query={query} tab={view}>
            <SelectField name="status" title="Estado" options={{"":"Todas",proposed:"Propuestas",approved:"Aprobadas",rejected:"Rechazadas",superseded:"Sustituidas"}} value={query.status}/>
            <SelectField name="order" title="Orden" options={orderLabels} value={query.order}/>
          </Filters>
          <Evolution champions={championsData} proposals={proposalsData} query={query}/>
        </>}
        {view==="capital" && <>
          {!insideCapitalGroup && <Filters query={query} tab={view}>
            <SelectField name="strategy" title="Estrategia" options={options(catalog.strategies,STRATEGY_LABELS)} value={query.strategy}/>
            <SelectField name="band" title="Rango" options={options(catalog.bands,BAND_LABELS)} value={query.band}/>
            <SelectField name="capital_method" title="Método de capital" options={options(catalog.capital_methods,METHOD_LABELS)} value={query.capital_method}/>
          </Filters>}
          <CapitalMethods groups={capitalGroups?.rows ?? null} evaluation={capitalEvaluation} compare={capitalCompare} query={query}/>
        </>}
        {view==="history" && <>
          <Filters query={query} tab={view} placeholder="ID del partido o mercado">
            <SelectField name="decision" title="Decisión" options={{"":"Todas",selected:"Selección",abstained:"Abstención"}} value={query.decision}/>
            <SelectField name="result" title="Resultado" options={{"":"Todos",won:"Acierto",lost:"Fallo",void:"Anulada",pending:"Pendiente"}} value={query.result}/>
            <SelectField name="sort_by" title="Ordenar por" options={decisionSort} value={query.sort_by}/>
            <SelectField name="order" title="Orden" options={orderLabels} value={query.order}/>
          </Filters>
          {historyData && <><History page={historyData}/><Pager data={historyData} query={query} label="decisiones"/></>}
        </>}
      </div>
    </>}
  </div>;
}
