"use client";

import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatMatchDateTime } from "@/lib/dates";
import type { ShadowEconomics } from "@/lib/api";

const money = new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR" });

export default function FixedStrategyEquity({ original = [], corrected = [] }: {
  original?: ShadowEconomics["curve"];
  corrected?: ShadowEconomics["curve"];
}) {
  const originals = new Map(original.map(point => [point.at, point.profit_cents / 100]));
  const corrections = new Map(corrected.map(point => [point.at, point.profit_cents / 100]));
  const times = [...new Set([...originals.keys(), ...corrections.keys()])].sort();
  if (!times.length) return <p className="text-sm text-slate-400">La gráfica empieza con la primera selección liquidada.</p>;

  let originalBalance = 0;
  let correctedBalance = 0;
  const data = [{ at: "Inicio", original: 0, corrected: 0 }, ...times.map(at => {
    originalBalance = originals.get(at) ?? originalBalance;
    correctedBalance = corrections.get(at) ?? correctedBalance;
    return { at, original: originalBalance, corrected: correctedBalance };
  })];
  const date = (at: string) => at === "Inicio" ? at : formatMatchDateTime(at, {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
  });

  return <div className="h-64" aria-label="Gráfica de beneficio ficticio acumulado">
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 8 }}>
        <CartesianGrid vertical={false} stroke="#334155" strokeDasharray="3 3" />
        <ReferenceLine y={0} stroke="#64748b" />
        <XAxis dataKey="at" tickFormatter={date} minTickGap={36} tick={{ fill: "#94a3b8", fontSize: 11 }} />
        <YAxis tickFormatter={value => `${value} €`} tick={{ fill: "#94a3b8", fontSize: 11 }} />
        <Tooltip labelFormatter={date} formatter={(value: number) => money.format(value)}
          contentStyle={{ backgroundColor: "#0f172a", borderColor: "#475569" }} />
        <Legend />
        <Line name="Modelo original" type="stepAfter" dataKey="original" stroke="#60a5fa" dot={false} strokeWidth={2} isAnimationActive={false} />
        <Line name="Calibración corregida" type="stepAfter" dataKey="corrected" stroke="#4ade80" dot={false} strokeWidth={2} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  </div>;
}
