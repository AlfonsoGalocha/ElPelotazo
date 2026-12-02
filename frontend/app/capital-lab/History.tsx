import Link from "next/link";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {input, money, outcomes, panel, params, rate, route, tone, url, type CapitalHistoryPage, type Search} from "./dashboard";

const sorting = {
  kickoff: "Fecha del partido", decision_at: "Fecha de la decisión", probability: "Probabilidad", price: "Cuota",
  stake_cents: "Importe virtual", profit_cents: "Beneficio o pérdida",
};
const columns = ["Partido", "Competición", "Fecha y hora", "Mercado", "Prob.", "Cuota", "Casa", "Importe virtual",
  "Estado", "Beneficio/pérdida", "Capital antes", "Capital después", "Motivo"];

export default function History({page, search}: {page: CapitalHistoryPage; search: Search}) {
  const {history_search, history_status, history_sort, history_direction, history_size, history_page, ...base} = search;
  const pages = Math.max(1, Math.ceil(page.total / page.page_size));
  return <section className={panel} aria-labelledby="capital-history-title">
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-lg font-semibold" id="capital-history-title">Historial de operaciones</h2>
        <p className="text-xs text-slate-400">Todos los partidos de la estrategia y el método seleccionados.</p>
      </div>
      <a className={input + " inline-flex items-center"} href={`${route}/export?${params(search)}`}>Descargar CSV</a>
    </div>
    <form action={route} className="mb-3 flex flex-wrap items-end gap-2">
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
    </form>
    {page.rows.length ? <div className="max-h-[min(530px,65dvh)] overflow-auto rounded-lg border border-surface-border"
      tabIndex={0} role="region" aria-label="Tabla de operaciones con desplazamiento">
      <table className="w-full min-w-[1150px] text-left text-xs">
        <thead className="sticky top-0 z-10 bg-surface-raised text-xs text-slate-300">
          <tr>{columns.map(label => <th key={label} scope="col" className="whitespace-nowrap px-2 py-3">{label}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-surface-border">{page.rows.map((row, index) => {
          const outcome = outcomes[row.status] ?? [row.status, "text-slate-400"];
          return <tr key={`${row.match_id}-${row.market}-${index}`} className="hover:bg-surface-raised/60 [&>td]:px-2 [&>td]:py-2.5">
            <td className="min-w-[155px]"><Link className="font-medium hover:text-accent" href={`/matches/${row.match_id}`}>{row.match}</Link></td>
            <td>{row.competition}</td><td className="min-w-[74px]">{formatMatchDateTime(row.kickoff)}</td>
            <td>{row.market ? (MARKET_DISPLAY_NAMES[row.market] ?? row.market) : "—"}</td>
            <td>{rate(row.probability)}</td><td>{row.price?.toFixed(2) ?? "—"}</td><td>{row.bookmaker ?? "—"}</td>
            <td>{money(row.stake_cents)}</td><td className={outcome[1]}>{outcome[0]}</td>
            <td className={tone(row.profit_cents)}>{money(row.profit_cents)}</td>
            <td>{money(row.capital_before_cents)}</td><td>{money(row.capital_after_cents)}</td>
            <td className="max-w-[160px] truncate" title={row.reason}>{row.reason}</td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className="rounded-lg border border-dashed border-surface-border p-6 text-sm text-slate-400">No hay operaciones para estos filtros del historial.</p>}
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-300">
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
