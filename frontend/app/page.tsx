import {Suspense} from "react";
import Link from "next/link";
import {CalendarDays, ChevronDown} from "lucide-react";
import CompetitionBadge from "@/components/CompetitionBadge";
import PrematchRefresh from "@/components/PrematchRefresh";
import PrematchStatus from "@/components/PrematchStatus";
import TeamLogo from "@/components/TeamLogo";
import {apiFetch} from "@/lib/api";
import {formatMatchDateOnly, formatMatchTimeOnly} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES, type Match} from "@/types";
import {labels, money, number, rate} from "./opportunity-performance/strategies/dashboard";
import "./opportunity-performance/strategies/lab.css";
import "./home.css";

type Pick = {
  market: string; price: number; probability: number; strategy: string; band: string;
  history: {accuracy: number; settled: number; profit_cents: number} | null;
};
type HomeRow = {match: Match; pick: Pick | null; confirmed: boolean; window_opens: string;
  state: "closed" | "outside" | "waiting"};
const statuses: Record<string,string> = {
  scheduled:"Programado",live:"En directo",finished:"Finalizado",postponed:"Aplazado",cancelled:"Cancelado",
};
const kickoffTime = (iso: string) => formatMatchTimeOnly(iso,{hour:"2-digit",minute:"2-digit"});

function MatchCard({row}: {row:HomeRow}) {
  const {match, pick} = row;
  const status = match.status === "scheduled" && Date.parse(match.kickoff_utc) <= Date.now()
    ? "Inicio sin confirmar" : statuses[match.status] ?? match.status;
  return <article className="home-match">
    <div className="home-match-meta">
      <span>{match.competition.name}{match.round_name ? ` · ${match.round_name}` : match.matchday ? ` · J${match.matchday}` : ""}</span>
      <span>{kickoffTime(match.kickoff_utc)} · {status}</span>
    </div>
    <Link href={`/matches/${match.id}`} prefetch={false} className="home-teams">
      <div><TeamLogo name={match.home_team.canonical_name} logoUrl={match.home_team.logo_url}/><strong>{match.home_team.canonical_name}</strong></div>
      <span>{match.home_goals != null && match.away_goals != null ? `${match.home_goals} – ${match.away_goals}` : "VS"}</span>
      <div><TeamLogo name={match.away_team.canonical_name} logoUrl={match.away_team.logo_url}/><strong>{match.away_team.canonical_name}</strong></div>
    </Link>
    <div className="home-pick">
      {pick ? <>
        <strong className="flex items-center gap-1">{MARKET_DISPLAY_NAMES[pick.market] ?? pick.market} <PrematchStatus provisional={!row.confirmed}/></strong>
        <span>Prob. {rate(pick.probability)} · Cuota {number(pick.price,2)}</span>
        <small>{labels[pick.strategy]} · {pick.band === "principal" ? "Principal · 1,35–1,90" : pick.band.replaceAll(".",",").replace("-","–")}</small>
        <small>{pick.history ? `Histórico: ${rate(pick.history.accuracy)} de acierto en ${pick.history.settled} · ${money(pick.history.profit_cents)} virtuales` : "Sin historial liquidado para esta combinación"}</small>
      </> : <>
        <strong>Sin selección</strong>
        {row.state === "outside" && <span>Evaluación desde las {kickoffTime(row.window_opens)}</span>}
        {row.state === "waiting" && <span>En evaluación</span>}
      </>}
    </div>
    <div className="home-match-actions"><Link href={`/matches/${match.id}`} prefetch={false}>Ver análisis →</Link></div>
  </article>;
}

export default function TodayPage() {
  return <Suspense fallback={<p role="status" className="p-5 text-sm text-slate-400">Cargando la jornada…</p>}>
    <TodayContent/>
  </Suspense>;
}

async function TodayContent() {
  const report = await apiFetch<{day:string; rows:HomeRow[]}>("/publications/strategies/today").catch(() => null);
  const rows = report?.rows ?? [];
  const grouped = new Map<string,HomeRow[]>();
  for (const row of rows) {
    const key = row.match.competition.code;
    const group = grouped.get(key) ?? [];
    group.push(row);
    grouped.set(key,group);
  }
  return <div className="lab-shell home-v32">
    {rows.some(row => row.state !== "closed") && <PrematchRefresh/>}
    <header className="lab-hero">
      <div className="lab-heading"><span className="lab-flask"><CalendarDays aria-hidden/></span><div>
        <h1>Jornada de hoy</h1>
        {report && <time dateTime={report.day}>{formatMatchDateOnly(report.day+"T12:00:00Z",{weekday:"long",day:"numeric",month:"long"})}</time>}
      </div></div>
    </header>
    {!report ? <p role="status" className="lab-panel p-4">No se pudo consultar la jornada.</p> : <>
      {!rows.length && <p className="home-empty">No hay partidos programados para hoy.</p>}
      {[...grouped].map(([key,group]) => <details className="home-group" key={key} open>
        <summary><CompetitionBadge name={group[0].match.competition.name} country={group[0].match.competition.country}/><span>{group.length} partidos · {group.filter(row => row.pick).length} con selección</span><ChevronDown aria-hidden/></summary>
        <div className="home-match-grid">{group.map(row => <MatchCard key={row.match.id} row={row}/>)}</div>
      </details>)}
    </>}
  </div>;
}
