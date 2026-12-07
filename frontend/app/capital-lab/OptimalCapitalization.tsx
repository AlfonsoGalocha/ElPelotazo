"use client";
import {ResponsiveTable} from "@/components/ResponsiveTable";
import {useMemo, useState} from "react";
import {CartesianGrid, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {HYPOTHETICAL_ACCURACY_RATES, money, rate, tone, type OptimalCapitalizationAnalysis} from "./dashboard";

const DEGENERATE_LABELS: Record<string, string> = {
  muestra_vacia: "Sin selecciones liquidadas en este filtro -- no hay nada que optimizar.",
  sin_fallos_en_la_muestra: "Ningún fallo en la muestra: el óptimo matemático tiende al límite superior. No es una cifra realista, es un artefacto de no tener ningún resultado negativo todavía.",
  sin_aciertos_en_la_muestra: "Ningún acierto en la muestra: el óptimo matemático es no exponer nada.",
  sin_ventaja_matematica_en_la_muestra: "La muestra no muestra ventaja matemática: el óptimo es (casi) no exponer capital.",
  muestra_insuficiente: "Menos de 30 selecciones liquidadas: la fracción óptima calculada tiene una incertidumbre estadística alta y puede cambiar mucho con más datos.",
};

export default function OptimalCapitalization({data}: {data?: OptimalCapitalizationAnalysis}) {
  const [slider, setSlider] = useState<number | null>(null);
  const curve = useMemo(() => data?.curve ?? [], [data]);
  const fraction = data?.fraction ?? null;
  const exploredFraction = slider ?? fraction ?? 0;
  const exploredPoint = useMemo(() => {
    if (!curve.length) return null;
    let closest = curve[0];
    for (const point of curve) if (Math.abs(point.fraction - exploredFraction) < Math.abs(closest.fraction - exploredFraction)) closest = point;
    return closest;
  }, [curve, exploredFraction]);
  const zeroPoint = curve[0];
  const bestPoint = curve.length ? curve.reduce((best, point) => point.final_capital_cents > best.final_capital_cents ? point : best, curve[0]) : null;

  if (!data || data.n === 0) {
    return <section className="lab-panel"><div className="p-4 text-sm text-slate-400">
      Sin selecciones liquidadas para calcular la capitalización óptima con estos filtros.
    </div></section>;
  }

  const diffPoints = data.breakeven_fixed != null && data.breakeven_compound != null
    ? (data.breakeven_compound - data.breakeven_fixed) * 100 : null;

  return <div className="space-y-3">
    <section className="lab-panel">
      <h2>Capitalización Matemática Optimizada</h2>
      <p className="p-4 pb-0 text-xs text-amber-300">
        Óptimo histórico dentro de muestra -- calculado sobre {data.n} selecciones ya liquidadas. No es una predicción
        de rendimiento futuro: es la fracción que, mirando hacia atrás, habría maximizado el crecimiento compuesto.
      </p>
      {data.degenerate.length > 0 && <ul className="mx-4 mb-2 space-y-1 text-xs text-amber-300">
        {data.degenerate.map(flag => <li key={flag}>⚠ {DEGENERATE_LABELS[flag] ?? flag}</li>)}
      </ul>}
      <div className="grid grid-cols-2 gap-3 p-4 pt-2 sm:grid-cols-4">
        <div><dt className="text-xs text-slate-400">Fracción óptima retrospectiva</dt>
          <dd className="mt-1 text-lg font-semibold">{rate(fraction)}</dd></div>
        <div><dt className="text-xs text-slate-400">Tasa histórica de liquidaciones ganadas</dt>
          <dd className="mt-1 text-lg font-semibold">{rate(data.p_hat)} <span className="text-xs text-slate-400">(n={data.n})</span></dd></div>
        <div><dt className="text-xs text-slate-400">Umbral convencional (1/cuota)</dt>
          <dd className="mt-1 text-lg font-semibold">{rate(data.breakeven_fixed)}</dd></div>
        <div><dt className="text-xs text-slate-400">Umbral de crecimiento compuesto</dt>
          <dd className="mt-1 text-lg font-semibold">{rate(data.breakeven_compound)}
            {diffPoints != null && <span className={`ml-2 text-xs ${tone(diffPoints)}`}>({diffPoints > 0 ? "+" : ""}{diffPoints.toFixed(1)} pp)</span>}
          </dd></div>
      </div>
      <p className="px-4 pb-4 text-xs text-slate-400">
        El umbral de crecimiento compuesto asume resultados independientes con la probabilidad histórica, usando la
        media en espacio logarítmico de las cuotas realmente observadas -- nunca la cuota media directamente.
      </p>
    </section>

    <section className="lab-panel">
      <h2>Curva matemática de capitalización</h2>
      <div className="space-y-2 p-4">
        <p className="text-xs text-slate-400">Capital final retrospectivo según el porcentaje de capitalización. Resultados históricos conocidos -- su máximo no es una predicción.</p>
        {curve.length ? <>
          <div className="h-[260px] w-full" role="img" aria-label="Curva de capitalización matemática">
            <ResponsiveContainer>
              <LineChart data={curve} margin={{top: 8, right: 12, left: 2, bottom: 4}}>
                <CartesianGrid vertical={false} stroke="#3b3554" strokeDasharray="3 4"/>
                <XAxis dataKey="fraction" tickFormatter={v => `${(v * 100).toFixed(0)}%`} tick={{fill: "#aaa2c3", fontSize: 10}}/>
                <YAxis width={70} tickFormatter={v => money(v)} tick={{fill: "#aaa2c3", fontSize: 10}}/>
                <ReferenceLine y={zeroPoint?.final_capital_cents ?? 0} stroke="#a098b5" strokeDasharray="4 4"/>
                {bestPoint && <ReferenceDot x={bestPoint.fraction} y={bestPoint.final_capital_cents} r={5} fill="#34d399" stroke="none"/>}
                {exploredPoint && <ReferenceDot x={exploredPoint.fraction} y={exploredPoint.final_capital_cents} r={5} fill="#f59e0b" stroke="none"/>}
                <Tooltip contentStyle={{background: "#121827", border: "1px solid #293449"}}
                  formatter={(value: number) => money(value)} labelFormatter={(v: number) => `${(v * 100).toFixed(1)} %`}/>
                <Line dataKey="final_capital_cents" type="monotone" stroke="#b48bff" strokeWidth={2} dot={false} isAnimationActive={false}/>
              </LineChart>
            </ResponsiveContainer>
          </div>
          <label className="grid gap-1 text-xs text-slate-300">
            Explorar manualmente un porcentaje distinto ({(exploredFraction * 100).toFixed(1)} %)
            <input type="range" min={0} max={curve[curve.length - 1].fraction} step={0.001}
              value={exploredFraction} onChange={e => setSlider(Number(e.target.value))}
              className="w-full accent-accent"/>
          </label>
          {exploredPoint && <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
            <div><dt className="text-xs text-slate-400">Capital final en este punto</dt><dd className="font-semibold">{money(exploredPoint.final_capital_cents)}</dd></div>
            <div><dt className="text-xs text-slate-400">Beneficio virtual</dt>
              <dd className={`font-semibold ${tone(exploredPoint.final_capital_cents - (zeroPoint?.final_capital_cents ?? 0))}`}>
                {money(exploredPoint.final_capital_cents - (zeroPoint?.final_capital_cents ?? 0))}</dd></div>
            <div><dt className="text-xs text-slate-400">Zona</dt>
              <dd className="font-semibold">{exploredPoint.final_capital_cents >= (zeroPoint?.final_capital_cents ?? 0) ? "Crecimiento positivo" : "Crecimiento negativo"}</dd></div>
          </div>}
        </> : <p className="rounded-lg border border-surface-border p-6 text-sm text-slate-400">Sin datos suficientes para la curva.</p>}
      </div>
    </section>

    <section className="lab-panel overflow-x-auto">
      <h2>Análisis de sensibilidad</h2>
      <p className="p-4 pb-2 text-xs text-slate-400">
        Simulaciones teóricas (2.000 trayectorias cada una) con la fracción ya fijada arriba, bajo porcentajes de
        acierto hipotéticos distintos del histórico ({rate(data.p_hat)}). Nunca una medición -- siempre una pregunta
        del tipo &ldquo;qué pasaría si&rdquo;.
      </p>
      <ResponsiveTable className="w-full min-w-[760px] whitespace-nowrap text-left text-sm">
        <thead><tr>{["Acierto hipotético", "Capital final (mediana)", "Beneficio", "Crecimiento", "Caída máxima",
          "Capital mínimo", "Racha máx. de fallos", "Volumen"].map(label =>
          <th key={label} className="px-2 py-2 text-xs text-slate-400">{label}</th>)}</tr></thead>
        <tbody className="divide-y divide-surface-border">
          {HYPOTHETICAL_ACCURACY_RATES.map(p => {
            const row = data.sensitivity[String(p)];
            if (!row) return null;
            return <tr key={p} className="[&>td]:px-2 [&>td]:py-2">
              <td className="font-medium">{rate(p)}</td>
              <td>{money(row.median_final_capital_cents)}</td>
              <td className={tone(row.median_profit_cents)}>{money(row.median_profit_cents)}</td>
              <td className={tone(row.median_growth_pct)}>{rate(row.median_growth_pct)}</td>
              <td>{money(row.median_max_drawdown_cents)}</td>
              <td>{money(row.median_min_capital_cents)}</td>
              <td>{row.median_worst_losing_streak}</td>
              <td>{money(row.median_volume_cents)}</td>
            </tr>;
          })}
        </tbody>
      </ResponsiveTable>
    </section>
  </div>;
}
