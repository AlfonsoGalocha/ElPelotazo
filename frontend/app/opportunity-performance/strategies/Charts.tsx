"use client";

import {ResponsiveTable} from "@/components/ResponsiveTable";
import {useState} from "react";
import {Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import CalibrationChart from "@/components/CalibrationChart";
import {formatMatchDateTime} from "@/lib/dates";
import type {ShadowEconomics} from "@/lib/api";
import {active, chip, idle, labels, money, number, panel, rate, short, tone, type Calibration, type Round} from "./dashboard";

const palette = ["#a78bfa", "#34d399", "#60a5fa", "#f59e0b", "#f472b6", "#22d3ee", "#fb7185", "#cbd5e1"];
const tooltip = {background: "#121827", border: "1px solid #293449", color: "#e2e8f0"};
const tick = {fill: "#94a3b8", fontSize: 11};
const kickoffLabel = (value: string) => formatMatchDateTime(value, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const compact = (key: string) => short[Object.keys(labels).indexOf(key)] ?? key;

export function Equity({strategies, selected, rounds}: {
  strategies: Record<string, ShadowEconomics>; selected: string; rounds?: Record<string, Round[]>;
}) {
  const [visible, setVisible] = useState([selected]);
  const keys = Object.keys(labels).filter(key => key in strategies && visible.includes(key));
  const points = new Map<string, Record<string, number>>();
  for (const key of keys) {
    for (const row of strategies[key].curve) {
      const current = points.get(row.at) ?? {};
      current[key] = row.profit_cents;
      points.set(row.at, current);
    }
  }
  const running: Record<string, number> = Object.fromEntries(keys.map(key => [key, 0]));
  const peak = {...running};
  const data = [...points].sort(([a], [b]) => a.localeCompare(b)).map(([at, values]) => {
    Object.assign(running, values);
    for (const key of keys) peak[key] = Math.max(peak[key], running[key]);
    return {at, ...running, ...Object.fromEntries(keys.map(key => [`${key}_drawdown`, peak[key] - running[key]]))};
  });
  const chart = (drawdown: boolean) => <div className="h-52">
    <ResponsiveContainer>
      <LineChart data={data} margin={{top: 8, right: 16, bottom: 4, left: 8}}>
        <CartesianGrid vertical={false} stroke="#293449" strokeDasharray="3 3"/>
        <XAxis dataKey="at" tickFormatter={kickoffLabel} tick={tick} minTickGap={55}/>
        <YAxis tick={tick} tickFormatter={value => `${value / 100} €`} width={66}/>
        <ReferenceLine y={0} stroke="#64748b"/>
        <Tooltip contentStyle={tooltip} labelFormatter={kickoffLabel} formatter={(value: number, name: string) => [money(value), name]}/>
        {keys.length > 1 && <Legend/>}
        {keys.filter(key => strategies[key].curve.length > 0).map(key => <Line key={key} type="stepAfter"
          dataKey={drawdown ? `${key}_drawdown` : key} name={labels[key]} stroke={palette[Object.keys(labels).indexOf(key)]}
          strokeWidth={2} dot={data.length <= 1} isAnimationActive={false}/>)}
      </LineChart>
    </ResponsiveContainer>
  </div>;
  return <div className="space-y-4">
    <section className={panel}>
      <h2 className="font-semibold">Beneficio virtual acumulado</h2>
      <p className="mb-3 text-xs text-slate-400">Resultados liquidados, ordenados por hora de inicio del partido.</p>
      {rounds && <div className="mb-3 flex gap-1.5 overflow-x-auto" aria-label="Estrategias en la gráfica">
        {Object.keys(labels).filter(key => key in strategies).map(key => <button key={key} type="button" aria-pressed={keys.includes(key)}
          className={`${chip} ${keys.includes(key) ? active : idle}`}
          onClick={() => setVisible(previous => previous.includes(key) ? previous.length === 1 ? previous : previous.filter(item => item !== key) : [...previous, key])}>
          {compact(key)}
        </button>)}
      </div>}
      {data.length ? chart(false) : <p className="py-4 text-sm text-slate-400">Sin resultados liquidados.</p>}
    </section>
    {rounds && <>
      <section className={panel}>
        <h2 className="font-semibold">Caída desde el máximo</h2>
        <p className="my-2 text-sm text-slate-400">{keys.map(key =>
          `${compact(key)} · ${strategies[key].settled ? money(strategies[key].drawdown_cents) : "—"}`).join(" / ")}</p>
        {data.length ? chart(true) : <p className="py-3 text-sm text-slate-400">Sin resultados liquidados.</p>}
      </section>
      <section className={panel}>
        <h2 className="font-semibold">Rendimiento por jornada</h2>
        <p className="my-2 text-xs text-slate-400">La jornada corresponde a la competición y temporada del partido. Solo se incluyen selecciones con jornada o fase registrada.</p>
        <div className="max-h-[460px] overflow-auto">
          <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
            <thead className="sticky top-0 bg-surface-raised"><tr>
              {["Estrategia", "Competición", "Temporada", "Jornada o fase", "Selecciones", "Liquidadas", "Acierto", "ROI", "Neto", "Caída máx."].map(label =>
                <th scope="col" key={label} className="px-3 py-2">{label}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-surface-border">{keys.flatMap(key => (rounds[key] ?? []).map(row =>
              <tr className="[&>td]:px-3 [&>td]:py-2" key={JSON.stringify([key, row.competition, row.season, row.round])}>
                <td>{labels[key]}</td><td>{row.competition}</td><td>{row.season ?? "—"}</td><td>{row.round}</td>
                <td>{row.selections}</td><td>{row.settled}</td><td>{rate(row.accuracy)}</td><td className={tone(row.roi)}>{rate(row.roi)}</td>
                <td>{money(row.settled ? row.profit_cents : null)}</td><td>{money(row.settled ? row.drawdown_cents : null)}</td>
              </tr>))}</tbody>
          </ResponsiveTable>
          {!keys.some(key => rounds[key]?.length) && <p className="py-4 text-sm text-slate-400">No hay jornadas registradas para estas selecciones.</p>}
        </div>
      </section>
    </>}
  </div>;
}

const comparisons = [
  ["Acierto", "accuracy", rate], ["Beneficio neto", "profit_cents", money], ["ROI", "roi", rate],
  ["Selecciones", "selections", String], ["Caída máxima", "drawdown_cents", money],
] as const;
export function ComparisonCharts({strategies}: {strategies: Record<string, ShadowEconomics>}) {
  return <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
    {comparisons.map(([title, key, format]) => {
      const data = Object.keys(labels).filter(key => key in strategies).map(name => ({
        name: compact(name), n: strategies[name].settled, selections: strategies[name].selections,
        value: key === "selections" || strategies[name].settled ? strategies[name][key] : null,
      }));
      return <section key={key} className={panel}>
        <h3 className="font-medium">{title}</h3>
        <div className="mt-2 h-48"><ResponsiveContainer>
          <BarChart data={data} margin={{top: 10, right: 4, bottom: 3, left: 0}}>
            <XAxis dataKey="name" tick={tick} interval={0} angle={-30} textAnchor="end" height={42}/>
            <YAxis tick={tick} width={66} tickFormatter={format}/>
            <ReferenceLine y={0} stroke="#64748b"/>
            <Tooltip contentStyle={tooltip} formatter={(value: number, _, item) =>
              [format(value), `${title} · ${item.payload.n} de ${item.payload.selections} liquidadas`]}/>
            <Bar dataKey="value" isAnimationActive={false}>
              {data.map(row => <Cell key={row.name} fill={row.value != null && row.value < 0 ? "#f87171" : "#a78bfa"}/>)}
            </Bar>
          </BarChart>
        </ResponsiveContainer></div>
      </section>;
    })}
  </div>;
}

const band = (low: number, high: number) => low === 0 ? "Menos del 50 %" : `${low * 100}–${high * 100} %`;
// Mismo umbral que `anomaly.MIN_SAMPLE_FOR_CONTRADICTION_EVIDENCE` (backend,
// derivado del error estandar de una proporcion binomial -- ver docstring
// alli): una banda extrema (>=90%) con una muestra por debajo de esto puede
// mostrar un 100%/0% de acierto observado por pura casualidad de muestra
// chica, no porque el modelo este bien calibrado ahi. Incidencia
// 2026-12-01 (partido 30243): exactamente el tipo de banda que, sin este
// aviso, parecia "perfecta" con muy pocos resultados liquidados detras.
const MIN_SAMPLE_FOR_RELIABLE_EXTREME_BAND = 7;
const isThinExtremeBand = (row: {high: number; n: number}) => row.high >= 0.9 && row.n > 0 && row.n < MIN_SAMPLE_FOR_RELIABLE_EXTREME_BAND;
export function Reliability({calibration, stats}: {calibration: Calibration; stats: ShadowEconomics & {coverage: number | null}}) {
  const {bins, n, date_blocks} = calibration;
  return <div className="space-y-4">
    <section className={panel}>
      <h2 className="font-semibold">Calibración de las selecciones liquidadas</h2>
      <dl className="my-3 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[["Prob. media estimada", rate(stats.mean_probability)], ["Acierto observado", rate(stats.accuracy)],
          ["Brier Score", number(calibration.brier)], ["Log Loss", number(calibration.log_loss)],
          ["Error de calibración (ECE)", rate(calibration.ece)], ["Muestra", n],
          ["Días con resultados", date_blocks], ["Cobertura", rate(stats.coverage)]].map(([label, value]) =>
          <div key={label} className="rounded-lg border border-surface-border p-3"><dt className="text-xs text-slate-400">{label}</dt>
            <dd className="mt-1 text-lg font-semibold tabular-nums">{value}</dd></div>)}
      </dl>
      {!n ? <p className="text-sm text-slate-400">Sin resultados liquidados para evaluar la calibración.</p> :
        date_blocks < 5 ? <p className="text-sm text-amber-300">Muestra limitada. Los resultados abarcan menos de cinco días.</p> : null}
    </section>
    {!!n && <div className="grid gap-4 lg:grid-cols-2">
      <section className={panel}>
        <h3 className="mb-2 font-semibold">Fiabilidad</h3>
        <CalibrationChart buckets={bins.map(row => ({range: band(row.low, row.high), n: row.n,
          predicted_probability_mean: row.mean ?? undefined, empirical_frequency: row.frequency ?? undefined}))}/>
      </section>
      <section className={panel}>
        <h3 className="mb-2 font-semibold">Distribución de probabilidades</h3>
        <div className="h-56"><ResponsiveContainer>
          <BarChart data={bins.map(row => ({...row, band: band(row.low, row.high)}))}>
            <XAxis dataKey="band" tick={tick} interval={0} angle={-30} textAnchor="end" height={62}/>
            <YAxis allowDecimals={false} tick={tick} width={38}/>
            <Tooltip contentStyle={tooltip}/><Bar dataKey="n" name="Liquidadas" fill="#a78bfa" isAnimationActive={false}/>
          </BarChart>
        </ResponsiveContainer></div>
      </section>
    </div>}
    <section className={panel + " overflow-x-auto"}>
      <h3 className="mb-1 font-semibold">Bandas de probabilidad</h3>
      <p className="mb-2 text-xs text-slate-400">Cada banda incluye su límite inferior. El 100 % pertenece a la última banda.
        {" "}Una banda extrema (≥90 %) con menos de {MIN_SAMPLE_FOR_RELIABLE_EXTREME_BAND} liquidadas se marca: su acierto observado puede ser pura casualidad de muestra chica, no calibración real.</p>
      <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
        <thead><tr>{["Banda", "Liquidadas", "Aciertos", "Prob. estimada", "Acierto observado"].map(label =>
          <th scope="col" key={label} className="p-2">{label}</th>)}</tr></thead>
        <tbody className="divide-y divide-surface-border">{bins.map(row => <tr key={row.low}
          className={"[&>td]:p-2" + (isThinExtremeBand(row) ? " bg-amber-500/10" : "")}>
          <td>{band(row.low, row.high)}</td><td>{row.n}</td><td>{row.wins}</td><td>{rate(row.mean)}</td>
          <td>{rate(row.frequency)}{isThinExtremeBand(row) &&
            <span className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 text-xs text-amber-300" title={`Solo ${row.n} liquidadas en una banda extrema -- evidencia insuficiente para confiar en este ${Math.round((row.frequency ?? 0) * 100)} %`}>
              muestra insuficiente
            </span>}</td>
        </tr>)}</tbody>
      </ResponsiveTable>
    </section>
  </div>;
}
