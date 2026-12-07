import {SettlementDetailsText} from "@/components/LabSettlement";
import CapitalAllocation from "@/components/CapitalAllocation";
import MobileFilters from "@/components/MobileFilters";
import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import TeamLogo from "@/components/TeamLogo";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {input, money, outcomes, panel, params, rate, route, tone, url, type CapitalHistoryPage, type Search} from "./dashboard";

const sorting = {
  kickoff: "Fecha del partido", decision_at: "Fecha de la decisión", probability: "Probabilidad", price: "Cuota",
  stake_cents: "Importe virtual", profit_cents: "Beneficio o pérdida",
};
const columns = ["Partido y mercado", "Importe", "Estado", "Neto", "Capital"];

export default function History({page, search}: {page: CapitalHistoryPage; search: Search}) {
  const {history_search, history_status, history_sort, history_direction, history_size, history_page,
    history_batch, ...base} = search;
  const pages = Math.max(1, Math.ceil(page.total / page.page_size));
  const batches = new Map<string,typeof page.rows>();
  for (const row of page.rows) {
    if (!row.batch_id || (row.batch_size ?? 0)<2) continue;
    const batch = batches.get(row.batch_id) ?? [];
    batch.push(row);
    batches.set(row.batch_id,batch);
  }
  return <section className="lab-panel capital-history" id="historial" aria-labelledby="capital-history-title">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border">
      <div>
        <h2 className="!border-0" id="capital-history-title">Historial de operaciones</h2>
        <p className="hidden">Todos los partidos de la estrategia y el método seleccionados.</p>
      </div>
      <a className={input + " mr-2 inline-flex items-center"} href={`${route}/export?${params(search)}`}>Descargar CSV</a>
    </div>
    <details className="capital-history-filter" open={Boolean(history_search || history_status || history_sort || history_direction || history_size)}>
    <summary className="cursor-pointer text-sm text-violet-200">Buscar, filtrar u ordenar historial completo</summary>
    <MobileFilters label="Filtros del historial"><form action={route} className="mt-2 flex flex-wrap items-end gap-2">
      {[...params(base)].map(([key, value]) => <input key={key} type="hidden" name={key} value={value}/>)}
      <label className="min-w-44 flex-1 text-xs text-slate-400">Equipo o partido
        <input type="search" name="history_search" defaultValue={history_search} maxLength={120} placeholder="Buscar equipo…"
          className={`mt-1 block w-full ${input}`}/>
      </label>
      <label className="text-xs text-slate-400">Estado
        <select name="history_status" defaultValue={history_status ?? ""} className={`mt-1 block ${input}`}>
          <option value="">Todas las operaciones</option><option value="won">Aciertos</option><option value="lost">Fallos</option>
          <option value="pending">Pendientes</option><option value="void">Anuladas</option>
          <option value="abstained">Abstenciones de capital</option>
        </select>
      </label>
      <label className="text-xs text-slate-400">Ordenar por
        <select name="history_sort" defaultValue={history_sort ?? "kickoff"} className={`mt-1 block ${input}`}>
          {Object.entries(sorting).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-400">Orden
        <select name="history_direction" defaultValue={history_direction ?? "desc"} className={`mt-1 block ${input}`}>
          <option value="desc">Descendente</option><option value="asc">Ascendente</option>
        </select>
      </label>
      <label className="text-xs text-slate-400">Por página
        <select name="history_size" defaultValue={history_size ?? "25"} className={`mt-1 block ${input}`}>
          {[25, 50, 100].map(size => <option key={size}>{size}</option>)}
        </select>
      </label>
      <button className={input + " border-accent/60 bg-accent/15"}>Aplicar al historial</button>
    </form></MobileFilters>
    </details>
    {history_batch && <p className="px-4 py-2 text-sm text-slate-300">
      Mostrando solo el lote seleccionado ({page.total} operaciones).{" "}
      <Link className="text-violet-300 underline" href={url({...search, history_batch: undefined})} scroll={false}>
        Volver al historial paginado
      </Link>
    </p>}
    {!!batches.size && <div className="space-y-2 px-4 py-2">
      <h3 className="text-sm font-semibold">{history_batch ? "Lote" : "Lotes simultáneos de esta página"}</h3>
      {[...batches].map(([id,rows])=><details key={id} className="rounded border border-surface-border p-2 text-sm" open={!!history_batch}>
        <summary className="cursor-pointer">{formatMatchDateTime(rows[0].decision_at)} · {rows[0].batch_size} selecciones en el lote
          {" · "}banca {money(rows[0].capital_before_cents)} · efectivo disponible {money(rows[0].capital_available_before_cents)}</summary>
        {!history_batch && rows.length < (rows[0].batch_size ?? 0) && <p className="mt-1 text-xs text-slate-400">
          {rows.length} de {rows[0].batch_size} operaciones de este lote en esta página.{" "}
          <Link className="text-violet-300 underline" href={url({...search, history_batch: id, history_page: undefined})} scroll={false}>
            Ver el lote completo
          </Link>
        </p>}
        <ul className="mt-2 space-y-2">{rows.map(row=><li key={row.match_id}>
          <Link className="text-violet-300 underline" href={`/matches/${row.match_id}`}>{row.match}</Link>
          {" · "}{row.market ? MARKET_DISPLAY_NAMES[row.market] ?? row.market : "—"} · {rate(row.probability)} · {row.price?.toFixed(2) ?? "—"}
          {" · "}{money(row.stake_cents)} asignados{row.allocation ? ` de ${money(row.allocation.requested_cents)} solicitados` : ""}
          {row.allocation && <CapitalAllocation allocation={row.allocation}/>}
        </li>)}</ul>
      </details>)}
    </div>}
    {page.rows.length ? <div className="lab-history-preview"
      tabIndex={0} role="region" aria-label="Tabla de operaciones con desplazamiento">
      <ResponsiveTable mode="cards" primary="0,1,4,5" className="min-w-[420px]">
        <thead><tr>{columns.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{page.rows.map((row,index)=>{
          const outcome=outcomes[row.status]??[row.status,"text-slate-400"];
          return <ResponsiveRow key={`${row.match_id}-${row.market}-${index}`}>
            <td><Link className="lab-match font-medium hover:text-accent" href={`/matches/${row.match_id}`}>
              {!!row.teams?.length && <span className="lab-crests">{row.teams.filter(t=>t.logo_url).map((t,i)=><TeamLogo key={i} name={t.name} logoUrl={t.logo_url} size="sm"/>)}</span>}
              {row.match}</Link>
              <details className="mt-1 text-slate-300"><summary className="cursor-pointer text-xs">{row.market ? MARKET_DISPLAY_NAMES[row.market]??row.market : "Sin mercado"}</summary>
                <p>{row.competition} · {formatMatchDateTime(row.kickoff)}</p>
                <SettlementDetailsText ticket={row}/>
                <p>Prob. {rate(row.probability)} · Cuota {row.price?.toFixed(2)??"—"} · {row.bookmaker??"—"}</p>
                <p>Banca al decidir {money(row.capital_before_cents)} · Efectivo disponible {money(row.capital_available_before_cents)} · Posterior {money(row.capital_after_cents)}</p>
                {row.settled_at && <p>Liquidación {row.settlement_clock==="estimated" ? "estimada" : "registrada"} · {formatMatchDateTime(row.settled_at)}</p>}
                {row.allocation && <CapitalAllocation allocation={row.allocation}/>}
                {row.adaptive ? <>
                  {row.adaptive.sizing_revision && row.adaptive.sizing_revision !== "legacy" && <>
                    <p>{row.adaptive.sizing_revision} · Patrimonio × Kelly fraccionado con tope × freno ÷ correlación</p>
                    <p>Kelly robusto {rate(row.adaptive.kelly)} · Teórico sin tope {money(row.adaptive.theoretical_uncapped_cents)} · Tope individual {money(row.adaptive.individual_cap_cents)}</p>
                    <p>Drawdown actual {rate(row.adaptive.drawdown)} · Histórico {rate(row.adaptive.historical_drawdown)} · Deterioro {rate(row.adaptive.deterioration)}</p>
                    <p>Ajuste de riesgo {rate(row.adaptive.risk_drag)} · Incertidumbre {rate(row.adaptive.uncertainty_drag)} · Freno {rate(row.adaptive.throttle)} · Correlación ÷{row.adaptive.correlation_penalty?.toFixed(3)}</p>
                    <p>Solicitado {row.adaptive.pre_proration_cents?.toFixed(3)} céntimos · Presupuesto {money(row.adaptive.batch_budget_cents)} · Prorrateo {rate(row.adaptive.proration_factor)} · Factor final {rate(row.adaptive.final_scale)}</p>
                    <p>Antes de redondear {row.adaptive.pre_round_cents?.toFixed(3)} céntimos · Asignado {money(row.stake_cents)} por redondeo hacia abajo</p>
                  </>}
                  {row.reason && <p>{row.reason.replaceAll("_", " ")}</p>}

                  <p>CAI v{row.adaptive.version ?? 1} {row.adaptive.profile} · {rate(row.adaptive.fraction)} de exposición · {money(row.stake_cents)}</p>
                  <p>Probabilidad de la estrategia {rate(row.adaptive.p_prediction)} · adaptada {rate(row.adaptive.p_adapted)} · robusta {rate(row.adaptive.p_robust)}</p>
                  <p>Amplitud de incertidumbre {rate(row.adaptive.uncertainty_width)} · lote de {row.adaptive.batch_size}</p>
                  <p>Muestra previa {row.adaptive.history.n} · acierto {rate(row.adaptive.history.accuracy)} · ROI {rate(row.adaptive.history.roi)}</p>
                  <p>Disponible {money(row.adaptive.available_cents)} · comprometido {money(row.adaptive.committed_cents)} · colchón {money(row.adaptive.cash_buffer_cents)}</p>
                  {row.adaptive.version === 2 && <p>Banca del lote {money(row.adaptive.equity_cents)} · Neto realizado {money(row.adaptive.realized_net_cents)}
                    {" · "}Reserva efectiva {money(row.adaptive.effective_reserve_cents)} · Efectivo asignable {money(row.adaptive.spendable_cents)}</p>}
                  <ul>{Object.entries(row.adaptive.recent).map(([window,p])=><li key={window}>Últimas {window} · {p.n} liquidadas · {rate(p.accuracy)} de acierto · ROI {rate(p.roi)}</li>)}</ul>
                </> : row.reason && <p>{row.reason}</p>}
              </details></td>
            <td>{money(row.stake_cents)}</td><td className={outcome[1]}>{outcome[0]}</td>
            <td className={tone(row.profit_cents)}>{money(row.profit_cents)}</td><td>{money(row.capital_after_cents)}</td>
          </ResponsiveRow>;
        })}</tbody>
      </ResponsiveTable>
    </div> : <p className="p-5 text-sm text-slate-400">No hay operaciones para estos filtros del historial.</p>}
    <div className="mt-auto flex flex-wrap items-center justify-between gap-2 px-3 py-3 text-xs text-slate-300">
      <p>Mostrando {page.total ? (page.page - 1) * page.page_size + 1 : 0}–{Math.min(page.page * page.page_size, page.total)} de {page.total} operaciones.</p>
      <nav className="flex items-center gap-2" aria-label="Paginación del historial">
        {page.page > 1 ? <Link className={input + " inline-flex items-center"} href={url({...search, history_page: String(page.page - 1)})} scroll={false}>Anterior</Link> :
          <span className="px-2 text-slate-500" aria-disabled="true">Anterior</span>}
        <span>Página {page.page} de {pages}</span>
        {page.page < pages ? <Link className={input + " inline-flex items-center"} href={url({...search, history_page: String(page.page + 1)})} scroll={false}>Siguiente</Link> :
          <span className="px-2 text-slate-500" aria-disabled="true">Siguiente</span>}
      </nav>
    </div>
  </section>;
}
