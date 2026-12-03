import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {apiFetch} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {labels, number, panel, rate, reportQuery, url, type Search} from "./dashboard";

type Metrics = {matches:number; selections:number; settled:number; wins:number; losses:number; accuracy:number|null;
  roi:number|null; mean_probability:number|null; mean_odds:number|null; date_blocks:number; accuracy_interval:[number,number]|null};
type Quality = {n:number;brier:number|null;log_loss:number|null;ece:number|null;roi?:number|null};
type Research = {start:string; cuts:number; baseline_cuts:number; unique_selections:number; reviews:number[];
  availability:Record<string,number>; groups:Record<string,Metrics & {
    paired:Record<string,Quality>;by_strategy:Record<string,Quality>;curve:{at:string;profit_cents:number}[]}>;
  patterns:({pattern:string}&Metrics)[]; segments:({league:string;market:string}&Metrics)[];
  features:({feature:string;value:string}&Metrics)[]; model_versions:({version:string}&Metrics)[];
  latest:{match_id:number;match:string;capture:string;events:{market:string;strategies:string[];outcome:string}[];abstain:string[];unavailable:string[]}[]};

function Table({rows}: {rows:{name:string;metrics:Metrics}[]}) {
  if (!rows.length) return <p className="text-sm text-slate-400">Todavía no hay observaciones en la muestra prospectiva.</p>;
  return <div className="overflow-auto"><ResponsiveTable mode="matrix" className="w-full whitespace-nowrap text-left text-sm">
    <thead><tr>{["Grupo","Partidos","Selecciones","Liquidadas","A/F","Acierto","IC aprox.","Días","Prob. media","Cuota media","ROI virtual"].map(label =>
      <th className="p-2" key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{rows.map(({name,metrics:m}) => <tr key={name} className="border-t border-surface-border">
      {[name,m.matches,m.selections,m.settled,`${m.wins}/${m.losses}`,rate(m.accuracy),m.accuracy_interval?.map(rate).join(" a ") ?? "—",
        m.date_blocks,rate(m.mean_probability),number(m.mean_odds),rate(m.roi)].map((value,i) => <td className="p-2" key={i}>{value}</td>)}
    </tr>)}</tbody>
  </ResponsiveTable></div>;
}

export default async function ConsensusResearch({search}: {search: Search}) {
  const {query} = reportQuery(search, "comparison", "original");
  const filters = new URLSearchParams();
  for (const key of ["scope","competition","band","market"]) { const value=query.get(key); if(value) filters.set(key,value); }
  const data = await apiFetch<Research>(`/publications/strategies/consensus?${filters}`).catch(() => null);
  if (!data) return <p role="status" className={panel}>No se pudo cargar la investigación de consenso.</p>;
  return <section className={panel + " space-y-4"}>
    <h2 className="text-lg font-semibold">Investigación de consenso</h2>
    <p className="text-sm text-slate-300">Desde {formatMatchDateTime(data.start)} · {data.cuts} cortes · {data.unique_selections} selecciones únicas en esta banda y variante · {data.baseline_cuts} cortes anteriores excluidos.</p>
    <p className="text-xs text-slate-400">Se agrupan eventos dentro de cada corte. La proporción de votos no se usa como probabilidad. El ROI descriptivo toma la cuota archivada de la primera estrategia del grupo en el orden fijo del Laboratorio. Los intervalos remuestrean días completos. La muestra efectiva de días se muestra junto a partidos únicos.</p>
    <p className="text-xs text-slate-400">Revisión al alcanzar {data.reviews.join(", ")} selecciones únicas. {data.availability.abstain ?? 0} abstenciones · {data.availability.unavailable ?? 0} decisiones sin datos suficientes. Los periodos históricos y el selector individual de estrategia quedan fuera de este informe prospectivo.</p>
    <nav className="flex flex-wrap gap-3 text-sm text-accent" aria-label="Variante de investigación">
      {[["","Todos"],["no_corners","Sin córners"],["only_corners","Solo córners"]].map(([key,title]) =>
        <Link key={key} href={url({...search,tab:"consensus",market:key})} aria-current={(search.market ?? "")===key ? "page" : undefined}>{title}</Link>)}
    </nav>
    <Table rows={Object.entries(data.groups).map(([name,metrics]) => ({name,metrics}))}/>
    {Object.entries(data.groups).map(([name,group]) => <details key={name} className="rounded border border-surface-border p-3">
      <summary className="cursor-pointer">Grupo {name} · {group.selections} selecciones</summary>
      <p className="mt-2 text-sm text-slate-400">Comparación probabilística sobre los mismos eventos con las ocho probabilidades archivadas. Cada estrategia usa su propia probabilidad.</p>
      {Object.keys(group.paired).length ? <ul className="text-sm">
        {Object.entries(group.paired).map(([key,q]) => <li key={key}>{labels[key]} · n={q.n} · Brier {number(q.brier)} · Log Loss {number(q.log_loss)} · ECE {rate(q.ece)}</li>)}
      </ul> : <p className="text-sm text-slate-400">Sin muestra común liquidada.</p>}
      <p className="mt-2 text-sm text-slate-400">Selecciones propias del grupo</p>
      <ul className="text-sm">{Object.entries(group.by_strategy).map(([key,q]) => <li key={key}>{labels[key]} · n={q.n} · ROI {rate(q.roi)} · Brier {number(q.brier)} · Log Loss {number(q.log_loss)}</li>)}</ul>
      {group.curve.length > 0 && <p className="mt-2 text-sm">Evolución acumulada · {group.curve.map(point =>
        `${formatMatchDateTime(point.at,{day:"2-digit",month:"short"})} ${(point.profit_cents/100).toFixed(2)} €`).join(" / ")}</p>}
    </details>)}
    <details className="rounded border border-surface-border p-3"><summary className="cursor-pointer">Patrones de coincidencia</summary>
      <Table rows={data.patterns.map(({pattern,...metrics}) => ({name:pattern.split(" + ").map(key=>labels[key] ?? key).join(" + "),metrics}))}/></details>
    <details className="rounded border border-surface-border p-3"><summary className="cursor-pointer">Por competición, mercado y versión</summary>
      <Table rows={data.segments.map(({league,market,...metrics})=>({name:`${league} · ${MARKET_DISPLAY_NAMES[market] ?? market}`,metrics}))}/>
      <Table rows={data.model_versions.map(({version,...metrics})=>({name:version,metrics}))}/></details>
    <details className="rounded border border-surface-border p-3"><summary className="cursor-pointer">Variables de fiabilidad disponibles</summary>
      <Table rows={data.features.map(({feature,value,...metrics})=>({name:`${feature} · ${value}`,metrics}))}/></details>
    <details className="rounded border border-surface-border p-3"><summary className="cursor-pointer">Últimos cortes prospectivos</summary>
      <ul className="max-h-80 overflow-auto text-sm">{data.latest.map(row => <li key={row.match_id} className="border-t border-surface-border py-2">
        <Link href={`/matches/${row.match_id}`} className="text-accent">{row.match}</Link> · {formatMatchDateTime(row.capture)}
        <div>{row.events.map(event => `${MARKET_DISPLAY_NAMES[event.market] ?? event.market} (${event.strategies.length})`).join(" · ") || "Sin selecciones"} · {row.abstain.length} abstenciones · {row.unavailable.length} sin datos</div>
      </li>)}</ul>
    </details>
  </section>;
}
