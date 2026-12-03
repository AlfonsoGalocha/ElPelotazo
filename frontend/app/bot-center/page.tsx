import Link from "next/link";
import {Activity, Bot as BotIcon, Gauge, GitBranch, ListChecks, ScrollText, Swords, Wrench} from "lucide-react";
import {apiFetch} from "@/lib/api";
import Summary from "../../components/bot-center/Summary";
import ActiveBots from "../../components/bot-center/ActiveBots";
import Builder from "../../components/bot-center/Builder";
import History from "../../components/bot-center/History";
import {PENDING_VIEWS, tabs, url, type Bot, type Catalog, type DecisionPage, type View} from "./dashboard";
import "../opportunity-performance/strategies/lab.css";
import "../capital-lab/capital.css";
import "./bot-center.css";

const icons: Record<View, typeof Gauge> = {
  summary: Gauge, bots: ListChecks, builder: Wrench, arena: Swords, supervisor: Activity,
  evolution: GitBranch, history: ScrollText,
};

const PENDING_COPY: Record<string, string> = {
  arena: "La Arena competitiva (ranking multidimensional, comparaciones por oportunidad común, frontera de "
    + "rendimiento-riesgo) llega en la Fase 3 del Centro de Bots.",
  supervisor: "El supervisor estadístico (deterioro, calibración, propuestas de evolución, hitos) llega en la "
    + "Fase 4 del Centro de Bots.",
  evolution: "El árbol genealógico de bots y las propuestas evolutivas llegan en la Fase 5 del Centro de Bots, "
    + "junto con los bots adaptativos.",
};

export default async function BotCenterPage({searchParams}: {searchParams: {tab?: string; history_page?: string}}) {
  const view: View = Object.hasOwn(tabs, searchParams.tab ?? "") ? (searchParams.tab as View) : "summary";
  const historyPage = Number(searchParams.history_page ?? "1") || 1;

  const [catalog, bots, historyData] = await Promise.all([
    apiFetch<Catalog>("/bot-center/catalog").catch(() => null),
    apiFetch<Bot[]>("/bot-center/bots").catch(() => [] as Bot[]),
    view === "history" ? apiFetch<DecisionPage>(`/bot-center/decisions?page=${historyPage}&page_size=25`).catch(() => null) : null,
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
      {view === "summary" && <Summary bots={bots}/>}
      {view === "bots" && <ActiveBots bots={bots}/>}
      {view === "builder" && <Builder catalog={catalog}/>}
      {view === "history" && (historyData ? <History page={historyData}/> :
        <section role="status" className="lab-panel p-4">No se pudo consultar el histórico.</section>)}
    </>}
  </div>;
}
