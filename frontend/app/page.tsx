import {states as temporalStates} from "./pre-match/states";
import MobileFilters from "@/components/MobileFilters";
import {ResponsiveTable} from "@/components/ResponsiveTable";
import {Suspense} from "react";
import Link from "next/link";
import {CalendarDays, ChevronDown, Filter, Layers3} from "lucide-react";
import CompetitionBadge from "@/components/CompetitionBadge";
import TeamLogo from "@/components/TeamLogo";
import {apiFetch, getCompetitions} from "@/lib/api";
import {formatMatchDateOnly, formatMatchTimeOnly, formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES, type Match} from "@/types";
import {labels, short, rate, number} from "./opportunity-performance/strategies/dashboard";
import "./opportunity-performance/strategies/lab.css";
import "./home.css";

type PickRow = {market: string; price: number; bookmaker: string; probability: number; ev?: number; outcome?: string;
  corrected_source?: string; model_version_id?: number; research_quality?: {data_quality?: number | null; quote_confirmation_age_minutes?:number|null}; reference?: {houses: number} | null};
type TemporalPick = {state:string; preferred:PickRow|null; best:PickRow|null; execution:PickRow|null; changes:number};
type Temporal = TemporalPick & {open:string; close:string; updated:string|null; has_history:boolean;
  strategies?:Record<string,TemporalPick>};
type HomeRow = {match: Match; capture: string | null; preview_at?: string | null; quality_gate_blocked?: string[] | null; window_opens: string; capture_state: string;
  decisions: Record<string, PickRow | null>; reasons: Record<string, string | null>;
  agreement: {market: string; strategies: string[]}[]};
const modes = {consensus: "Consenso", ...Object.fromEntries(Object.keys(labels).map((key,i) => [key,short[i]]))};
const reasons: Record<string,string> = {
  no_prediction: "Datos insuficientes en el corte", no_valid_quotes: "Cuotas no disponibles en el corte",
  no_independent_reference: "Sin referencia independiente de mercado", no_eligible_market: "Sin selección elegible",
  selected: "Selección excluida por el filtro de mercado",
};
const statuses: Record<string,string> = {scheduled:"Programado",live:"En directo",finished:"Finalizado",postponed:"Aplazado",cancelled:"Cancelado"};
const marketName = (market: string) => MARKET_DISPLAY_NAMES[market] ?? market;
const madridDay = (time: Date) => new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Madrid"}).format(time);
const bandFallback = ["principal","1.20-1.34","1.35-1.50","1.51-1.70","1.71-1.90","1.20-1.90"];

function why(row: HomeRow, strategy: string) {
  if (row.capture || row.preview_at) return reasons[row.reasons[strategy] ?? ""] ?? "Sin selección para esta estrategia";
  if (row.capture_state === "outside") return `La ventana abre a las ${formatMatchTimeOnly(row.window_opens,{hour:"2-digit",minute:"2-digit"})}`;
  if (row.capture_state === "waiting") return "Ventana abierta · esperando corte";
  return "Sin captura prepartido registrada";
}
function hasPick(row: HomeRow, mode: string) {
  return mode === "consensus" ? row.agreement.length > 0 : Boolean(row.decisions[mode]);
}

function MatchCard({row, mode, temporal, historyUrl, market}: {row:HomeRow;mode:string;temporal?:Temporal;historyUrl:string;market?:string}) {
  const match = row.match;
  const displayStatus = match.status === "scheduled" && Date.parse(match.kickoff_utc) <= Date.now()
    ? "Inicio sin confirmar" : statuses[match.status] ?? match.status;
  const pick = mode !== "consensus" ? row.decisions[mode] : null;
  const agreed = row.agreement[0];
  const tied = agreed && row.agreement.filter(item => item.strategies.length === agreed.strategies.length).length > 1;
  const unavailable = row.capture || row.preview_at ? Object.values(row.reasons).filter(reason =>
    reason === "no_prediction" || reason === "no_valid_quotes" || reason === "no_independent_reference").length : 0;
  const totalVotes = row.agreement.reduce((n, item) => n + item.strategies.length, 0);
  const showDynamic = temporal && (temporal.has_history || match.status === "scheduled" && Date.parse(match.kickoff_utc) > Date.now());
  const closeMinutes = temporal ? Math.max(0, Math.ceil((Date.parse(temporal.close)-Date.now())/60000)) : 0;
  const countdown = closeMinutes >= 60 ? `${Math.floor(closeMinutes/60)} h ${closeMinutes%60} min` : `${closeMinutes} min`;
  const control = <div className="home-pick">
      {pick ? <>
        <strong>{marketName(pick.market)}</strong><span>Prob. {rate(pick.probability)} · Cuota {number(pick.price,2)}</span>
        {mode === "corregida" && pick.corrected_source?.includes("fallback") && <small className="text-amber-300">Se usó la probabilidad original</small>}
      </> : mode === "consensus" && agreed ? <>
        <strong>{tied ? "Empate en coincidencias" : marketName(agreed.market)}</strong>
        <span>{tied ? "Consulta los mercados empatados" : `${agreed.strategies.length} coinciden · ${totalVotes-agreed.strategies.length} eligen otro mercado`}</span>
        <small>{8-totalVotes-unavailable} sin selección{unavailable ? ` · ${unavailable} sin datos suficientes` : ""}</small>
      </> : <><strong>{mode === "consensus" ? "Sin selecciones registradas" : "Sin selección para esta estrategia"}</strong>
        <span>{mode === "consensus" && (row.capture || row.preview_at) ? (() => {
          const explanations = [...new Set(Object.keys(labels).map(key => why(row,key)))];
          return explanations.length === 1 ? explanations[0] : "Consulta la abstención de cada estrategia";
        })() : why(row,mode)}</span></>}
      {row.capture && <small>Corte del Laboratorio · {formatMatchDateTime(row.capture)}</small>}
      {row.preview_at && <small className="text-amber-300">Vista provisional · {formatMatchDateTime(row.preview_at)} · Puede cambiar</small>}
    </div>;
  return <article className="home-match">
    <div className="home-match-meta">
      <span>{match.competition.name}{match.round_name ? ` · ${match.round_name}` : match.matchday ? ` · J${match.matchday}` : ""}</span>
      <span>{formatMatchTimeOnly(match.kickoff_utc,{hour:"2-digit",minute:"2-digit"})} · {displayStatus}</span>
    </div>
    <Link href={`/matches/${match.id}`} prefetch={false} className="home-teams">
      <div><TeamLogo name={match.home_team.canonical_name} logoUrl={match.home_team.logo_url}/><strong>{match.home_team.canonical_name}</strong></div>
      <span>{match.home_goals != null && match.away_goals != null ? `${match.home_goals} – ${match.away_goals}` : "VS"}</span>
      <div><TeamLogo name={match.away_team.canonical_name} logoUrl={match.away_team.logo_url}/><strong>{match.away_team.canonical_name}</strong></div>
    </Link>
    {showDynamic &&
      <div className="home-pick">
        <strong>{temporal.preferred && (!market || temporal.preferred.market === market) ? marketName(temporal.preferred.market) : "Selección dinámica"}</strong>
        <span>{temporal.preferred ? "Selección dinámica · " : ""}{temporalStates[temporal.state] ?? "Sin selección válida"}</span>
        {temporal.preferred && (!market || temporal.preferred.market === market) && <span>Prob. {rate(temporal.preferred.probability)} · {temporal.execution ? "Ejecutada" : "Actual"} {number(temporal.preferred.price,2)}
          {" · "}Mejor observada {number(temporal.best?.price,2)} · VE {rate(temporal.preferred.ev)}</span>}
        {!temporal.preferred && temporal.best && <span>Mejor cuota observada {number(temporal.best.price,2)}</span>}
        {temporal.state === "pending_open" && <small>Apertura {formatMatchDateTime(temporal.open)}</small>}
        <small>Cierre {formatMatchTimeOnly(temporal.close,{hour:"2-digit",minute:"2-digit"})}
          {closeMinutes > 0 ? ` · En ${countdown}` : ""}
          {" · "}Cambios {temporal.changes}{temporal.updated ? ` · Actualizada ${formatMatchTimeOnly(temporal.updated,{hour:"2-digit",minute:"2-digit"})}` : ""}</small>
        <Link href={historyUrl} prefetch={false}>Evolución prepartido ↗</Link>
      </div>}
    {!showDynamic && control}
    <div className="home-match-actions">
      {showDynamic && <details>
        <summary>Comparar estrategias · ventana de 12 h</summary>
        {temporal.strategies && <ResponsiveTable scrollLabel="Estrategias en la ventana de 12 horas">
          <thead><tr>{["Estrategia","Mercado / estado","Prob.","Cuota vigente","Mejor observada","VE"].map(name => <th key={name}>{name}</th>)}</tr></thead>
          <tbody>{Object.entries(labels).map(([key,name]) => {
            const item = temporal.strategies?.[key];
            const ticket = item?.preferred;
            const filtered = market && ticket && ticket.market !== market;
            const visible = filtered ? null : ticket;
            return <tr key={key}><th scope="row">{name}</th><td>{visible && <>{marketName(visible.market)}<small>{visible.bookmaker}</small></>}
              {filtered ? "Fuera del filtro de mercado" : temporalStates[item?.state ?? ""] ?? "En evaluación"}</td>
              <td>{rate(visible?.probability)}</td><td>{number(visible?.price,2)}</td><td>{number(filtered ? null : item?.best?.price,2)}</td>
              <td>{rate(visible?.ev)}</td></tr>;
          })}</tbody>
        </ResponsiveTable>}
      </details>}
      <details>
        <summary>Comparar corte de control · 5 h</summary>
        {showDynamic && control}
        {!!row.quality_gate_blocked?.length && <p className="mt-2 text-amber-300">Excluidos por el control de calidad del corte: {row.quality_gate_blocked.map(marketName).join(", ")}.</p>}
        {row.agreement.length > 0 && <ul className="home-votes">{row.agreement.map((item,i) => <li key={i}>
          <div className="flex justify-between gap-2"><span>{marketName(item.market)}</span><strong>{item.strategies.length}/8</strong></div>
          <div className="home-vote-track"><span style={{width:`${item.strategies.length/8*100}%`}}/></div>
        </li>)}</ul>}
        <div className="overflow-auto">
          <ResponsiveTable><thead><tr>{["Estrategia","Mercado / estado","Prob.","Cuota","EV"].map(name => <th key={name}>{name}</th>)}</tr></thead>
          <tbody>{Object.entries(labels).map(([key,name]) => {
            const ticket = row.decisions[key];
            return <tr key={key}><th scope="row">{name}</th><td>{ticket ? <>{marketName(ticket.market)}<small>{ticket.bookmaker} · {row.capture ? "Capturada" : "Provisional"}
              {ticket.reference ? ` · Ref. ${ticket.reference.houses} casas` : ""}
              {ticket.model_version_id ? ` · Modelo #${ticket.model_version_id}` : ""}
              {ticket.research_quality?.data_quality != null ? ` · Cobertura ${rate(ticket.research_quality.data_quality)}` : ""}
              {ticket.research_quality?.quote_confirmation_age_minutes != null ? ` · Cuota confirmada hace ${number(ticket.research_quality.quote_confirmation_age_minutes,0)} min al corte` : ""}
              {key === "corregida" && ticket.corrected_source?.includes("fallback") ? " · Prob. original" : ""}</small></> : why(row,key)}</td>
              <td>{rate(ticket?.probability)}</td><td>{number(ticket?.price,2)}</td><td>{rate(ticket?.ev)}</td></tr>;
          })}</tbody></ResponsiveTable>
        </div>
      </details>
      <Link href={`/matches/${match.id}`} prefetch={false}>Ver análisis →</Link>
    </div>
  </article>;
}

type TodaySearch = Record<string,string | undefined>;

export default function TodayPage({searchParams}: {searchParams: TodaySearch}) {
  return <Suspense fallback={<p role="status" className="p-5 text-sm text-slate-400">Cargando la jornada…</p>}>
    <TodayContent searchParams={searchParams}/>
  </Suspense>;
}

async function TodayContent({searchParams}: {searchParams: TodaySearch}) {
  const now = new Date();
  const day = searchParams.when === "tomorrow" ? madridDay(new Date(now.getTime()+86400000)) :
    searchParams.when === "custom" && /^\d{4}-\d{2}-\d{2}$/.test(searchParams.day ?? "") &&
    Number.isFinite(Date.parse(searchParams.day!)) ? searchParams.day! : madridDay(now);
  const scope = ["primary","experimental","all"].includes(searchParams.scope ?? "") ? searchParams.scope! : "primary";
  const mode = Object.hasOwn(modes, searchParams.mode ?? "") ? searchParams.mode! : "consensus";
  const band = bandFallback.includes(searchParams.band ?? "") ? searchParams.band! : "principal";
  const filters: Record<string,string | undefined> = {...searchParams, scope, band, mode};
  const query = new URLSearchParams({day,scope,band});
  if (filters.competition) query.set("competition",filters.competition);
  if (filters.market) query.set("market",filters.market);
  if (filters.preview === "1") query.set("preview","true");
  const [report, competitions] = await Promise.all([
    apiFetch<{rows:HomeRow[];bands:Record<string,[number,number]>}>(`/publications/strategies/home?${query}`).catch(() => null),
    getCompetitions().catch(() => []),
  ]);
  const fixtures = (report?.rows ?? []).filter(row => !filters.state || row.match.status === filters.state);
  const strategy = mode === "consensus" ? "mixta_80_20" : mode;
  const cohort = ["no_corners","only_corners"].includes(filters.market ?? "") ? filters.market! : "all";
  const temporalQuery = new URLSearchParams({strategy,band,cohort});
  const batches = Array.from({length:Math.ceil(fixtures.length/160)},(_,i) => fixtures.slice(i*160,(i+1)*160));
  const results = await Promise.all(batches.map(batch => apiFetch<Record<string,Temporal>>(
    `/prematch/summary?${temporalQuery}&compare=true&match_ids=${batch.map(row => row.match.id).join(",")}`).catch(() => ({}))));
  const temporalById = Object.assign({},...results) as Record<string,Temporal>;
  const exactMarket = filters.market && filters.market !== cohort ? filters.market : undefined;
  const visiblePick = (row:HomeRow) => {
    const temporal = temporalById[row.match.id];
    if (!temporal?.has_history && row.match.status !== "scheduled") return hasPick(row,mode);
    if (!temporal) return hasPick(row,mode);
    const picks = mode === "consensus" ? Object.values(temporal.strategies ?? {}) : [temporal];
    return picks.some(item => item.preferred && (!exactMarket || item.preferred.market === exactMarket));
  };
  const rows = fixtures.filter(row => !filters.picks || visiblePick(row) === (filters.picks === "yes"));
  const grouped = new Map<string,HomeRow[]>();
  for (const row of rows) {
    const key=row.match.competition.code;
    const group=grouped.get(key) ?? [];
    group.push(row);
    grouped.set(key,group);
  }
  const selected = rows.filter(visiblePick).length;
  return <div className="lab-shell home-v32">
    <header className="lab-hero">
      <Link className="lab-breadcrumb" href="/opportunity-performance/strategies">Laboratorio de estrategias ↗</Link>
      <div className="lab-heading"><span className="lab-flask"><CalendarDays aria-hidden/></span><div>
        <h1>Jornada de hoy</h1><p>Inteligencia futbolística y análisis de estrategias.</p>
        <time dateTime={day}>{formatMatchDateOnly(day+"T12:00:00Z",{weekday:"long",day:"numeric",month:"long"})}</time>
      </div></div>
    </header>
    <MobileFilters><form className="lab-filters home-filters" action="/" aria-label="Filtros de Hoy">
      <input type="hidden" name="mode" value={mode}/>
      <div className="lab-filter-grid">
        <label className="lab-field"><span className="sr-only">Ámbito</span><select name="scope" defaultValue={scope}><option value="primary">Principales</option><option value="experimental">Experimentales</option><option value="all">Todas las ligas</option></select></label>
        <label className="lab-field"><span className="sr-only">Competición</span><select name="competition" defaultValue={filters.competition ?? ""}><option value="">Todas las competiciones</option>
          {competitions.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
        <label className="lab-field"><span className="sr-only">Fecha</span><select name="when" defaultValue={filters.when ?? "today"}><option value="today">Hoy</option><option value="tomorrow">Mañana</option><option value="custom">Fecha personalizada</option></select></label>
        <label className="lab-field home-custom-date"><span className="sr-only">Fecha personalizada</span><input type="date" name="day" defaultValue={filters.day ?? day}/></label>
        <label className="lab-field"><span className="sr-only">Mercado</span><select name="market" defaultValue={filters.market ?? ""}><option value="">Todos los mercados</option><option value="no_corners">Sin córners</option><option value="only_corners">Solo córners</option>
          {Object.entries(MARKET_DISPLAY_NAMES).filter(([key]) => !key.startsWith("cards_")).map(([key,name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label className="lab-field"><span className="sr-only">Rango de cuota</span><select name="band" defaultValue={band}>
          {(report ? Object.keys(report.bands) : bandFallback).map(value => <option key={value} value={value}>{value === "principal" ? "Principal · 1,35–1,90" : value.replaceAll(".",",").replace("-","–")}</option>)}</select></label>
        <label className="lab-field"><span className="sr-only">Selecciones</span><select name="picks" defaultValue={filters.picks ?? ""}><option value="">Todos los partidos</option><option value="yes">Con selección</option><option value="no">Sin selección</option></select></label>
        <label className="lab-field"><span className="sr-only">Estado</span><select name="state" defaultValue={filters.state ?? ""}><option value="">Todos los estados</option>
          {Object.entries(statuses).map(([key,value]) => <option key={key} value={key}>{value}</option>)}</select></label>
        <button className="lab-apply"><Filter aria-hidden/>Aplicar filtros</button>
      </div>
      <label className="home-preview"><input type="checkbox" name="preview" value="1" defaultChecked={filters.preview === "1"}/> Consultar datos provisionales en ventana abierta</label>
    </form></MobileFilters>
    <nav className="lab-strategy-selector home-modes" aria-label="Estrategia en Hoy">{Object.entries(modes).map(([key,label]) =>
      <Link key={key} href={`/?${new URLSearchParams(Object.entries({...filters,mode:key}).filter((pair):pair is [string,string] => typeof pair[1]==="string"))}`}
        scroll={false} prefetch={false} aria-current={key===mode ? "page" : undefined}>{label}</Link>)}</nav>
    {!report ? <p role="status" className="lab-panel p-4">No se pudo consultar el calendario del Laboratorio.</p> : <>
      <section className="home-summary" aria-label="Resumen de la jornada">
        {[["Partidos",rows.length],["Con selección",selected],["Sin selección",rows.length-selected],
          ["Pendientes de apertura (12 h)",rows.filter(row => temporalById[row.match.id]?.state === "pending_open").length]].map(([name,value]) =>
          <div key={name}><span>{name}</span><strong>{value}</strong></div>)}
      </section>
      {mode === "consensus" && <p className="home-consensus-note"><Layers3 aria-hidden/>«Con selección» cuenta los partidos con al menos una estrategia elegible. La tarjeta de Consenso muestra Mixta 80/20 y la comparativa reúne las ocho estrategias.</p>}
      {!rows.length && <p className="home-empty">No hay partidos para esta fecha y filtros.</p>}
      {[...grouped].map(([key,group]) => <details className="home-group" key={key} open>
        <summary><CompetitionBadge name={group[0].match.competition.name} country={group[0].match.competition.country}/><span>{group.length} partidos · {group.filter(visiblePick).length} con selección</span><ChevronDown aria-hidden/></summary>
        <div className="home-match-grid">{group.map(row => <MatchCard key={row.match.id} row={row} mode={mode} temporal={temporalById[row.match.id]} market={exactMarket} historyUrl={`/pre-match?match=${row.match.id}&${temporalQuery}`}/>)}</div>
      </details>)}
    </>}
    <Link className="lab-breadcrumb" href="/hoy-anterior">Consultar selector anterior</Link>
  </div>;
}
