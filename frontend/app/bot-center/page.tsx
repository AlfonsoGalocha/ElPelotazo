import Link from "next/link";
import Research from "./Research";
import Winners from "./Winners";
import Coliseum from "./ResearchColiseum";
import {Activity, Bot as BotIcon, Gauge, GitBranch, ListChecks, ScrollText, Swords, Trophy, Wrench} from "lucide-react";
import {apiFetch} from "@/lib/api";
import Summary from "../../components/bot-center/Summary";
import ActiveBots from "../../components/bot-center/ActiveBots";
import Builder from "../../components/bot-center/Builder";
import History from "../../components/bot-center/History";
import Arena from "../../components/bot-center/Arena";
import SupervisorView from "../../components/bot-center/Supervisor";
import Elite from "../../components/bot-center/Elite";
import Evolution from "../../components/bot-center/Evolution";
import {CapitalFields, Filters, Pager, SelectField} from "../../components/bot-center/ListControls";
import Favorites from "../../components/bot-center/Favorites";
import {
  tabs, url, type ArenaPage, type Bot, type Catalog, type CatalogStatus, type ChampionRow, type DecisionPage,
  type EvolutionProposalRow, type SupervisorPage, type View, type BotTotals, type Paged, type Query,
  options, BAND_LABELS, MARKET_SCOPE_LABELS, STRATEGY_LABELS, STATUS_LABELS, SUPERVISOR_STATE_LABELS,
} from "./dashboard";
import "../opportunity-performance/strategies/lab.css";
import "../capital-lab/capital.css";
import "./bot-center.css";

const icons: Partial<Record<View, typeof Gauge>> = {
  summary: Gauge, bots: ListChecks, builder: Wrench, arena: Swords, supervisor: Activity, elite: Trophy,
  evolution: GitBranch, history: ScrollText,
};

const botSort = {id:"Identificador", name:"Nombre", capital:"Capital", profit:"Beneficio", status:"Estado"};
const evidenceSort = {recent:"Última evaluación", evidence:"Evidencia", name:"Nombre", sample:"Muestra"};
const orderLabels = {desc:"Descendente",asc:"Ascendente"};
const decisionSort = {kickoff:"Inicio", stake:"Importe", odds:"Cuota", profit:"Beneficio"};
function request(query:Query, keys:string[]) {
  return new URLSearchParams(Object.entries(query).filter(([k,v])=>v && keys.includes(k)) as [string,string][]);
}

type PageView = View | "winners";
const advancedViews: View[] = ["bots","builder","coliseum","history","elite","evolution","summary","research","validation","findings"];

function BotNavigation({view}:{view:PageView}) {
  const links = (items: View[]) => items.map(key => {
    const Icon = icons[key];
    return <Link key={key} href={url(key)} prefetch={false} aria-current={view===key?"page":undefined}>
      {Icon && <Icon size={16} aria-hidden/>}{tabs[key]}
    </Link>;
  });
  return <nav className="research-navigation" aria-label="Vistas del Centro de Bots">
    <div className="research-links">
      <Link href="/bot-center" aria-current={view==="winners" ? "page" : undefined}><Trophy size={16} aria-hidden/>Ganadores</Link>
      {links(["arena","supervisor"])}
      <Link href="/bot-center/senado" prefetch={false}>Senado</Link>
      {links(["conclusions"])}
    </div>
    <details open={view !== "winners" && advancedViews.includes(view)}><summary>Catálogo y herramientas avanzadas</summary>
      <div className="research-links">{links(advancedViews)}</div>
    </details>
  </nav>;
}

export default async function BotCenterPage({searchParams}: {searchParams: Query}) {
  const view: PageView = Object.hasOwn(tabs, searchParams.tab ?? "") ? (searchParams.tab as View) : "winners";
  if (view === "winners") return <div className="lab-shell bot-center">
    <header className="lab-hero"><p className="lab-breadcrumb">ElPelotazo · Centro de Bots</p>
      <h1 className="lab-heading"><span className="lab-flask" aria-hidden><Trophy/></span>Ganadores</h1>
    </header>
    <BotNavigation view={view}/>
    <Winners query={searchParams}/>
  </div>;
  if (["conclusions","research","validation","findings","coliseum"].includes(view)) {
    return <div className="lab-shell bot-center">
      <header className="lab-hero"><p className="lab-breadcrumb">ElPelotazo · Centro de Bots</p>
        <h1 className="lab-heading"><span className="lab-flask" aria-hidden><BotIcon/></span>{tabs[view]}</h1>
        <p className="text-sm text-slate-400">Investigación y seguimiento con capital virtual</p>
      </header>
      <BotNavigation view={view}/>
      {view==="coliseum" ? <Coliseum query={searchParams}/> :
        <Research view={view} section={searchParams.section} cursor={searchParams.research_page} family={searchParams.family} anchor={searchParams.anchor}/>}
    </div>;
  }
  const pageSize = [10,25,50,100].includes(Number(searchParams.page_size)) ? searchParams.page_size : "25";
  const query:Query = {...searchParams, tab:view, page:String(Math.max(1, Number.parseInt(searchParams.page ?? "1",10)||1)), page_size:pageSize};
  const pageKeys = ["page","page_size","q","order"];
  const botKeys = ["strategy","band","capital_family","capital_method","market_scope","status","ids","sort_by"];
  const isList = view==="bots" || view==="summary" || view==="builder";
  const botQuery = request(query,[...pageKeys,...botKeys]);
  if(view==="builder") botQuery.set("experimental_group","catalog");
  const historyQuery = request(query,[...pageKeys,"decision","result","market","bot_id","sort_by"]);
  const arenaQuery = request(query,[...pageKeys,...botKeys,"period"]);
  arenaQuery.set("status","active");
  const supervisorQuery = request(query,[...pageKeys,"strategy","band","capital_family","capital_method","state","sort_by"]);
  const evolutionQuery = request(query,[...pageKeys,"status"]);
  const championQuery = new URLSearchParams({
    page: searchParams.champion_page ?? "1", page_size: searchParams.champion_size ?? "25",
    q: searchParams.category ?? "", order: searchParams.category_order ?? "asc",
  });

  const [catalog, bots, historyData, arenaData, catalogStatus, supervisorData, eliteData, championsData, proposalsData, totals] =
    await Promise.all([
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
    <BotNavigation view={view}/>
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
