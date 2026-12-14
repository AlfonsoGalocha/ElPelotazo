import {SettlementDetailsText} from "@/components/LabSettlement";
import MobileFilters from "@/components/MobileFilters";
import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import TeamLogo from "@/components/TeamLogo";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {input, money, number, outcomes, panel, params, rate, route, tone, url, type HistoryPage, type Search} from "./dashboard";

const sorting = {kickoff: "Fecha del partido", capture: "Fecha del corte", probability: "Probabilidad",
  price: "Cuota", ev: "EV", profit_cents: "Beneficio o pérdida"};
const columns = ["Partido", "Competición", "Inicio", "Corte", "Mercado", "Prob.", "Cuota", "Casa", "EV", "Resultado", "Importe", "Neto"];

export default function History({page, search}: {page: HistoryPage; search: Search}) {
  const {history_search, history_outcome, history_sort, history_direction, history_size, history_page, ...base} = search;
  const pages = Math.max(1, Math.ceil(page.total / page.page_size));
  return <section className={panel} aria-labelledby="selection-history-title">
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-lg font-semibold" id="selection-history-title">Historial de selecciones</h2>
        <p className="text-xs text-slate-400">Los filtros de esta tabla se aplican al historial y al CSV.</p>
      </div>
      <a className={input + " inline-flex items-center"} href={`${route}/export?${params(search)}`}>Descargar CSV</a>
    </div>
    <MobileFilters label="Filtros del historial"><form action={route} className="mb-3 flex flex-wrap items-end gap-2">
      {[...params(base)].map(([key, value]) => <input key={key} type="hidden" name={key} value={value}/>)}
      <label className="min-w-44 flex-1 text-xs text-slate-400">Equipo o partido
        <input type="search" name="history_search" defaultValue={history_search} maxLength={120} placeholder="Buscar equipo…" className={`mt-1 block w-full ${input}`}/>
      </label>
      <label className="text-xs text-slate-400">Resultado
        <select name="history_outcome" defaultValue={history_outcome ?? ""} className={`mt-1 block ${input}`}>
          <option value="">Todas las selecciones</option><option value="won">Aciertos</option><option value="lost">Fallos</option>
          <option value="pending">Pendientes</option><option value="void">Anuladas</option>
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
    {search.history_market && <p className="mb-3 text-sm text-slate-300">
      {MARKET_DISPLAY_NAMES[search.history_market] ?? search.history_market} · <Link className="text-accent" href={url({...search, history_market: undefined, history_page: undefined})}>Quitar mercado del historial</Link>
    </p>}
    {page.rows.length ? <div className="max-h-[min(530px,65dvh)] overflow-auto rounded-lg border border-surface-border" tabIndex={0} role="region" aria-label="Tabla de selecciones con desplazamiento">
      <ResponsiveTable mode="cards" primary="0,1,3,5" className="w-full min-w-[1050px] text-left text-xs">
        <thead className="sticky top-0 z-10 bg-surface-raised text-xs text-slate-300">
          <tr>{columns.map(label => <th key={label} scope="col" className="whitespace-nowrap px-2 py-3">{label}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-surface-border">{page.rows.map(row => {
          const status = row.economic_outcome ?? row.outcome;
          const outcome = outcomes[status] ?? [status, "text-slate-400"];
          return <ResponsiveRow key={row.match_id} className="hover:bg-surface-raised/60 [&>td]:px-2 [&>td]:py-2.5">
            <td className="min-w-[155px]"><Link className="flex items-center gap-1 font-medium hover:text-accent" href={`/matches/${row.match_id}`}>
              {row.teams.filter(team => team.logo_url).map((team, index) => <TeamLogo key={index} name={team.name} logoUrl={team.logo_url} size="sm" className="!h-4 !w-4 shrink-0"/>)}
              {row.match}
            </Link></td>
            <td>{row.competition}</td><td className="min-w-[74px]">{formatMatchDateTime(row.kickoff)}</td><td className="min-w-[74px]">{formatMatchDateTime(row.capture)}</td>
            <td>{row.early_payout_evidence ? <details><summary className="cursor-pointer">{MARKET_DISPLAY_NAMES[row.market] ?? row.market}</summary>
              <SettlementDetailsText ticket={row}/></details> : MARKET_DISPLAY_NAMES[row.market] ?? row.market}</td><td>{rate(row.probability)}</td><td>{number(row.price, 2)}</td>
            <td>{row.bookmaker}</td><td>{rate(row.ev)}</td><td className={outcome[1]}>{outcome[0]}</td>
            <td>{money(row.stake_cents)}</td>
            <td className={tone(row.profit_cents)}>{money(row.profit_cents)}</td>
          </ResponsiveRow>;
        })}</tbody>
      </ResponsiveTable>
    </div> : <p className="rounded-lg border border-dashed border-surface-border p-6 text-sm text-slate-400">No hay selecciones para estos filtros del historial.</p>}
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-300">
      <p>Mostrando {page.total ? (page.page - 1) * page.page_size + 1 : 0}–{Math.min(page.page * page.page_size, page.total)} de {page.total} selecciones.</p>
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
