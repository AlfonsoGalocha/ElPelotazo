// Minigrafico de evolucion del capital (seccion 2/5 del rediseno): no existe
// ningun sparkline en el repo (CapitalCurve.tsx es un grafico grande con ejes
// y tooltip de recharts) -- SVG inline minimo, sin libreria, a proposito.
export default function Sparkline({points, width = 96, height = 28}: {
  points: {equity_cents: number}[]; width?: number; height?: number;
}) {
  if (points.length < 2) return <span className="text-xs text-slate-500">Sin datos suficientes</span>;
  const values = points.map(p => p.equity_cents);
  const min = Math.min(...values), max = Math.max(...values);
  const span = max - min || 1;
  const step = width / (points.length - 1);
  const coords = values.map((v, i) => [i * step, height - ((v - min) / span) * height] as const);
  const path = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const up = values[values.length - 1] >= values[0];
  const [lastX, lastY] = coords[coords.length - 1];
  return <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img"
    aria-label={up ? "Capital en subida en el periodo" : "Capital en bajada en el periodo"}>
    <path d={path} fill="none" stroke={up ? "#34d399" : "#f87171"} strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round"/>
    <circle cx={lastX} cy={lastY} r={2.2} fill={up ? "#34d399" : "#f87171"}/>
  </svg>;
}
