import Link from "next/link";
import {
  ARENA_SORT_LABELS, BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, PERIOD_LABELS, STRATEGY_LABELS,
  money, rate, tone, url, type ArenaPage,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const field = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2 text-sm text-slate-100";

type Filters = {
  period: string; strategy?: string; band?: string; capital_method?: string; market_scope?: string;
  sort_by: string; order: string;
};

function FilterForm({filters, strategies, bands, methods, scopes}: {
  filters: Filters; strategies: string[]; bands: string[]; methods: string[]; scopes: string[];
}) {
  return <form method="get" className="lab-panel flex flex-wrap items-end gap-3 p-4">
    <input type="hidden" name="tab" value="arena"/>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Periodo
      <select className={field} name="period" defaultValue={filters.period}>
        {Object.entries(PERIOD_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Estrategia
      <select className={field} name="strategy" defaultValue={filters.strategy ?? ""}>
        <option value="">Todas</option>{strategies.map(s => <option key={s} value={s}>{STRATEGY_LABELS[s] ?? s}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Banda
      <select className={field} name="band" defaultValue={filters.band ?? ""}>
        <option value="">Todas</option>{bands.map(b => <option key={b} value={b}>{BAND_LABELS[b] ?? b}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Método de capital
      <select className={field} name="capital_method" defaultValue={filters.capital_method ?? ""}>
        <option value="">Todos</option>{methods.map(m => <option key={m} value={m}>{METHOD_LABELS[m] ?? m}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Cohorte
      <select className={field} name="market_scope" defaultValue={filters.market_scope ?? ""}>
        <option value="">Todas</option>{scopes.map(s => <option key={s} value={s}>{MARKET_SCOPE_LABELS[s] ?? s}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Ordenar por
      <select className={field} name="sort_by" defaultValue={filters.sort_by}>
        {Object.entries(ARENA_SORT_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </label>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Orden
      <select className={field} name="order" defaultValue={filters.order}>
        <option value="desc">Descendente</option><option value="asc">Ascendente</option>
      </select>
    </label>
    <button type="submit" className="min-h-9 rounded-md border border-accent/70 bg-accent/20 px-4 text-sm font-medium text-white hover:bg-accent/30">
      Filtrar
    </button>
  </form>;
}

export default function Arena({page, filters, strategies, bands, methods, scopes}: {
  page: ArenaPage | null; filters: Filters;
  strategies: string[]; bands: string[]; methods: string[]; scopes: string[];
}) {
  return <div className="space-y-4">
    <FilterForm filters={filters} strategies={strategies} bands={bands} methods={methods} scopes={scopes}/>
    {!page || !page.rows.length ? <section className={panel} role="status">
      Todavía no hay snapshots de la Arena para este filtro -- se recalculan periódicamente (job
      &ldquo;refresh-bot-arena&rdquo;) a partir de decisiones ya liquidadas. Sincroniza y activa el catálogo desde
      &ldquo;Constructor&rdquo; si acabas de desplegar.
    </section> : <section className={panel + " overflow-x-auto"}>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold">Clasificación -- {PERIOD_LABELS[page.period] ?? page.period}</h2>
        <span className="text-xs text-slate-500">Comparación directa: GET /bot-center/arena/compare?bot_ids=…</span>
      </div>
      <table className="w-full min-w-[920px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-400">
          <tr>
            <th className="pb-2 pr-3">Bot</th><th className="pb-2 pr-3">Estrategia · banda</th>
            <th className="pb-2 pr-3">Capital</th><th className="pb-2 pr-3">Cohorte</th>
            <th className="pb-2 pr-3">Muestra</th><th className="pb-2 pr-3">Beneficio</th>
            <th className="pb-2 pr-3">ROI</th><th className="pb-2 pr-3">% Acierto</th>
            <th className="pb-2 pr-3">Drawdown</th><th className="pb-2 pr-3">Estabilidad</th>
            <th className="pb-2 pr-3">Rent. ajustada</th><th className="pb-2">P(pérdida)</th>
          </tr>
        </thead>
        <tbody>{page.rows.map(row => <tr key={row.bot_id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3">{row.name}</td>
          <td className="py-2 pr-3">{STRATEGY_LABELS[row.strategy] ?? row.strategy} · {BAND_LABELS[row.band] ?? row.band}</td>
          <td className="py-2 pr-3">{METHOD_LABELS[row.capital_method] ?? row.capital_method}</td>
          <td className="py-2 pr-3">{MARKET_SCOPE_LABELS[row.market_scope] ?? row.market_scope}</td>
          <td className="py-2 pr-3">{row.settled_count}</td>
          <td className={`py-2 pr-3 ${tone(row.net_profit_cents)}`}>{money(row.net_profit_cents)}</td>
          <td className={`py-2 pr-3 ${tone(row.roi)}`}>{rate(row.roi)}</td>
          <td className="py-2 pr-3">{rate(row.hit_rate)}</td>
          <td className="py-2 pr-3">{row.max_drawdown_cents == null ? "—" : money(row.max_drawdown_cents)}</td>
          <td className="py-2 pr-3">{row.stability == null ? "—" : row.stability.toFixed(2)}</td>
          <td className="py-2 pr-3">{row.risk_adjusted_return == null ? "—" : row.risk_adjusted_return.toFixed(2)}</td>
          <td className="py-2">{rate(row.simulated_loss_probability)}</td>
        </tr>)}</tbody>
      </table>
      <nav className="mt-3 flex items-center justify-between text-sm text-slate-400" aria-label="Paginación de la Arena">
        <span>Página {page.page} de {Math.max(1, Math.ceil(page.total / page.page_size))} · {page.total} bots</span>
        <span className="flex gap-2">
          {page.page > 1 && <Link className="hover:text-accent" href={url("arena", {...filters, arena_page: String(page.page - 1)})}>Anterior</Link>}
          {page.page * page.page_size < page.total && <Link className="hover:text-accent" href={url("arena", {...filters, arena_page: String(page.page + 1)})}>Siguiente</Link>}
        </span>
      </nav>
    </section>}
  </div>;
}
