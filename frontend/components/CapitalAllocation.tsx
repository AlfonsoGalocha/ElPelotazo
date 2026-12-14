import {money} from "../app/bot-center/dashboard";

export type AllocationAudit = {
  method:string; rule?:string; version?:string; equity_cents:number; available_cents:number;
  committed_cents:number; reserve_cents?:number; batch_size?:number; budget_cents?:number;
  requested_cents?:number; assigned_cents?:number; constraints?:string[];
  sizing_revision?:string; reference_cents?:number; minimum_cents?:number; capped_cents?:number;
  proration_factor?:number; params?:Record<string, unknown>;
  sizing_trace?: {sample?:number; confidence?:{score:number; gates:string[]};
    effective_probability?:number|null; full_kelly?:number; drawdown_factor?:number; theoretical_cents?:number};
  // Metodo "6 %" (`six_percent.SizingResult.audit()`, nunca el reparto por
  // lote de `resolve_batch` -- es un presupuesto diario conjunto, no una
  // puja individual con tope por partido).
  bankroll_reference_cents?:number; n_today?:number; daily_cap_cents?:number;
  stake_theoretical_cents?:number; committed_before_cents?:number; stake_cents?:number; reason?:string;
};

const rate = (n: number) => new Intl.NumberFormat("es-ES", {style:"percent", maximumFractionDigits:4}).format(n);
const formula: Record<string, string> = {
  fixed: "Importe fijo configurado",
  percent: "Efectivo libre × fracción, redondeado hacia abajo",
  optimal_fraction: "Efectivo libre × fracción optimizada, redondeado hacia abajo",
  reserve: "Importe base con reserva fuera del efectivo libre",
  reinvestment: "Importe base durante la fase inicial. Después, el menor entre el importe base y la fracción del neto realizado positivo.",
  kelly: "Patrimonio × Kelly efectivo × fracción configurada × factor de drawdown",
  six_percent: "min(6 %, 40 % / N de la jornada) × banca de referencia, con tope diario del 40 % y suelo del 2 %",
};

export default function CapitalAllocation({allocation}: {allocation: AllocationAudit}) {
  if (allocation.method === "six_percent" && allocation.n_today != null) {
    return <details className="text-xs text-slate-400">
      <summary>Distribución de capital</summary>
      <p>{allocation.method} · {formula.six_percent}</p>
      <p>Banca de referencia {money(allocation.bankroll_reference_cents)}</p>
      <p>N de la jornada {allocation.n_today} · Importe teórico {money(allocation.stake_theoretical_cents)}</p>
      <p>Tope diario {money(allocation.daily_cap_cents)} · Comprometido antes {money(allocation.committed_before_cents)}</p>
      <p>Importe asignado {money(allocation.stake_cents)} · Motivo {allocation.reason?.replaceAll("_", " ")}</p>
    </details>;
  }
  return <details className="text-xs text-slate-400">
    <summary>Distribución de capital</summary>
    <p>{allocation.method} · {allocation.rule?.replaceAll("_"," ")} · {allocation.version}</p>
    {allocation.sizing_revision && <p>{allocation.sizing_revision} · {formula[allocation.method]}</p>}
    {allocation.params && typeof allocation.params.fraction === "number" && <p>Fracción {rate(allocation.params.fraction)}</p>}
    {allocation.reference_cents != null && <p>Capital de referencia {money(allocation.reference_cents)}</p>}
    {allocation.sizing_trace?.sample != null && <p>Muestra {allocation.sizing_trace.sample} · Confianza {allocation.sizing_trace.confidence ? rate(allocation.sizing_trace.confidence.score) : "—"}</p>}
    {allocation.sizing_trace?.effective_probability != null && <p>Probabilidad efectiva {rate(allocation.sizing_trace.effective_probability)}</p>}
    {allocation.sizing_trace?.theoretical_cents != null && <p>Kelly completo {rate(allocation.sizing_trace.full_kelly ?? 0)} · Factor de drawdown {rate(allocation.sizing_trace.drawdown_factor ?? 0)} · Teórico {allocation.sizing_trace.theoretical_cents.toFixed(3)} céntimos</p>}
    {allocation.sizing_trace?.confidence?.gates.map(gate => <p key={gate}>{gate.replaceAll("_", " ")}</p>)}
    <p>Patrimonio {money(allocation.equity_cents)} · Efectivo libre {money(allocation.available_cents)}</p>
    <p>Comprometido {money(allocation.committed_cents)} · Reserva {money(allocation.reserve_cents)}</p>
    <p>{allocation.batch_size} selecciones en el lote · Presupuesto {money(allocation.budget_cents)}</p>
    <p>Solicitado {money(allocation.requested_cents)} · Asignado {money(allocation.assigned_cents)}</p>
    {allocation.proration_factor != null && <p>Tras límites individuales {money(allocation.capped_cents)} · Factor de reparto {rate(allocation.proration_factor)} · Mínimo {money(allocation.minimum_cents)}</p>}
    {allocation.constraints?.map(item=><p key={item}>{item}</p>)}
  </details>;
}
