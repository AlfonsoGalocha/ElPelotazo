"use client";

import {ResponsiveTable} from "@/components/ResponsiveTable";
import {useEffect, useState} from "react";
import {ArrowDown, ArrowDownUp, ArrowUp, FlaskConical, Shield, Target, TrendingUp} from "lucide-react";
import ComparisonCurve from "./ComparisonCurve";
import CapitalMatrix from "./CapitalMatrix";
import {scenarioQuery, useScenarios, type Scenario} from "./scenarios";
import {bandLabel, money, rate, tone, METHOD_LABELS, STRATEGY_LABELS, sportsAccuracy, type CapitalSummary, type Search} from "./dashboard";

const strategies = Object.keys(STRATEGY_LABELS);
const columns: {label:string; value:(s:CapitalSummary,key:string)=>string|number|null;
  format?:(s:CapitalSummary,key:string)=>string; color?:(s:CapitalSummary)=>string}[] = [
  {label:"Estrategia", value:(s:CapitalSummary, key:string) => STRATEGY_LABELS[key], format:(_:CapitalSummary, key:string) => STRATEGY_LABELS[key]},
  {label:"Liquidadas", value:(s:CapitalSummary) => s.sample_size},
  {label:"Ganadas", value:(s:CapitalSummary) => s.wins, color:() => "text-emerald-400"},
  {label:"Perdidas", value:(s:CapitalSummary) => s.losses, color:() => "text-red-400"},
  {label:"Acierto deportivo", value:sportsAccuracy, format:(s:CapitalSummary) => rate(sportsAccuracy(s))},
  {label:"Beneficio neto", value:(s:CapitalSummary) => s.net_profit_cents, format:(s:CapitalSummary) => money(s.net_profit_cents), color:(s:CapitalSummary) => tone(s.net_profit_cents)},
  {label:"Fallos con pago +2", value:(s:CapitalSummary) => s.early_payout?.eligible ? s.early_payout.converted : null,
    format:(s:CapitalSummary) => s.early_payout?.eligible ? String(s.early_payout.converted) : "—"},
  {label:"ROI", value:(s:CapitalSummary) => s.roi, format:(s:CapitalSummary) => rate(s.roi), color:(s:CapitalSummary) => tone(s.roi)},
  {label:"Capital final", value:(s:CapitalSummary) => s.final_capital_cents, format:(s:CapitalSummary) => money(s.final_capital_cents)},
  {label:"Caída máxima", value:(s:CapitalSummary) => s.max_drawdown_cents, format:(s:CapitalSummary) => money(s.max_drawdown_cents)},
];

export default function CapitalWorkbench({search, customMethods}: {search: Search; customMethods: string[]}) {
  const [selection,setSelection] = useState<Scenario>({
    strategy: search.strategy ?? "original", method: search.method ?? "fijo_10", band: search.band ?? "principal",
  });
  const [sort,setSort] = useState({column:0, ascending:true, active:false});
  const method=search.method ?? "fijo_10";
  const band=search.band ?? "principal";
  const key = scenarioQuery(search,{method,band,strategy:"original"},"comparison","strategy");
  const response = useScenarios([key])[key];
  const pending = response === undefined;
  const [previous, setPrevious] = useState<typeof response>();
  useEffect(() => { if (response) setPrevious(response); }, [response]);
  useEffect(() => {
    setSelection({strategy:search.strategy ?? "original", method, band});
  }, [search.strategy, method, band]);
  const displayed = pending ? previous : response;
  const rows = strategies.map(strategy => ({
    strategy,
    result: displayed?.comparison?.rows.find(row => row.strategy === strategy),
    needsFreeze: displayed?.needs_freeze,
  }));
  const curvesKey = `${key}&include_curves=true`;
  const curveResult = useScenarios(response?.comparison ? [curvesKey] : [])[curvesKey];
  const observed = rows.flatMap(({strategy,result}) => result?.sample_size ? [{strategy,summary:result}] : []);
  const maximum = (score:(s:CapitalSummary)=>number) => [...observed].sort((a,b) => score(b.summary)-score(a.summary))[0];
  const cards = [
    {label:"Mayor beneficio observado", icon:TrendingUp, best:maximum(s=>s.net_profit_cents), value:(s:CapitalSummary)=>money(s.net_profit_cents), color:(s:CapitalSummary)=>tone(s.net_profit_cents)},
    {label:"Mayor acierto deportivo", icon:Target, best:maximum(s=>sportsAccuracy(s)??0), value:(s:CapitalSummary)=>rate(sportsAccuracy(s))},
    {label:"Menor caída observada", icon:Shield, best:maximum(s=>-s.max_drawdown_cents), value:(s:CapitalSummary)=>money(s.max_drawdown_cents)},
    {label:"Mayor muestra observada", icon:FlaskConical, best:maximum(s=>s.sample_size), value:(s:CapitalSummary)=>String(s.sample_size)},
  ];
  const column = columns[sort.column];
  const sorted = sort.active ? [...rows].sort((a,b) => {
    const x = a.result ? column.value(a.result,a.strategy) : null;
    const y = b.result ? column.value(b.result,b.strategy) : null;
    if (x==null || y==null) return Number(x==null)-Number(y==null);
    const order = typeof x==="string" ? x.localeCompare(String(y),"es") : x-Number(y);
    return sort.ascending ? order : -order;
  }) : rows;
  const detail = !pending && method===selection.method && band===selection.band
    ? rows.find(row=>row.strategy===selection.strategy) : undefined;
  const curves = rows.flatMap(({strategy,result}) => {
    const points = curveResult?.comparison_curves?.[strategy];
    return result && points ? [{strategy, initial:result.initial_capital_cents, points}] : [];
  });
  return <div className="capital-workbench">
    {search.mode==="prospective" && <p className="capital-note">Comparación de escenarios congelados. El capital y la muestra proceden del ledger. Ámbito, competición, periodo y capital inicial se aplican a simulaciones históricas. Las bancas por jornada se consultan también en Seguimiento en directo.</p>}
    <div className="capital-observed">
      {cards.map(({label,icon:Icon,best,value,color}) => <section key={label} className="capital-observed-card">
        <Icon size={20} aria-hidden/><div><h2>{label}</h2><strong className={best ? color?.(best.summary) : undefined}>{best ? value(best.summary) : pending ? "Cargando…" : "Sin datos"}</strong>
        <p>{best && `${STRATEGY_LABELS[best.strategy]} · ${best.summary.sample_size} liquidadas`}</p></div>
      </section>)}
    </div>
    <div className="capital-overview-grid">
      <section className="capital-workbench-panel">
        <div className="capital-panel-heading"><h2>Comparativa de estrategias</h2><span>{pending ? previous ? "Actualizando escenarios…" : "Cargando escenarios…" : "8 estrategias"}</span></div>
        <p className="capital-note">{METHOD_LABELS[method]??method} · {bandLabel(band)}. Los máximos describen la muestra observada. Evidencia estadística no evaluada.</p>
        <div className="capital-table-scroll" tabIndex={0} role="region" aria-label="Comparativa de ocho estrategias">
          <ResponsiveTable mode="matrix" className="capital-data-table">
            <thead><tr>{columns.map(({label},i)=>{
              const active=sort.active && sort.column===i;
              const Icon=active ? sort.ascending ? ArrowUp : ArrowDown : ArrowDownUp;
              return <th key={label} scope="col" aria-sort={active ? sort.ascending ? "ascending" : "descending" : undefined}>
                <button type="button" onClick={()=>setSort({column:i, ascending:active ? !sort.ascending : i===0, active:true})}>{label}<Icon size={12} aria-hidden/></button>
              </th>;
            })}</tr></thead>
            <tbody>{sorted.map(({strategy,result:summary,needsFreeze})=>{
              return <tr key={strategy} data-selected={strategy===selection.strategy} onClick={()=>setSelection(previous=>({...previous,strategy}))}>
                <th scope="row"><button type="button" aria-pressed={strategy===selection.strategy}>{STRATEGY_LABELS[strategy]}</button>
                  {summary && <small>{summary.pending} pendientes · {summary.abstained} abstenciones</small>}</th>
                {summary && !needsFreeze ? columns.slice(1).map(({label,value,format,color})=>
                  <td key={label} className={color?.(summary)}>{format ? format(summary,strategy) : value(summary,strategy)}</td>
                ) : <td colSpan={8}>{needsFreeze ? "Requiere congelar un método" : pending ? "Cargando…" : "Sin datos"}</td>}
              </tr>;
            })}</tbody>
          </ResponsiveTable>
        </div>
      </section>
      <ComparisonCurve curves={curves} selected={selection.strategy} prospective={search.mode==="prospective"} pending={pending || (!!response?.comparison && curveResult === undefined)}/>
    </div>
    <CapitalMatrix search={search} selection={selection} onSelect={setSelection} customMethods={customMethods}
      selectedSummary={detail?.needsFreeze ? undefined : detail?.result} ready={!pending}/>
    <div className="sr-only" aria-live="polite">Estrategia seleccionada: {STRATEGY_LABELS[selection.strategy]}</div>
  </div>;
}
