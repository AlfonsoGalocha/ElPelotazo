import {SettlementDetailsText} from "@/components/LabSettlement";
import PrematchStatus from "@/components/PrematchStatus";
import PrematchRefresh from "@/components/PrematchRefresh";
import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {ArrowRight, CalendarDays, ChevronLeft, ChevronRight, Coins, Flag, Flame, FlaskConical, Layers3, Target, TrendingUp} from "lucide-react";
import CompetitionBadge from "@/components/CompetitionBadge";
import TeamLogo from "@/components/TeamLogo";
import {getMatch, type ShadowEconomics} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES, type Competition, type Match} from "@/types";
import {labels, money, number, outcomes, rate, tone, url, type Dashboard, type Search} from "./dashboard";

const shortDate = (time: string) => formatMatchDateTime(time, {day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"});
const market = (code: string) => MARKET_DISPLAY_NAMES[code] ?? code;
const descriptions: Record<string, string> = {
  original: "Probabilidad original del modelo",
  corregida: "Probabilidad ajustada con la calibración disponible",
  mercado: "Referencia independiente de mercado sin margen",
};

export function FootballHeader() {
  return <header className="lab-hero">
    <Link href="/technical?tab=research" className="lab-breadcrumb">‹ Inteligencia Artificial <span>›</span> Laboratorio de estrategias</Link>
    <div className="lab-heading">
      <span className="lab-flask"><FlaskConical aria-hidden/></span>
      <div><h1>Laboratorio de estrategias</h1><p>Resultados y selecciones de cada estrategia</p></div>
    </div>
  </header>;
}

function Summary({stats, focus}: {stats: ShadowEconomics; focus: string}) {
  const pending = stats.selections - stats.settled - stats.void;
  const [, model, reference] = focus.split("_");
  return <section className="lab-summary" aria-label="Indicadores de la estrategia">
    <div className="lab-identity"><span className="lab-strategy-icon"><Layers3 aria-hidden/></span>
      <div><h2>{labels[focus]}</h2><p>{descriptions[focus] ?? `${model} % modelo original · ${reference} % mercado`}</p></div>
    </div>
    <dl><Target aria-hidden/><div><dt>Acierto</dt><dd className={stats.settled ? "lab-positive" : ""}>{rate(stats.accuracy)}</dd>
      <span>{stats.wins} aciertos · {stats.losses} fallos</span></div></dl>
    <dl><Coins aria-hidden/><div><dt>Beneficio virtual</dt><dd className={tone(stats.settled ? stats.profit_cents : null)}>{money(stats.settled ? stats.profit_cents : null)}</dd></div></dl>
    <dl><TrendingUp aria-hidden/><div><dt>ROI</dt><dd className={tone(stats.roi)}>{rate(stats.roi)}</dd></div></dl>
    <dl><Layers3 aria-hidden/><div><dt>Selecciones</dt><dd>{stats.selections}</dd><span>{stats.settled} liquidadas{pending ? ` · ${pending} pendientes` : ""}{stats.void ? ` · ${stats.void} anuladas` : ""}</span></div></dl>
  </section>;
}

function Crests({teams}: {teams: {name: string; logo_url: string | null}[]}) {
  return <span className="lab-crests">{teams.map((team, index) => team.logo_url &&
    <TeamLogo size="sm" key={index} name={team.name} logoUrl={team.logo_url}/>)}</span>;
}
const teamsFor = (match?: Match) => match ? [match.home_team, match.away_team].map(team => ({name: team.canonical_name, logo_url: team.logo_url})) : [];

function PanelPages({page, size, total, search, parameter}: {
  page: number; size: number; total: number; search: Search; parameter: "upcoming_page" | "history_page";
}) {
  if (!total) return null;
  const name = parameter === "upcoming_page" ? "próximas selecciones" : "historial de selecciones";
  const pageUrl = (target: number) => url({...search, tab: "results", [parameter]: String(target)});
  return <nav className="lab-panel-pages" aria-label={`Paginación de ${name}`}>
    {page > 1 && <Link href={pageUrl(page - 1)} scroll={false} prefetch={false} aria-label={`Página anterior de ${name}`}><ChevronLeft aria-hidden/></Link>}
    <span>{(page - 1) * size + 1}–{Math.min(page * size, total)} de {total}</span>
    {page * size < total && <Link href={pageUrl(page + 1)} scroll={false} prefetch={false} aria-label={`Página siguiente de ${name}`}><ChevronRight aria-hidden/></Link>}
  </nav>;
}

export default async function ResultsOverview({report, stats, focus, search, competitions}: {
  report: Dashboard; stats: ShadowEconomics; focus: string; search: Search; competitions: Competition[];
}) {
  const upcoming = (report.upcoming ?? []).filter(row => row.kickoff && Date.parse(row.kickoff) > Date.now() && row.decisions[focus])
    .sort((a, b) => Date.parse(a.kickoff!) - Date.parse(b.kickoff!));
  const upcomingSize = 5;
  const requestedPage = Number.parseInt(search.upcoming_page ?? "", 10) || 1;
  const upcomingPage = Math.max(1, Math.min(requestedPage, Math.ceil(upcoming.length / upcomingSize)));
  const picks = upcoming.slice((upcomingPage - 1) * upcomingSize, upcomingPage * upcomingSize);
  const historyPage = report.selection_history;
  const history = historyPage?.rows ?? [];
  const matches = new Map(await Promise.all([...new Set([...picks, ...history].map(row => row.match_id))].map(async id =>
    [id, await getMatch(id).catch(() => undefined)] as const)));
  const historyUrl = url({...search, tab: "history", history_page: undefined});
  // Boton del box de esta estrategia: pide real del usuario que lleve SOLO
  // a los proximos partidos de esta estrategia, nunca a la tabla general
  // comparativa de las 8 (esa sigue accesible sin filtrar desde la
  // pestaña superior "Proximos partidos" y los accesos rapidos de abajo).
  const upcomingUrl = url({...search, tab: "upcoming", upcoming_page: undefined, strategy_only: "1"});
  const historyTotal = report.selection_history?.total ?? stats.selections;
  const winStreak = report.selection_history?.win_streak ?? 0;
  const streakLabel = `${winStreak} aciertos seguidos por fecha de partido`;
  return <div className="lab-overview">
    <Summary stats={stats} focus={focus}/>
    <div className="lab-panels">
      <section className="lab-panel">
        <PrematchRefresh/>
        <h2><CalendarDays aria-hidden/>Próximas selecciones ({upcoming.length})</h2>
        {picks.length ? <ul className="lab-picks">{picks.map(row => {
          const pick = row.decisions[focus]!;
          const match = matches.get(row.match_id);
          const competition = competitions.find(item => item.code === row.league);
          return <li key={row.match_id}><Link href={`/matches/${row.match_id}`} prefetch={false} className="lab-pick">
            <div className="lab-league"><CompetitionBadge name={competition?.name ?? row.league ?? ""} country={competition?.country}/>
              <time dateTime={row.kickoff}>{shortDate(row.kickoff!)}</time></div>
            <div className="lab-match"><Crests teams={teamsFor(match)}/><div><strong>{row.match}</strong>
              <span>{market(pick.market)} <PrematchStatus provisional={!!row.provisional}/></span></div></div>
            <dl className="lab-pick-prices"><div><dt>Prob.</dt><dd>{rate(pick.probability)}</dd></div><div><dt>Cuota</dt><dd>{number(pick.price, 2)}</dd></div>
              {pick.capital_stake_cents != null && <div><dt>Importe</dt><dd>{money(pick.capital_stake_cents)} {(pick.capital_stake_estimated ?? row.provisional) && <small>(estimación)</small>}</dd></div>}
            </dl>
          </Link></li>;
        })}</ul> : <div className="lab-empty"><CalendarDays aria-hidden/><p>Sin próximas selecciones</p>
          <span>Por ahora, esta estrategia no tiene selecciones capturadas para los filtros activos.</span></div>}
        <footer>{!upcoming.length && <span>Pendiente de evaluación prepartido</span>}
          <PanelPages page={upcomingPage} size={upcomingSize} total={upcoming.length} search={search} parameter="upcoming_page"/>
          <Link href={upcomingUrl} prefetch={false}>Ver próximos partidos de esta estrategia <ArrowRight aria-hidden/></Link></footer>
      </section>
      <section className="lab-panel">
        <h2><Flag aria-hidden/>Historial de selecciones ({historyTotal})
          {winStreak >= 2 && <span className="lab-win-streak" title={streakLabel}>
            <Flame aria-hidden/><span aria-hidden>{winStreak}</span><span className="sr-only">{streakLabel}</span>
          </span>}
        </h2>
        {history.length ? <div className="lab-history-preview lab-history-scroll" tabIndex={0} role="region" aria-label="Desplazar historial de selecciones">
          <ResponsiveTable mode="matrix"><thead><tr>{["Fecha", "Partido", "Mercado", "Prob.", "Cuota", "Importe", "Neto"].map(item => <th scope="col" key={item}>{item}</th>)}</tr></thead>
          <tbody>{history.map(row => {
            const status = row.economic_outcome ?? row.outcome;
            const result = outcomes[status] ?? [status, "text-slate-400"];
            const match = matches.get(row.match_id);
            const score = match?.status === "finished" && match.home_goals != null && match.away_goals != null ? ` · ${match.home_goals}–${match.away_goals}` : "";
            const corners = row.market.startsWith("corners_") && row.observed_corners != null
              ? ` · ${row.observed_corners} córners` : "";
            return <tr key={row.match_id}>
              <td><time dateTime={row.kickoff}>{shortDate(row.kickoff)}</time></td>
              <td><Link href={`/matches/${row.match_id}`} prefetch={false} className="lab-match"><Crests teams={row.teams}/><div><strong>{row.match}</strong>
                <small className={result[1]}>{result[0]}{score}{corners}</small></div></Link></td>
              <td>{row.early_payout_evidence ? <details><summary className="cursor-pointer">{market(row.market)}</summary>
                <SettlementDetailsText ticket={row}/></details> : market(row.market)}</td><td>{rate(row.probability)}</td><td>{number(row.price, 2)}</td>
              <td>{money(row.stake_cents)}</td>
              <td className={tone(row.profit_cents)}>{money(row.profit_cents)}</td>
            </tr>;
          })}</tbody></ResponsiveTable>
        </div> : <div className="lab-empty"><Flag aria-hidden/><p>Sin selecciones en este periodo</p><span>Prueba otro periodo, mercado o rango de cuota.</span></div>}
        <footer>{historyPage && <PanelPages page={historyPage.page} size={historyPage.page_size} total={historyTotal} search={search} parameter="history_page"/>}
          <Link href={historyUrl} prefetch={false}>Ver historial completo <ArrowRight aria-hidden/></Link></footer>
      </section>
    </div>
  </div>;
}
