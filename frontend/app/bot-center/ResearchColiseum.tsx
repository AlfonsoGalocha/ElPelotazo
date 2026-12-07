import Link from "next/link";
import {apiFetch} from "@/lib/api";
import {BAND_LABELS, STRATEGY_LABELS, type Query} from "./dashboard";

type Competitor = {id:number; name?:string; settled:number; net:number; roi:number|null;
  max_dd:number|null; warning?:string; estimate?:{p5:number;p25:number;expected:number;p75:number;p95:number;days:number;sample:number;cvar_final_cents?:number}};
type Arena = {at:string|null; days:string[]; jornada:string|null; groups:{id:string;count:number}[]; bots:number;
  observations:number; available_stress:number; categories:Record<string,{count:number;top:Competitor[]}>;fallen:Competitor[]};
const money = (x?:number|null) => x == null ? "—" : new Intl.NumberFormat("es-ES",{style:"currency",currency:"EUR"}).format(x/100);
const pct = (x?:number|null) => x == null ? "—" : new Intl.NumberFormat("es-ES",{style:"percent",maximumFractionDigits:2}).format(x);

export default async function ResearchColiseum({query}:{query:Query}) {
  const values = new URLSearchParams(Object.entries(query).filter(([k,v])=>v && ["strategy","band","market","universe","jornada","stress"].includes(k)) as [string,string][]);
  const category = ["legionarios","gladiadores","campeones","kamikazes"].includes(query.category ?? "") ? query.category! : "";
  const page = Math.max(1,parseInt(query.page ?? "1",10)||1);
  const [data, ranking] = await Promise.all([
    apiFetch<Arena>(`/bot-center/coliseum?${values}`).catch(()=>null),
    category ? apiFetch<{total:number;rows:Competitor[]}>(`/bot-center/coliseum/ranking?${values}&category=${category}&page=${page}`).catch(()=>null) : null,
  ]);
  const url = (cat:string, p=1) => `?tab=coliseum&${values}&category=${cat}&page=${p}`;
  function table(rows: Competitor[]) {
    return <div className="research-table" role="region" aria-label="Comparación de bots" tabIndex={0}><table>
      <thead><tr>{["Bot","Liquidadas","Neto virtual","ROI","Drawdown","Distribución por jornadas"].map(k=><th key={k} scope="col">{k}</th>)}</tr></thead>
      <tbody>{rows.map(row=><tr key={row.id}><th scope="row"><Link href={`/bot-center/bots/${row.id}`}>{row.name ?? `Bot ${row.id}`}</Link></th>
        <td>{row.settled}</td><td>{money(row.net)}</td><td>{pct(row.roi)}</td><td>{money(row.max_dd)}</td>
        <td>{row.estimate ? <details><summary>{money(row.estimate.expected)} mediana</summary>
          <p>P5 {money(row.estimate.p5)} · P25 {money(row.estimate.p25)} · P75 {money(row.estimate.p75)} · P95 {money(row.estimate.p95)}</p>
          {row.estimate.cvar_final_cents!=null && <p>Capital final medio en el peor 5 % · {money(row.estimate.cvar_final_cents)}</p>}
          <p>{row.estimate.days} bloques de jornadas · {row.estimate.sample} operaciones</p>
        </details> : row.warning ?? "Sin estimación reproducible"}</td></tr>)}</tbody>
    </table></div>;
  }
  return <div className="research-stack">
    <form className="bot-filter" action="/bot-center"><input type="hidden" name="tab" value="coliseum"/>
      <label>Estrategia<select name="strategy" defaultValue={query.strategy ?? "mixta_80_20"}>{Object.entries(STRATEGY_LABELS).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label>Cuota<select name="band" defaultValue={query.band ?? "principal"}>{Object.entries(BAND_LABELS).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label>Mercados<select name="market" defaultValue={query.market ?? "all"}><option value="all">Todos</option><option value="no_corners">Sin córners</option><option value="corners_only">Solo córners</option></select></label>
      <label>Jornada<select name="jornada" defaultValue={data?.jornada ?? ""}><option value="">Última disponible</option>{data?.days.map(day=><option key={day}>{day}</option>)}</select></label>
      <button type="submit" className="research-card">Aplicar</button>
    </form>
    {!data?.at ? <p className="research-card">El universo elegido todavía no tiene una instantánea del Coliseo.</p> : <>
      <section className="research-card"><h2>Universos de comparación</h2><p>{data.bots} bots · {data.observations} observaciones del universo.</p>
        <p>Los percentiles usan remuestreo de jornadas. Se omiten trayectorias que mezclan versiones o que no se pueden reconstruir.</p></section>
      {Object.entries(data.categories).map(([key,group])=><section className="research-card" key={key}>
        <h2 className="capitalize">{key} · {group.count}</h2>
        {table(category===key && ranking ? ranking.rows : group.top)}
        {category===key && ranking ? <nav className="research-links" aria-label="Paginación del Coliseo">
          {page>1 && <Link href={url(key,page-1)}>Anterior</Link>}
          {page*25<ranking.total && <Link href={url(key,page+1)}>Siguiente</Link>}
        </nav> : <Link href={url(key)}>Ver clasificación del grupo</Link>}
      </section>)}
      {!!data.fallen.length && <section className="research-card"><h2>Bancas agotadas</h2>{table(data.fallen)}</section>}
    </>}
  </div>;
}
