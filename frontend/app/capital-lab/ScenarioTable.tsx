"use client";

import {ResponsiveTable} from "@/components/ResponsiveTable";
import {useState} from "react";
import {ArrowDown, ArrowDownUp, ArrowUp} from "lucide-react";
import {bandLabel, CAPITAL_BANDS, METHOD_LABELS, money, rate, STRATEGY_LABELS, tone, type CapitalSummary} from "./dashboard";
import type {Scenario} from "./scenarios";

type Row = {scenario:Scenario; summary?:CapitalSummary; loading:boolean};
const accuracy = (s?:CapitalSummary) => s && s.wins + s.losses ? s.wins / (s.wins + s.losses) : null;
const columns: {label:string; value:(r:Row)=>string|number|null|undefined; display?:(r:Row)=>string; signed?:boolean}[] = [
  {label:"Estrategia",value:r=>STRATEGY_LABELS[r.scenario.strategy]},
  {label:"Método",value:r=>METHOD_LABELS[r.scenario.method]??r.scenario.method},
  {label:"Cuota",value:r=>CAPITAL_BANDS.indexOf(r.scenario.band),display:r=>bandLabel(r.scenario.band)},
  {label:"Liquidadas",value:r=>r.summary?.sample_size},
  {label:"Aciertos",value:r=>r.summary?.wins},
  {label:"Fallos",value:r=>r.summary?.losses},
  {label:"Pendientes",value:r=>r.summary?.pending},
  {label:"Abstenciones",value:r=>r.summary?.abstained},
  {label:"Acierto",value:r=>accuracy(r.summary),display:r=>rate(accuracy(r.summary))},
  {label:"Neto",value:r=>r.summary?.net_profit_cents,display:r=>money(r.summary?.net_profit_cents),signed:true},
  {label:"ROI",value:r=>r.summary?.roi,display:r=>rate(r.summary?.roi),signed:true},
  {label:"Capital final",value:r=>r.summary?.final_capital_cents,display:r=>money(r.summary?.final_capital_cents)},
  {label:"Caída máxima",value:r=>r.summary?.max_drawdown_cents,display:r=>money(r.summary?.max_drawdown_cents)},
];
const id = ({strategy,method,band}:Scenario) => JSON.stringify([strategy, method, band]);

export default function ScenarioTable({rows,selected,onSelect}:{rows:Row[];selected:Scenario;onSelect:(scenario:Scenario)=>void}) {
  const [sort,setSort]=useState<{index:number;ascending:boolean}[]>([]);
  const ordered=[...rows].sort((a,b)=>{
    for (const {index,ascending} of sort) {
      const x=columns[index].value(a), y=columns[index].value(b);
      if (x==null && y==null) continue;
      if (x==null || y==null) return x==null ? 1 : -1;
      const result=typeof x==="number" ? x-Number(y) : x.localeCompare(String(y),"es");
      if (result) return ascending ? result : -result;
    }
    return 0;
  });
  return <>
    <p className="capital-note">La última columna pulsada ordena primero. Las anteriores desempatan con el sentido guardado.
      {sort.length>0 && <button className="ml-2 text-violet-300 hover:underline" type="button" onClick={()=>setSort([])}>Restablecer orden</button>}
    </p>
    <div className="capital-table-scroll max-h-[34rem]" tabIndex={0} role="region" aria-label="Tabla de escenarios">
      <ResponsiveTable mode="matrix" className="capital-data-table">
        <thead className="sticky top-0 z-10"><tr>{columns.map(({label},index)=>{
          const priority=sort.findIndex(item=>item.index===index);
          const criterion=sort[priority];
          const Icon=criterion ? criterion.ascending ? ArrowUp : ArrowDown : ArrowDownUp;
          return <th key={label} scope="col" aria-sort={priority===0 ? criterion.ascending ? "ascending" : "descending" : undefined}>
            <button type="button" onClick={()=>setSort(current=>[
              {index,ascending:criterion ? !criterion.ascending : index<3},...current.filter(item=>item.index!==index),
            ])}>{label}<Icon size={12} aria-hidden/>{criterion && <span className="text-violet-300"
              title={criterion.ascending ? "Ascendente" : "Descendente"}>{priority+1}</span>}</button>
          </th>;
        })}</tr></thead>
        <tbody>{ordered.map(row=><tr key={id(row.scenario)} data-selected={id(row.scenario)===id(selected)} onClick={()=>onSelect(row.scenario)}>
          <th scope="row"><button type="button" aria-pressed={id(row.scenario)===id(selected)}>{columns[0].value(row)}</button></th>
          <td>{columns[1].value(row)}</td><td>{bandLabel(row.scenario.band)}</td>
          {row.summary ? columns.slice(3).map(column=><td key={column.label}
            className={column.signed ? tone(Number(column.value(row))) : undefined}>{column.display?.(row) ?? column.value(row) ?? "—"}</td>) :
            <td colSpan={columns.length-3}>{row.loading ? "Cargando…" : "Sin datos"}</td>}
        </tr>)}</tbody>
      </ResponsiveTable>
    </div>
  </>;
}
