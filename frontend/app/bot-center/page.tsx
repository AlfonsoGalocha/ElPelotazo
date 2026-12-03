import Link from "next/link";
import {Activity, Bot as BotIcon, Gauge, GitBranch, ListChecks, ScrollText, Swords, Trophy, Wrench} from "lucide-react";
import {apiFetch} from "@/lib/api";
import Summary from "../../components/bot-center/Summary";
import ActiveBots from "../../components/bot-center/ActiveBots";
import Builder from "../../components/bot-center/Builder";
import History from "../../components/bot-center/History";
import Arena from "../../components/bot-center/Arena";
import SupervisorView from "../../components/bot-center/Supervisor";
import Elite from "../../components/bot-center/Elite";
import {
  PENDING_VIEWS, tabs, url, type ArenaPage, type Bot, type Catalog, type CatalogStatus, type DecisionPage,
  type SupervisorPage, type View,
} from "./dashboard";
import "../opportunity-performance/strategies/lab.css";
import "../capital-lab/capital.css";
import "./bot-center.css";

const icons: Record<View, typeof Gauge> = {
  summary: Gauge, bots: ListChecks, builder: Wrench, arena: Swords, supervisor: Activity, elite: Trophy,
  evolution: GitBranch, history: ScrollText,
};

const PENDING_COPY: Record<string, string> = {
  evolution: "El árbol genealógico de bots y las propuestas evolutivas llegan en la Fase 5 del Centro de Bots, "
    + "junto con el sistema de Campeón-Aspirante.",
};

type SearchParams = {
  tab?: string; history_page?: string; arena_page?: string; period?: string; strategy?: string; band?: string;
  capital_method?: string; market_scope?: string; sort_by?: string; order?: string; supervisor_page?: string;
  state?: string;
};

export default async function BotCenterPage({searchParams}: {searchParams: SearchParams}) {
  const view: View = Object.hasOwn(tabs, searchParams.tab ?? "") ? (searchParams.tab as View) : "summary";
  const historyPage = Number(searchParams.history_page ?? "1") || 1;
  const arenaFilters = {
    period: searchParams.period ?? "cumulative", strategy: searchParams.strategy, band: searchParams.band,
    capital_method: searchParams.capital_method, market_scope: searchParams.market_scope,
    sort_by: searchParams.sort_by ?? "net_profit_cents", order: searchParams.order ?? "desc",
  };
  const arenaPage = Number(searchParams.arena_page ?? "1") || 1;
  const arenaQuery = new URLSearchParams({
    page: String(arenaPage), page_size: "25",
    ...Object.fromEntries(Object.entries(arenaFilters).filter(([, v]) => v) as [string, string][]),
  });
  const supervisorFilters = {
    state: searchParams.state, strategy: searchParams.strategy, band: searchParams.band,
    capital_method: searchParams.capital_method,
  };
  const supervisorPage = Number(searchParams.supervisor_page ?? "1") || 1;
  const supervisorQuery = new URLSearchParams({
    page: String(supervisorPage), page_size: "25",
    ...Object.fromEntries(Object.entries(supervisorFilters).filter(([, v]) => v) as [string, string][]),
  });

  const [catalog, bots, historyData, arenaData, catalogStatus, supervisorData, eliteData] = await Promise.all([
    apiFetch<Catalog>("/bot-center/catalog").catch(() => null),
    apiFetch<Bot[]>("/bot-center/bots").catch(() => [] as Bot[]),
    view === "history" ? apiFetch<DecisionPage>(`/bot-center/decisions?page=${historyPage}&page_size=25`).catch(() => null) : null,
    view === "arena" ? apiFetch<ArenaPage>(`/bot-center/arena?${arenaQuery}`).catch(() => null) : null,
    apiFetch<CatalogStatus>("/bot-center/catalog/status").catch(() => null),
    view === "supervisor" ? apiFetch<SupervisorPage>(`/bot-center/supervisor?${supervisorQuery}`).catch(() => null) : null,
    apiFetch<SupervisorPage>(view === "elite" ? "/bot-center/elite?page_size=50" : "/bot-center/elite?page_size=1").catch(() => null),
  ]);

  return <div className="lab-shell">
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
    </section> : PENDING_VIEWS.includes(view) ? <section role="status" className="lab-panel p-4">
      <h2 className="text-base font-semibold">{tabs[view]}</h2>
      <p className="mt-1 text-sm text-slate-400">{PENDING_COPY[view]}</p>
    </section> : <>
      {view === "summary" && <Summary bots={bots} catalogStatus={catalogStatus} eliteTotal={eliteData?.total ?? null}/>}
      {view === "bots" && <ActiveBots bots={bots}/>}
      {view === "builder" && <Builder catalog={catalog} catalogStatus={catalogStatus}/>}
      {view === "arena" && <Arena page={arenaData} filters={arenaFilters} strategies={catalog.strategies}
        bands={catalog.bands} methods={catalog.capital_methods} scopes={catalog.market_scopes}/>}
      {view === "supervisor" && <SupervisorView page={supervisorData} filters={supervisorFilters}
        strategies={catalog.strategies} bands={catalog.bands} methods={catalog.capital_methods}/>}
      {view === "elite" && <Elite page={eliteData}/>}
      {view === "history" && (historyData ? <History page={historyData}/> :
        <section role="status" className="lab-panel p-4">No se pudo consultar el histórico.</section>)}
    </>}
  </div>;
}
