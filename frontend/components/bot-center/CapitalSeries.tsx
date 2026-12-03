"use client";

import {Area, CartesianGrid, ComposedChart, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {money} from "../../app/bot-center/dashboard";
import type {CapitalSeriesInput} from "./LazyCapitalSeries";

const colors = ["#c084fc","#34d399","#60a5fa","#fb923c"];

export default function CapitalSeries({sets}: {sets:CapitalSeriesInput[]}) {
  const ticks = new Map<string, Record<string,number|string>>();
  sets.forEach((s,i)=>s.points.forEach(point=>{
    const row=ticks.get(point.at) ?? {at:point.at};
    row["series"+i]=point.equity;
    ticks.set(point.at,row);
  }));
  const points=[...ticks.values()].sort((a,b)=>String(a.at).localeCompare(String(b.at)));
  return <div className="h-64 min-w-0">
    <ResponsiveContainer width="100%" height="100%"><ComposedChart data={points}>
      <CartesianGrid stroke="#403554" strokeDasharray="3 5"/>
      <XAxis dataKey="at" tick={{fill:"#94a3b8",fontSize:11}} tickFormatter={value=>String(value).slice(0,10)}/>
      <YAxis tick={{fill:"#94a3b8",fontSize:11}} tickFormatter={money} domain={["auto","auto"]}/>
      <Tooltip contentStyle={{background:"#1e1830",borderColor:"#5b497d"}} formatter={(value:number)=>money(value)}/>
      <Legend/>
      {sets.map((s,i)=><Area key={s.name} type="stepAfter" connectNulls dataKey={"series"+i}
        name={s.name} stroke={colors[i]} fill={colors[i]} fillOpacity={.10} dot={false} isAnimationActive={false}/>)}
    </ComposedChart></ResponsiveContainer>
  </div>;
}

