"use client";

import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {useEffect,useState} from "react";
import Series from "./LazyCapitalSeries";
import {
  ARENA_SORT_LABELS, BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, PERIOD_LABELS, STRATEGY_LABELS,
  SUPERVISOR_STATE_LABELS, botUrl, capitalLabel, money, options, rate, tone, type ArenaPage, type ArenaRow, type Catalog, type Query,
} from "../../app/bot-center/dashboard";
import {action, CapitalFields, Filters, Pager, SelectField} from "./ListControls";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4";
type Details = {curve:{at:string; equity:number; reliability:number|null}[]; volume:number; abstentions:number;
  peak_exposure:number; drawdown_pct:number|null; wins:number; losses:number; pending:number; max_stake:number; rank:number|null};
export type Comparison = {rows:(ArenaRow & {details:Details; quality?:{lower:number; upper:number; coverage:number}})[];
  limitations:string[]; matched:boolean};

function ComparisonPanel({result}:{result:Comparison}) {
  const [selectedMetric, setSelectedMetric] = useState("ROI");
  const metrics:[string,(r:Comparison["rows"][number])=>string][]=[
    ["Capital final",r=>money(r.final_capital_cents)],["Beneficio",r=>money(r.net_profit_cents)],["ROI",r=>rate(r.roi)],
    ["Aciertos / fallos",r=>r.wins+" / "+r.losses],["Acierto",r=>rate(r.hit_rate)],
    ["Drawdown",r=>money(r.max_drawdown_cents)+" / "+rate(r.details.drawdown_pct)],
    ["Rentabilidad ajustada",r=>r.risk_adjusted_return?.toFixed(2) ?? "—"],["Volumen",r=>money(r.details.volume)],
    ["Exposición máxima",r=>money(r.details.peak_exposure)],["Abstenciones",r=>String(r.details.abstentions)],
    ["Probabilidad simulada de pérdida",r=>rate(r.simulated_loss_probability)],
    ["Evidencia",r=>r.evidence_state ? SUPERVISOR_STATE_LABELS[r.evidence_state] : "Insuficiente"],
    ["Puntuación del Supervisor",r=>r.supervisor_score?.toFixed(2) ?? "—"],
  ];
  const metric = metrics.find(([label]) => label === selectedMetric) ?? metrics[0];
  return <section className={panel+" bot-comparison"} aria-label="Comparador de bots">
    <h2 className="mb-2 font-semibold">Comparación de bots</h2>
    <Series sets={result.rows.map(r=>({name:r.name,points:r.details.curve}))}/>
    <p className="my-2 text-sm text-slate-300">{result.matched
      ? "Comparación a igualdad de selecciones, volumen y pico de exposición."
      : "Control a igualdad de exposición no evaluable para esta selección."}</p>
    {!!result.limitations.length && <ul className="list-inside list-disc text-sm text-amber-300">
      {result.limitations.map(x=><li key={x}>{x}</li>)}</ul>}
    <div className="mobile-only bot-comparison-picker">
      <label>Métrica
        <select className="rounded border border-surface-border bg-surface-raised px-2" value={selectedMetric}
          onChange={event => setSelectedMetric(event.target.value)} aria-label="Métrica del comparador">
          {metrics.map(([label]) => <option key={label}>{label}</option>)}
        </select>
      </label>
      <dl aria-live="polite">
        {result.rows.map(row => <div key={row.bot_id}><dt><Link href={botUrl(row.bot_id)} prefetch={false}>
          #{row.bot_id} · {row.name}</Link></dt><dd>{metric[1](row)}</dd></div>)}
      </dl>
    </div>
    <div className="bot-comparison-desktop overflow-x-auto"><ResponsiveTable mode="matrix" className="w-full text-sm"><thead><tr>
      <th className="text-left">Métrica</th>{result.rows.map(r=><th key={r.bot_id}><Link href={botUrl(r.bot_id)}>#{r.bot_id}</Link></th>)}
    </tr></thead><tbody>{metrics.map(([label,read])=><tr key={label} className="border-t border-surface-border">
      <th scope="row" className="py-2 text-left font-normal">{label}</th>
      {result.rows.map(r=><td className="px-2 text-center" key={r.bot_id}>{read(r)}</td>)}</tr>)}</tbody></ResponsiveTable></div>
  </section>;
}

export default function Arena({page, query, catalog}: {page:ArenaPage|null; query:Query; catalog:Catalog}) {
  const [picked,setPicked]=useState<{id:number;name:string}[]>([]);
  const [result,setResult]=useState<Comparison|null>(null);
  const [status,setStatus]=useState("");
  useEffect(()=>{
    try {setPicked(JSON.parse(sessionStorage.getItem("arena-selected-bots") ?? "[]"));} catch {setPicked([]);}
  },[]);
  useEffect(()=>{setResult(null);setStatus("");},[query.period]);
  const retain=(values:typeof picked)=>{
    setPicked(values); setResult(null); setStatus(""); sessionStorage.setItem("arena-selected-bots",JSON.stringify(values));
  };
  const toggle=(row:ArenaRow)=>retain(picked.some(p=>p.id===row.bot_id)
    ? picked.filter(p=>p.id!==row.bot_id) : [...picked,{id:row.bot_id,name:row.name}].slice(0,4));

  async function compare() {
    setStatus("Cargando comparación…");
    try {
      const params=new URLSearchParams({bot_ids:picked.map(r=>r.id).join(","),period:query.period ?? "cumulative"});
      const response=await fetch("/bot-center/api/arena/compare?"+params);
      if(!response.ok) throw Error();
      const data:Comparison=await response.json();
      setResult(data); setStatus(data.rows.length<picked.length ? "Algún bot carece de datos para este periodo." : "");
    } catch {setStatus("No se pudo consultar la comparación.");}
  }

  return <div className="space-y-3">
    <details className={panel} open={Boolean(query.q || query.strategy || query.band || query.market_scope ||
      query.period || query.capital_method || query.capital_family || query.sort_by || query.order)}>
      <summary className="cursor-pointer">Filtros y orden</summary>
      <Filters tab="arena" query={query}>
      <SelectField title="Periodo" name="period" options={PERIOD_LABELS} value={query.period ?? "cumulative"}/>
      <SelectField title="Estrategia" name="strategy" options={options(catalog.strategies,STRATEGY_LABELS)} value={query.strategy}/>
      <SelectField title="Rango" name="band" options={options(catalog.bands,BAND_LABELS)} value={query.band}/>
      <CapitalFields catalog={catalog} filters={query}/>
      <SelectField title="Mercado" name="market_scope" options={options(catalog.market_scopes,MARKET_SCOPE_LABELS)} value={query.market_scope}/>
      <SelectField title="Ordenar por" name="sort_by" options={ARENA_SORT_LABELS} value={query.sort_by}/>
      <SelectField title="Orden" name="order" options={{desc:"Descendente",asc:"Ascendente"}} value={query.order}/>
      </Filters>
    </details>
    <section className={panel}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="mb-1 font-semibold">Clasificación general · {PERIOD_LABELS[page?.period ?? query.period ?? "cumulative"]}</h2>
          <p className="text-sm text-slate-400">Resultado liquidado · banca virtual. Cada bot compite con su propio historial y nivel de riesgo.</p>
        </div>
        <Link className="text-sm text-violet-300 underline" href="/bot-center/coliseo?view=3d">Coliseo 3D y Supervisor</Link>
      </div>
      {!page?.has_evidence && <p className="mb-2 text-sm text-amber-300" role="status">
        Todavía no hay resultados liquidados suficientes para establecer una clasificación significativa.</p>}
    <div className="my-2" aria-label="Selección del comparador">
      <div className="flex flex-wrap items-center gap-2">
        <button className={action+" disabled:opacity-40"} disabled={picked.length<2 || status.startsWith("Cargando")} onClick={compare}>
          Comparar bots ({picked.length}/4)</button>
        {picked.map(p=><button type="button" className="rounded border border-surface-border px-2 py-1 text-xs"
          key={p.id} title={p.name} onClick={()=>retain(picked.filter(x=>x.id!==p.id))}>Quitar #{p.id}</button>)}
      </div>
      {status && <p role="status" className="mt-2 text-sm text-slate-300">{status}</p>}
    </div>
      <div className="overflow-x-auto">
        <ResponsiveTable mode="cards" primary="0,3,4,5,6,9" className="bot-arena-table text-left">
          <thead className="text-xs text-slate-400"><tr>{["Bot","Estrategia y rango","Método","A/F","Acierto","Resultado neto","ROI","Drawdown","Puntuación","Evidencia"]
            .map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody>{page?.rows.map((row,index)=><ResponsiveRow key={row.bot_id} className="border-t border-surface-border/60">
            <td><label className="mr-2 inline-flex items-center gap-1">
              <input aria-label={"Comparar "+row.name} type="checkbox" checked={picked.some(p=>p.id===row.bot_id)}
                disabled={picked.length>=4 && !picked.some(p=>p.id===row.bot_id)} onChange={()=>toggle(row)}/>
            </label><Link className="font-medium text-purple-200 hover:underline"
              href={botUrl(row.bot_id)+"?tab=operations&decision=selected"}>
              {row.settled_count > 0 && `${(page.page-1)*page.page_size+index+1}. `}Bot #{row.bot_id}
            </Link>{!row.name.startsWith("Catálogo") && <span className="block text-xs text-slate-400">{row.name}</span>}</td>
            <td data-label="Estrategia y rango">{STRATEGY_LABELS[row.strategy] ?? row.strategy}<br/>{BAND_LABELS[row.band] ?? row.band}</td>
            <td data-label="Método" className="!whitespace-normal">{capitalLabel(row.capital_method,row.capital_params,catalog)}</td>
            <td data-label="Aciertos / fallos">{row.wins} / {row.losses}</td>
            <td data-label="Acierto">{rate(row.hit_rate)}</td>
            <td data-label="Resultado neto" className={row.settled_count ? tone(row.net_profit_cents) : "text-slate-400"}>{row.settled_count ? money(row.net_profit_cents) : "Sin liquidar"}</td>
            <td data-label="ROI">{rate(row.roi)}</td>
            <td data-label="Drawdown">{money(row.max_drawdown_cents)}</td>
            <td data-label="Puntuación" title={row.quality ? `Cobertura ${row.quality.coverage} %; escala 0–100` : "Componentes no evaluables"}>
              {row.quality ? row.quality.lower.toFixed(1)+"–"+row.quality.upper.toFixed(1) : "—"}</td>
            <td data-label="Evidencia">{row.evidence_state ? SUPERVISOR_STATE_LABELS[row.evidence_state] : "Insuficiente"}</td>
          </ResponsiveRow>)}</tbody>
        </ResponsiveTable>
      </div>
      {page && <Pager data={page} query={{...query,tab:"arena"}} label="bots"/>}
    </section>
    {result && <ComparisonPanel result={result}/>}
  </div>;
}
