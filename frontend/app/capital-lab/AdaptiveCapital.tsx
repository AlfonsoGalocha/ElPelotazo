"use client";

import {CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {formatMatchDateTime} from "@/lib/dates";
import {money, rate, type CapitalReport} from "./dashboard";

export default function AdaptiveCapital({data}: {data: NonNullable<CapitalReport["adaptive"]>}) {
  const points = data.points.map((point, index) => ({...point, index}));
  return <section className="lab-panel capital-chart">
    <h2>Exposición y fiabilidad de CAI</h2>
    <div className="space-y-3 p-4">
      <p className="text-sm">Exposición simultánea máxima {money(data.max_committed_cents)}</p>
      {points.length > 0 && <div className="grid gap-3 md:grid-cols-2">
        {([["Exposición individual", "fraction"], ["Probabilidad adaptada", "p_adapted"]] as const).map(([label, key]) =>
          <div className="h-56 min-w-0" key={key} role="img" aria-label={label}>
            <ResponsiveContainer>
              <LineChart data={points}>
                <CartesianGrid vertical={false} stroke="#3b3554" strokeDasharray="3 4"/>
                <XAxis dataKey="index" tickFormatter={index => points[index] ? formatMatchDateTime(points[index].at, {day:"numeric", month:"short"}) : ""} minTickGap={45}/>
                <YAxis domain={[0, key === "p_adapted" ? 1 : "auto"]} tickFormatter={rate}/>
                <Tooltip formatter={value => rate(Number(value))} labelFormatter={index => points[index] ? formatMatchDateTime(points[index].at) : ""}/>
                <Line dataKey={key} name={label} stroke="#b48bff" dot={false} isAnimationActive={false}/>
                {key === "p_adapted" && <Line dataKey="accuracy" name="Acierto previo" stroke="#34d399" dot={false} isAnimationActive={false}/>}
              </LineChart>
            </ResponsiveContainer>
          </div>)}
      </div>}
      <p className="text-xs text-slate-400">Hitos de operaciones liquidadas · {data.milestones.map(({target,reached}) => target + (reached ? " ✓" : "")).join(" · ")}</p>
    </div>
  </section>;
}
