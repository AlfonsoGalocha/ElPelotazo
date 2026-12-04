import {states, protocols} from "./states";
import Link from "next/link";
import {apiFetch, getCompetitions} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {ResponsiveTable} from "@/components/ResponsiveTable";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {labels, number, rate} from "../opportunity-performance/strategies/dashboard";
import "../opportunity-performance/strategies/lab.css";
import "./pre-match.css";

const ranges = ["principal","1.20-1.34","1.35-1.50","1.51-1.70","1.71-1.90","1.20-1.90"];
const reasons: Record<string,string> = {
  first_valid:"Primera oportunidad válida", validity_restored:"Recuperó elegibilidad",
  incumbent_invalid_replaced:"La anterior dejó de ser válida", market_missing_or_stale:"Mercado ausente o cuota desactualizada",
  price_probability_or_ev_invalid:"Fuera del rango o por debajo de los requisitos de probabilidad o valor",
  incumbent_retained:"Se mantiene la selección", score_improvement:"La alternativa supera el margen de mejora",
  hysteresis:"Diferencia insuficiente para sustituir", closed:"Cierre verificado",
  no_verifiable_quote_at_close:"Sin cuota verificable para ejecutar al cierre", no_eligible_market:"Sin candidatos elegibles",
};

type Pick = {market:string; price:number; probability:number; bookmaker:string; ev:number; kickoff?:string; match?:string;
  match_id?:number; outcome?:string; best_price?:number; execution_price?:number; line?:number; selection?:string; score?:number};
type Metric = {roi?:number; settled?:number};
type Report = {total:number; fixtures:number; wins:number; losses:number; price:number; ev:number; best_price:number;
  initial_price:number; execution_price:number; changes:number; probability:{brier:number;log_loss:number};
  calibration:{ece:number}; clv_n:number; methods:string[]; rows:Pick[]; economics:Metric; stable:Metric; replaced:Metric; clv?:number;
  simulation?:{final_capital_cents:number;net_profit_cents:number;roi:number;max_drawdown_pct:number}};
type Ranking = {top:{id:string;strategy:string;band:string;method:string;grade:{lower:number;upper:number;coverage:number}|null;
  metrics:{net_profit_cents:number};confidence:{sample:number};reasons:string[]}[]};
type History = {match:string;more:boolean;rows:{at:string;kind:string;version:string;selection:{state?:string;
  reason?:string;preferred?:Pick;initial?:Pick;best?:Pick;execution?:Pick;changes?:number;preferred_since?:string};alternatives:Pick[]}[]};
const marketName = (market:string) => MARKET_DISPLAY_NAMES[market] ?? market;

export default async function PrematchPage({searchParams}: {searchParams:Record<string,string|undefined>}) {
  const match = /^\d+$/.test(searchParams.match ?? "") ? searchParams.match : undefined;
  const protocol = Object.hasOwn(protocols,searchParams.protocol ?? "") ? searchParams.protocol! : "dynamic_12h_3h30";
  const strategy = Object.hasOwn(labels,searchParams.strategy ?? "") ? searchParams.strategy! : "mixta_80_20";
  const band = ranges.includes(searchParams.band ?? "") ? searchParams.band! : "principal";
  const cohort = ["all","no_corners","only_corners"].includes(searchParams.cohort ?? "") ? searchParams.cohort! : "all";
  const page = Math.max(1,Number(searchParams.page)||1);
  const query = new URLSearchParams({strategy,band,cohort,page:String(page)});
  for (const key of ["competition","market","start","end","method","capital"]) {
    if (!match && searchParams[key]) query.set(key,searchParams[key]!);
  }
  const wantsRanking = searchParams.ranking === "1" && ["early_12h","dynamic_12h_3h30"].includes(protocol);
  const [history,reports,competitions,ranking] = await Promise.all([
    match ? apiFetch<History>(`/prematch/matches/${match}?${query}`).catch(() => null) : null,
    match ? [] : Promise.all(Object.keys(protocols).map(key => {
      const current = new URLSearchParams(query);
      current.set("protocol",key);
      if (key !== protocol) {current.delete("method"); current.set("size","1");}
      return apiFetch<Report>(`/prematch/report?${current}`).catch(() => null);
    })),
    match ? [] : getCompetitions().catch(() => []),
    !match && wantsRanking ? apiFetch<Ranking>(`/prematch/ranking?${query}&protocol=${protocol}`).catch(() => null) : null,
  ]);
  const report = reports[Object.keys(protocols).indexOf(protocol)];
  const pageUrl = (p:number) => {
    const params = new URLSearchParams(query);
    params.set("page",String(p));
    if (match) params.set("match",match);
    else {params.set("protocol",protocol); if (wantsRanking) params.set("ranking","1");}
    return `/pre-match?${params}`;
  };
  return <main className="lab-shell">
    <header className="lab-hero"><Link className="lab-breadcrumb" href={match ? `/matches/${match}` : "/"}>Volver</Link>
      <div className="lab-heading"><div><h1>{history?.match ?? "Evolución y protocolos prepartido"}</h1>
        <p>Cuota observada, vigente y ejecutada virtualmente.</p></div></div></header>
    <form className="lab-filters lab-filter-grid prematch-filters" action="/pre-match">
      {match && <input type="hidden" name="match" value={match}/>}
      {!match && <label className="lab-field">Protocolo del detalle<select name="protocol" defaultValue={protocol}>
        {Object.entries(protocols).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</select></label>}
      <label className="lab-field prematch-strategy">Estrategia<select name="strategy" defaultValue={strategy}>
        {Object.entries(labels).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label className="lab-field">Rango<select name="band" defaultValue={band}>
        {ranges.map(value => <option key={value}>{value}</option>)}</select></label>
      <label className="lab-field">Cohorte<select name="cohort" defaultValue={cohort}>
        <option value="all">Todos los mercados</option><option value="no_corners">Sin córners</option><option value="only_corners">Solo córners</option></select></label>
      {!match && <>
        <label className="lab-field">Competición<select name="competition" defaultValue={searchParams.competition ?? ""}>
          <option value="">Todas</option>{competitions.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
        <label className="lab-field">Mercado<select name="market" defaultValue={searchParams.market ?? ""}>
          <option value="">Todos</option>{Object.entries(MARKET_DISPLAY_NAMES).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label className="lab-field">Desde<input type="date" name="start" defaultValue={searchParams.start}/></label>
        <label className="lab-field">Hasta<input type="date" name="end" defaultValue={searchParams.end}/></label>
        <label className="lab-field">Método de capital<select name="method" defaultValue={searchParams.method ?? ""}>
          <option value="">Estadísticas de selección</option>{(report?.methods ?? reports.find(Boolean)?.methods ?? []).map(name => <option key={name}>{name}</option>)}</select></label>
        <label className="lab-field">Capital inicial (céntimos)<input type="number" name="capital" min={100} max={100000000} defaultValue={searchParams.capital ?? "30000"}/></label>
      </>}
      {!match && <label className="lab-field"><span>Clasificación multicriterio</span>
        <span><input type="checkbox" name="ranking" value="1" defaultChecked={wantsRanking}/> Calcular Top 3 para anticipada o dinámica</span></label>}
      <button className="lab-apply">Aplicar filtros</button>
    </form>
    {match ? history ? <section className="lab-panel p-4">
      {!history.rows.length && <p>Todavía no hay observaciones registradas para este partido.</p>}
      {history.rows.map(event => <details className="border-b border-white/10 py-3" key={event.at+event.version}>
        <summary>{formatMatchDateTime(event.at)} · {states[event.selection.state ?? ""] ?? (event.kind === "cancelled" ? "Ventana cancelada" : "Sin selección")}
          {event.selection.preferred && ` · ${marketName(event.selection.preferred.market)} · ${number(event.selection.preferred.price,2)}`}</summary>
        <p>{reasons[event.selection.reason ?? ""]} · {event.version}</p>
        {event.selection.preferred_since && <p>Preferida desde {formatMatchDateTime(event.selection.preferred_since+"Z")}</p>}
        <p>Cambios {event.selection.changes ?? 0} · Prob. {rate(event.selection.preferred?.probability)} · Valor esperado {rate(event.selection.preferred?.ev)}</p>
        <p>Inicial {number(event.selection.initial?.price,2)} · Mejor observada {number(event.selection.best?.price,2)} · Ejecutada {number(event.selection.execution?.price,2)}</p>
        <ul className="space-y-1 py-2">{event.alternatives.map((pick,i) => <li key={i}>
          {marketName(pick.market)} {pick.line ?? ""} · {pick.bookmaker} · Cuota {number(pick.price,2)} · Prob. {rate(pick.probability)} · Puntuación {number(pick.score,3)}
        </li>)}</ul>
      </details>)}
    </section> : <p role="status">No se pudo consultar la evolución.</p> : <>
      <p className="py-2 text-sm text-slate-400">La mejor cuota histórica es un escenario teórico. Queda fuera de la Arena, Élite y las clasificaciones prospectivas.</p>
      {wantsRanking && <section className="lab-panel p-4">
        <h2>Top 3 · {protocols[protocol]}</h2>
        <p>Clasificación retrospectiva sobre decisiones registradas. El control de cinco horas conserva su clasificación en Capital Lab.</p>
        {!ranking?.top.length && <p>{ranking ? "Todavía no existen selecciones liquidadas que se puedan clasificar." : "No se pudo calcular la clasificación."}</p>}
        {ranking?.top.map((item,index) => {
          const scenario = new URLSearchParams(query);
          scenario.set("strategy",item.strategy); scenario.set("band",item.band);
          scenario.set("method",item.method); scenario.set("protocol",protocol); scenario.delete("page");
          return <div key={item.id} className="border-t border-white/10 py-2">
            <Link href={`/pre-match?${scenario}`}>{index+1}. {labels[item.strategy]} · {item.band} · {item.method}</Link>
            <p>{number(item.grade?.lower,2)}–{number(item.grade?.upper,2)} / 100 · {item.confidence.sample} liquidaciones · {number(item.metrics.net_profit_cents/100,2)} €</p>
          </div>;
        })}
      </section>}
      <section className="lab-panel p-4">
        <ResponsiveTable scrollLabel="Comparación de protocolos" mode="matrix" className="lab-table"><thead><tr>
          {["Protocolo","Selecciones","A/F","Acierto","Brier","Log Loss","Calibración ECE","Cuota","VE","ROI virtual","Cambios"].map(label => <th key={label}>{label}</th>)}
        </tr></thead><tbody>{Object.entries(protocols).map(([key,label],i) => {
          const item = reports[i];
          return <tr key={key}><th scope="row">{label}</th>{item ? <>
            <td>{item.total}</td><td>{item.wins}/{item.losses}</td><td>{rate((item.wins+item.losses) ? item.wins/(item.wins+item.losses) : null)}</td>
            <td>{number(item.probability.brier,3)}</td><td>{number(item.probability.log_loss,3)}</td><td>{rate(item.calibration.ece)}</td>
            <td>{number(item.price,2)}</td><td>{rate(item.ev)}</td><td>{rate(item.economics.roi)}</td><td>{item.changes}</td>
          </> : <td colSpan={10}>Datos no disponibles para estos filtros</td>}</tr>;
        })}</tbody></ResponsiveTable>
      </section>
      {report && <section className="lab-panel space-y-3 p-4">
        <h2>{protocols[protocol]}</h2>
        <p>Cuotas medias · Inicial {number(report.initial_price,2)} · Mejor observada {number(report.best_price,2)} · Ejecutada {number(report.execution_price,2)} · CLV {rate(report.clv)} ({report.clv_n} verificadas)</p>
        <p>ROI estable {rate(report.stable.roi)} ({report.stable.settled} liquidadas) · ROI sustituido {rate(report.replaced.roi)} ({report.replaced.settled} liquidadas)</p>
        {report.simulation && <p>Capital final {number(report.simulation.final_capital_cents/100,2)} € · Beneficio {number(report.simulation.net_profit_cents/100,2)} € · ROI {rate(report.simulation.roi)} · Drawdown {rate(report.simulation.max_drawdown_pct)}</p>}
        {!report.rows.length && <p>Sin selecciones observadas en este periodo.</p>}
        {report.rows.map(pick => <div key={pick.match_id}><Link href={`/pre-match?match=${pick.match_id}&strategy=${strategy}&band=${band}&cohort=${cohort}`}>{pick.match}</Link>
          <p>{pick.kickoff && formatMatchDateTime(pick.kickoff)} · {marketName(pick.market)} · {number(pick.price,2)} · {pick.outcome}</p></div>)}
      </section>}
    </>}
    <nav className="lab-strategy-selector" aria-label="Páginas del historial">
      {page>1 && <Link href={pageUrl(page-1)}>Anterior</Link>}<span>Página {page}</span>
      {(history?.more || (report?.total ?? 0)>page*25) && <Link href={pageUrl(page+1)}>Siguiente</Link>}
    </nav>
  </main>;
}
