"use client";

import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {useEffect, useRef, useState} from "react";
import {ArrowUpRight, Grid3X3} from "lucide-react";
import ScenarioTable from "./ScenarioTable";
import {scenarioQuery, useScenarios, type Scenario} from "./scenarios";
import {bandLabel, CAPITAL_BANDS, METHOD_LABELS, money, rate, STRATEGY_LABELS, tone, url,
  type CapitalSummary, type Search} from "./dashboard";

const strategies = Object.keys(STRATEGY_LABELS);
const accuracy = (s: CapitalSummary) => s.wins + s.losses ? s.wins / (s.wins + s.losses) : null;
const perspectives = {method_band: "Métodos × rangos", strategy_band: "Estrategias × rangos", strategy_method: "Estrategias × métodos"} as const;
const metrics: Record<string, {label:string; value:(s:CapitalSummary)=>number|null; format:(v:number)=>string; tone?:"signed"|"drawdown"}> = {
  profit:{label:"Beneficio neto",value:s=>s.net_profit_cents,format:money,tone:"signed"},
  capital:{label:"Capital final",value:s=>s.final_capital_cents,format:money,tone:"signed"},
  growth:{label:"Crecimiento",value:s=>s.growth_pct,format:rate,tone:"signed"},
  roi:{label:"ROI sobre volumen",value:s=>s.roi,format:rate,tone:"signed"},
  accuracy:{label:"Porcentaje de acierto",value:accuracy,format:rate},
  record:{label:"Aciertos y fallos",value:accuracy,format:rate},
  drawdown:{label:"Caída máxima",value:s=>s.max_drawdown_cents,format:money,tone:"drawdown"},
  settled:{label:"Operaciones liquidadas",value:s=>s.sample_size,format:String},
  risk:{label:"Probabilidad simulada de pérdida",value:()=>null,format:rate,tone:"drawdown"},
};
const methodLabel = (method:string) => METHOD_LABELS[method] ?? method;
const identity = (scenario:Scenario) => `${scenario.strategy}:${scenario.method}:${scenario.band}`;

function Detail({selection, summary, search}: {selection:Scenario;summary?:CapitalSummary;search:Search}) {
  return <section className="capital-workbench-panel capital-scenario">
    <div className="capital-panel-heading"><h2>Escenario seleccionado</h2></div>
    <div className="capital-scenario-title"><strong>{STRATEGY_LABELS[selection.strategy]}</strong>
      <p>{methodLabel(selection.method)} · {bandLabel(selection.band)}</p>
      <span className={search.mode==="prospective" ? "capital-live" : "capital-historical"}>
        {search.mode==="prospective" ? "Prospectivo" : "Simulación histórica"}
      </span>
    </div>
    {summary ? <dl>
      {[
        ["Capital inicial",money(summary.initial_capital_cents)],["Capital actual",money(summary.final_capital_cents)],
        ["Disponible",money(summary.available_cents)],["Comprometido",money(summary.committed_cents)],
        ...(summary.protected_reserve_cents ? [["Reserva protegida",money(summary.protected_reserve_cents)]] : []),
        ["Beneficio neto",money(summary.sample_size ? summary.net_profit_cents : null)],["Crecimiento",rate(summary.sample_size ? summary.growth_pct : null)],
        ["ROI",rate(summary.roi)],["Caída máxima",money(summary.sample_size ? summary.max_drawdown_cents : null)],
        ["Aciertos",summary.wins],["Fallos",summary.losses],["Acierto",rate(accuracy(summary))],
        ["Pendientes",summary.pending],["Abstenciones",summary.abstained],["Liquidadas",summary.sample_size],
      ].map(([label,value]) => <div key={label}><dt>{label}</dt><dd className={label==="Beneficio neto" ? tone(summary.net_profit_cents) : label==="Aciertos" ? "text-emerald-400" : label==="Fallos" ? "text-red-400" : undefined}>{value}</dd></div>)}
    </dl> : <p className="capital-note">Sin datos del escenario.</p>}
    <Link className="capital-detail-link" href={url({...search,...selection,tab:"simulator",history_page:undefined})} prefetch={false}>
      Ver análisis completo <ArrowUpRight size={16} aria-hidden/>
    </Link>
  </section>;
}

export default function CapitalMatrix({search,selection,onSelect,customMethods,selectedSummary,ready}: {
  search:Search; selection:Scenario; onSelect:(scenario:Scenario)=>void; customMethods:string[]; selectedSummary?:CapitalSummary; ready:boolean;
}) {
  const [perspective,setPerspective]=useState<keyof typeof perspectives>("method_band");
  const [metric,setMetric]=useState("profit");
  const [showTable,setShowTable]=useState(false);
  const [visible,setVisible]=useState(false);
  const [tooltip,setTooltip]=useState<Scenario | null>(null);
  const matrix=useRef<HTMLElement>(null);
  useEffect(()=>{
    if (!matrix.current) return;
    const observer=new IntersectionObserver(entries=>{
      if (entries.some(item=>item.isIntersecting)) {setVisible(true);observer.disconnect();}
    },{rootMargin:"180px"});
    observer.observe(matrix.current);
    return ()=>observer.disconnect();
  },[]);

  const methods=[...new Set([...Object.keys(METHOD_LABELS),...customMethods])];
  const rowKeys=perspective==="method_band" ? methods : strategies;
  const colKeys=perspective==="strategy_method" ? methods : CAPITAL_BANDS;
  const cellScenario=(row:string,col:string):Scenario => ({
    strategy:perspective==="method_band" ? selection.strategy : row,
    method:perspective==="method_band" ? row : perspective==="strategy_method" ? col : selection.method,
    band:perspective==="strategy_method" ? selection.band : col,
  });
  const matrixCells=rowKeys.map(row=>colKeys.map(col=>{
    const scenario=cellScenario(row,col);
    const custom=!Object.hasOwn(METHOD_LABELS,scenario.method);
    const strategyGroup=perspective==="strategy_band" || perspective==="strategy_method" && custom;
    const queryScenario=strategyGroup ? {...scenario,strategy:"original"} : {...scenario,method:"fijo_10"};
    const query=perspective==="method_band" && custom ? scenarioQuery(search,scenario,"evolution") :
      scenarioQuery(search,queryScenario,"comparison",strategyGroup ? "strategy" : "method");
    return {scenario,query,customSingle:perspective==="method_band" && custom};
  }));
  const results=useScenarios(ready && visible ? matrixCells.flat().map(cell=>cell.query) : []);
  const getSummary=(cell:typeof matrixCells[number][number]) => {
    const result=results[cell.query];
    if (cell.customSingle) return result?.summary;
    return result?.comparison?.rows.find(row=>row.method===cell.scenario.method && row.strategy===cell.scenario.strategy);
  };
  const supportsRisk=search.mode!=="prospective" && search.bankroll_mode!=="per_round" &&
    search.period!=="round" && !search.date_from && !search.date_to;
  const riskKey=scenarioQuery(search,selection,"risk");
  const risk=useScenarios(supportsRisk && !showTable && metric==="risk" ? [riskKey] : [])[riskKey];
  const cellValue=(summary:CapitalSummary):number|null => summary.sample_size ? metrics[metric].value(summary) : null;
  const scale=Math.max(1,...matrixCells.flat().map(cell=>{
    const summary=getSummary(cell);
    const value=summary ? cellValue(summary) : null;
    return Math.abs(value==null ? 0 : metric==="capital" ? value-summary!.initial_capital_cents : value);
  }));
  const currentCell=matrixCells.flat().find(cell=>identity(cell.scenario)===identity(selection));
  const hoveredCell=tooltip && matrixCells.flat().find(cell=>identity(cell.scenario)===identity(tooltip));
  const hovered=hoveredCell && getSummary(hoveredCell);
  const detail=selectedSummary ?? (currentCell ? getSummary(currentCell) : undefined);
  const failed=matrixCells.flat().some(cell=>results[cell.query]===null);
  return <div className="capital-matrix-grid">
    <section ref={matrix} className="capital-workbench-panel">
      <div className="capital-panel-heading"><h2><Grid3X3 size={18} aria-hidden/> {showTable ? "Resumen de escenarios" : "Matriz de rendimiento"}</h2>
        {!showTable && <label>Métrica <select value={metric} onChange={event=>setMetric(event.target.value)}>{Object.entries(metrics).filter(([key])=>key!=="risk" || supportsRisk).map(([key,item])=>
          <option key={key} value={key}>{item.label}</option>)}</select></label>}
      </div>
      <div className="capital-perspectives" aria-label="Formato de resultados">
        <button type="button" aria-pressed={!showTable} onClick={()=>setShowTable(false)}>Mapa de calor</button>
        <button type="button" aria-pressed={showTable} onClick={()=>setShowTable(true)}>Tabla de escenarios</button>
      </div>
      <div className="capital-perspectives" aria-label="Perspectiva de la matriz">
        {(Object.entries(perspectives) as [keyof typeof perspectives,string][]).map(([key,label])=><button type="button"
          key={key} aria-pressed={perspective===key} onClick={()=>{setPerspective(key);setTooltip(null);}}>{label}</button>)}
      </div>
      <p className="capital-note">{perspective==="method_band" ? STRATEGY_LABELS[selection.strategy] :
        perspective==="strategy_band" ? methodLabel(selection.method) : bandLabel(selection.band)} · Cada celda es un escenario independiente.
        {!showTable && metric==="risk" && " La simulación se carga para la celda seleccionada."}
        {failed && " Hay consultas que no pudieron completarse."}</p>
      {showTable ? <ScenarioTable selected={selection} onSelect={onSelect} rows={matrixCells.flat().map(cell=>({
        scenario:cell.scenario,summary:getSummary(cell),loading:results[cell.query]===undefined,
      }))}/> : <>
      <div className="capital-table-scroll" tabIndex={0} role="region" aria-label="Matriz de rendimiento">
        <ResponsiveTable mode="matrix" className="capital-data-table capital-heatmap"><thead><tr>
          <th scope="col">{perspective==="method_band" ? "Método" : "Estrategia"}</th>
          {colKeys.map(key=><th key={key} scope="col">{perspective==="strategy_method" ? methodLabel(key) : bandLabel(key)}</th>)}
        </tr></thead><tbody>
          {matrixCells.map((cells,i)=><tr key={rowKeys[i]}><th scope="row">{perspective==="method_band" ? methodLabel(rowKeys[i]) : STRATEGY_LABELS[rowKeys[i]]}</th>
            {cells.map(cell=>{
              const {scenario,query}=cell;
              const selected=identity(scenario)===identity(selection);
              const summary=getSummary(cell);
              const value=metric==="risk" ? (selected ? risk?.probability_of_loss ?? null : null) : summary ? cellValue(summary) : null;
              const score=value==null ? 0 : metric==="capital" ? value-summary!.initial_capital_cents : metric==="drawdown" ? -value : value;
              const color=metrics[metric].tone && score ? (score>0 ? "35, 205, 143" : "253, 87, 116") : "152, 127, 229";
              const opacity=value==null ? 0.06 : 0.11+0.29*Math.min(1,Math.abs(score)/scale);
              const label=value==null ? (metric==="risk" ? !selected ? "Seleccionar" : risk===undefined ? "Calculando…" : "Sin datos" :
                results[query]===undefined ? "Cargando…" : "Sin datos") :
                metric==="record" ? `${summary!.wins} / ${summary!.losses}` : metrics[metric].format(value);
              return <td key={identity(scenario)}><button type="button" aria-pressed={selected}
                aria-label={`${STRATEGY_LABELS[scenario.strategy]} · ${methodLabel(scenario.method)} · ${bandLabel(scenario.band)} · ${label}`}
                style={{background:`rgba(${color},${opacity})`}} onMouseEnter={()=>setTooltip(scenario)}
                onFocus={()=>setTooltip(scenario)} onClick={()=>onSelect(scenario)}>{label}</button></td>;
            })}
          </tr>)}
        </tbody></ResponsiveTable>
      </div>
      <div className="capital-cell-inspection" aria-live="polite">
        {tooltip ? <><strong>{STRATEGY_LABELS[tooltip.strategy]} · {methodLabel(tooltip.method)} · {bandLabel(tooltip.band)}</strong>
          {hovered ? <p>{money(hovered.initial_capital_cents)} → {money(hovered.final_capital_cents)} · Neto {money(hovered.net_profit_cents)}
            {" · "}ROI {rate(hovered.roi)} · {hovered.wins} aciertos / {hovered.losses} fallos · {hovered.pending} pendientes
            {" · "}{hovered.abstained} abstenciones · {hovered.sample_size} liquidadas · Caída {money(hovered.max_drawdown_cents)}</p> :
            <p>Sin datos para esta celda o consulta en curso.</p>}</> : <p>Pasa el cursor o enfoca una celda para consultar sus métricas.</p>}
      </div>
      </>}
    </section>
    <Detail key={identity(selection)} selection={selection} summary={detail} search={search}/>
  </div>;
}
