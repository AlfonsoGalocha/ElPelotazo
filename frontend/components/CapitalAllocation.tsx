import {money} from "../app/bot-center/dashboard";

export type AllocationAudit = {
  method:string; rule:string; version:string; equity_cents:number; available_cents:number;
  committed_cents:number; reserve_cents:number; batch_size:number; budget_cents:number;
  requested_cents:number; assigned_cents:number; constraints:string[];
};

export default function CapitalAllocation({allocation}: {allocation: AllocationAudit}) {
  return <details className="text-xs text-slate-400">
    <summary>Distribución de capital</summary>
    <p>{allocation.method} · {allocation.rule.replaceAll("_"," ")} · {allocation.version}</p>
    <p>Patrimonio {money(allocation.equity_cents)} · Efectivo libre {money(allocation.available_cents)}</p>
    <p>Comprometido {money(allocation.committed_cents)} · Reserva {money(allocation.reserve_cents)}</p>
    <p>{allocation.batch_size} selecciones en el lote · Presupuesto {money(allocation.budget_cents)}</p>
    <p>Solicitado {money(allocation.requested_cents)} · Asignado {money(allocation.assigned_cents)}</p>
    {allocation.constraints.map(item=><p key={item}>{item}</p>)}
  </details>;
}
