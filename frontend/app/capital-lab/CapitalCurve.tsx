"use client";
import {useState} from "react";
import {CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {formatMatchDateTime} from "@/lib/dates";
import {money, type CapitalReport} from "./dashboard";

export default function CapitalCurve({report}:{report:Pick<CapitalReport,"summary"|"chart_curve"|"chart_clock">}) {
  const full=(report.chart_curve ?? []);
  const rounds=Array.from(new Set(full.flatMap(point=>point.round?[point.round]:[])));
  const [round,setRound]=useState("");
  const points=round ? full.filter(point=>point.round===round) : full;
  const initial=report.summary.initial_capital_cents;
  const data=points.length ? [{at:null,before_cents:initial,equity_cents:initial,kind:"initial",match:null},...points] : [];
  const time=(at:string|null)=>at ? formatMatchDateTime(at,{day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"}) : "Inicio";
  return <section className="lab-panel capital-chart">
    <h2>Evolución del capital</h2>
    <div className="space-y-2 p-4">
      <p className="text-xs text-slate-400">{report.chart_clock==="ledger_settlement"
        ? "Liquidaciones ordenadas por la hora guardada en el ledger. Las simultáneas se agrupan."
        : report.chart_clock==="adaptive_historical"
        ? "Se usa el registro del resultado cuando existe. En su ausencia, la simulación estima dos horas desde el inicio."
        : "Secuencia histórica simulada. Cada liquidación se coloca en el inicio del partido como referencia temporal."}</p>
      {rounds.length>1 && <label className="grid gap-1 text-xs">Tramo por jornada
        <select value={round} onChange={event=>setRound(event.target.value)} className="max-w-72 rounded border border-surface-border bg-surface-raised p-2">
          <option value="">Todas las jornadas</option>{rounds.map(key=><option key={key}>{key}</option>)}</select></label>}
      {data.length ? <div className="h-[280px] w-full" role="img" aria-label="Gráfica de evolución del capital contable">
        <ResponsiveContainer>
          <LineChart data={data.map((point,index)=>({...point,index}))} margin={{top:8,right:12,left:2,bottom:4}}>
            <CartesianGrid vertical={false} stroke="#3b3554" strokeDasharray="3 4"/>
            <XAxis dataKey="index" tickFormatter={index=>time(data[index]?.at??null)} minTickGap={45} tick={{fill:"#aaa2c3",fontSize:10}}/>
            <YAxis width={67} tickFormatter={value=>money(value)} tick={{fill:"#aaa2c3",fontSize:10}} domain={["auto","auto"]}/>
            <ReferenceLine y={initial} stroke="#a098b5" strokeDasharray="4 4"/>
            <Tooltip content={({active,payload})=>{
              const point=payload?.[0]?.payload;
              return active && point ? <div className="rounded border border-accent/40 bg-card p-2 text-xs">
                <p>{time(point.at)} · {point.kind==="reset" ? "Reinicio de jornada" : point.kind==="initial" ? "Referencia inicial" : `${point.count??1} liquidación(es)`}</p>
                {point.match && <p>{point.match}</p>}
                <p>{money(point.before_cents)} → {money(point.equity_cents)}</p>
                <p>Neto acumulado · {money(point.equity_cents-initial)}</p>
              </div> : null;
            }}/>
            <Line dataKey="equity_cents" type="stepAfter" stroke="#b48bff" strokeWidth={2.5} dot={{r:2}} activeDot={{r:5}} isAnimationActive={false}/>
          </LineChart>
        </ResponsiveContainer>
      </div> : <p className="rounded-lg border border-surface-border p-6 text-sm text-slate-400">Sin liquidaciones registradas para este escenario.</p>}
    </div>
  </section>;
}
