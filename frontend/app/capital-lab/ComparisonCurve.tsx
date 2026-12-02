"use client";

import {useState} from "react";
import {CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {formatMatchDateTime} from "@/lib/dates";
import {money, STRATEGY_LABELS, type CapitalReport} from "./dashboard";

type Curve = {strategy: string; initial: number; points: NonNullable<CapitalReport["chart_curve"]>};
const colors = ["#ae84fa", "#45dbad", "#60a5fa", "#fdba74", "#f472b6", "#a3e635", "#67e8f9", "#facc15"];
const color = (key: string) => colors[Object.keys(STRATEGY_LABELS).indexOf(key)];
const time = (at: number) => formatMatchDateTime(new Date(at).toISOString(), {day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"});

export default function ComparisonCurve({curves, selected, prospective, pending}: {
  curves: Curve[]; selected: string; prospective: boolean; pending: boolean;
}) {
  const [axis, setAxis] = useState<"time" | "operations">("time");
  const [hidden, setHidden] = useState<string[]>([]);
  const visible = curves.filter(curve => curve.points.length && !hidden.includes(curve.strategy));
  const initialValues = [...new Set(curves.map(curve => curve.initial))];
  const series = visible.map(curve => {
    let count = 0;
    return {curve, points: curve.points.map(point => {
      if (point.kind === "settlement") count += point.count ?? 1;
      return {x: axis === "time" ? Date.parse(point.at) : count, at: point.at, equity: point.equity_cents};
    })};
  });
  const coordinates = [...new Set(series.flatMap(item => item.points.map(point => point.x)))].sort((a, b) => a - b);
  if (coordinates.length) coordinates.unshift(axis === "time" ? coordinates[0] - 1 : 0);
  const positions = series.map(() => 0);
  const data = coordinates.map((x, index) => {
    const row: Record<string, number | boolean | string> = {x, initial: index === 0};
    series.forEach(({curve, points}, i) => {
      while (index && positions[i] < points.length && points[positions[i]].x <= x) positions[i]++;
      if (axis === "time" || x <= points[points.length - 1].x) {
        const last = points[positions[i] - 1];
        row[curve.strategy] = last?.equity ?? curve.initial;
        if (last) row[`${curve.strategy}_at`] = last.at;
      }
    });
    return row;
  });

  return <section className="capital-workbench-panel">
    <div className="capital-panel-heading">
      <h2>Evolución de banca</h2>
      <select aria-label="Eje de evolución" value={axis} onChange={event => setAxis(event.target.value === "time" ? "time" : "operations")}>
        <option value="time">Por fecha</option><option value="operations">Por operaciones</option>
      </select>
    </div>
    <p className="capital-note">{prospective ? "Fechas reales de liquidación del ledger." : "Secuencia simulada con la hora de inicio como referencia."}
      {initialValues.length > 1 && " Los capitales iniciales congelados difieren."}</p>
    {data.length ? <div className="h-[260px] w-full" role="img" aria-label="Evolución comparada del capital">
      <ResponsiveContainer>
        <LineChart data={data} margin={{top:8,right:12,bottom:3,left:3}}>
          <CartesianGrid vertical={false} stroke="#3b3554" strokeDasharray="3 4"/>
          <XAxis type="number" dataKey="x" domain={["dataMin","dataMax"]} minTickGap={45}
            tick={{fill:"#aaa2c3",fontSize:10}} tickFormatter={value => axis === "time" ? time(value) : String(value)}/>
          <YAxis width={67} domain={["auto","auto"]} tickFormatter={money} tick={{fill:"#aaa2c3",fontSize:10}}/>
          {initialValues.map(initial => <ReferenceLine key={initial} y={initial} stroke="#a098b5" strokeDasharray="4 4"/>)}
          <Tooltip content={({active,payload,label}) => active && payload?.length ? <div className="rounded border border-accent/40 bg-card p-2 text-xs">
            <p>{payload[0].payload.initial ? "Capital inicial" : axis === "time" ? time(Number(label)) : `Operaciones · ${label}`}</p>
            {payload.map(item => {
              const key = String(item.dataKey);
              const initial = visible.find(curve => curve.strategy === key)!.initial;
              const at = item.payload[`${key}_at`];
              return <p key={key} style={{color:item.color}}>{STRATEGY_LABELS[key]}{axis==="operations" && at ? ` · ${time(Date.parse(at))}` : ""} · {money(Number(item.value))} · Neto {money(Number(item.value)-initial)}</p>;
            })}
          </div> : null}/>
          {[...visible].sort((a,b) => Number(a.strategy === selected) - Number(b.strategy === selected)).map(({strategy}) =>
            <Line key={strategy} dataKey={strategy} type="stepAfter" stroke={color(strategy)}
              strokeWidth={strategy === selected ? 3 : 1.6} dot={false} activeDot={{r:4}} isAnimationActive={false}/>)}
        </LineChart>
      </ResponsiveContainer>
    </div> : <div className="capital-chart-empty" role="status">{pending ? "Cargando curvas…" : visible.length ? "Sin datos en este eje." : "Sin curvas visibles con liquidaciones."}</div>}
    <div className="capital-curve-legend" aria-label="Estrategias visibles en la gráfica">
      {Object.keys(STRATEGY_LABELS).map(key => {
        const curve = curves.find(item => item.strategy === key);
        return <button key={key} type="button" disabled={!curve?.points.length} aria-pressed={!hidden.includes(key) && !!curve?.points.length}
          className={selected === key ? "capital-legend-selected" : undefined}
          onClick={() => setHidden(previous => previous.includes(key) ? previous.filter(item => item !== key) : [...previous,key])}>
          <span style={{background:color(key)}}/>{STRATEGY_LABELS[key]}
        </button>;
      })}
    </div>
  </section>;
}
