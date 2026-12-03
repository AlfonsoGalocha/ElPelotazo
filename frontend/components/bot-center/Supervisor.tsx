import Link from "next/link";
import {
  BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, STRATEGY_LABELS, SUPERVISOR_STATES, SUPERVISOR_STATE_LABELS,
  SUPERVISOR_STATE_TONE, money, rate, url, type SupervisorPage,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const field = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2 text-sm text-slate-100";

type Filters = {state?: string; strategy?: string; band?: string; capital_method?: string};

function FilterForm({filters, strategies, bands, methods}: {
  filters: Filters; strategies: string[]; bands: string[]; methods: string[];
}) {
  return <form method="get" className="lab-panel flex flex-wrap items-end gap-3 p-4">
    <input type="hidden" name="tab" value="supervisor"/>
    <label className="flex flex-col gap-1 text-xs text-slate-300">Estado
      <select className={field} name="state" defaultValue={filters.state ?? ""}>
        <option value="">Todos</option>
        {SUPERVISOR_STATES.map(s => <option key={s} value={s}>{SUPERVISOR_STATE_LABELS[s]}</option>)}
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
    <button type="submit" className="min-h-9 rounded-md border border-accent/70 bg-accent/20 px-4 text-sm font-medium text-white hover:bg-accent/30">
      Filtrar
    </button>
  </form>;
}

export default function Supervisor({page, filters, strategies, bands, methods}: {
  page: SupervisorPage | null; filters: Filters; strategies: string[]; bands: string[]; methods: string[];
}) {
  return <div className="space-y-4">
    <FilterForm filters={filters} strategies={strategies} bands={bands} methods={methods}/>
    {!page || !page.rows.length ? <section className={panel} role="status">
      Todavía no hay evaluaciones del Supervisor para este filtro -- se recalculan periódicamente (job
      &ldquo;run-bot-supervisor&rdquo;) a partir de decisiones ya liquidadas. Nunca clasifica un bot sin tamaño de
      muestra: &ldquo;experimental&rdquo; es el punto de partida honesto.
    </section> : <section className={panel + " overflow-x-auto"}>
      <h2 className="mb-3 text-base font-semibold">Clasificación del Supervisor</h2>
      <table className="w-full min-w-[980px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-400">
          <tr>
            <th className="pb-2 pr-3">Bot</th><th className="pb-2 pr-3">Estrategia · banda</th>
            <th className="pb-2 pr-3">Capital</th><th className="pb-2 pr-3">Estado</th>
            <th className="pb-2 pr-3">Muestra (n)</th><th className="pb-2 pr-3">z (dentro)</th>
            <th className="pb-2 pr-3">z (fuera de muestra)</th><th className="pb-2 pr-3">ROI</th>
            <th className="pb-2 pr-3">Drawdown</th><th className="pb-2 pr-3">Grupo correlacionado</th>
            <th className="pb-2">Señales</th>
          </tr>
        </thead>
        <tbody>{page.rows.map(row => <tr key={row.bot_id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3">{row.name}</td>
          <td className="py-2 pr-3">{STRATEGY_LABELS[row.strategy] ?? row.strategy} · {BAND_LABELS[row.band] ?? row.band}</td>
          <td className="py-2 pr-3">{METHOD_LABELS[row.capital_method] ?? row.capital_method}</td>
          <td className={`py-2 pr-3 font-medium ${SUPERVISOR_STATE_TONE[row.state] ?? ""}`}>
            {SUPERVISOR_STATE_LABELS[row.state] ?? row.state}
          </td>
          <td className="py-2 pr-3">{row.n ?? "—"}</td>
          <td className="py-2 pr-3">{row.z_full == null ? "—" : row.z_full.toFixed(2)}</td>
          <td className="py-2 pr-3">{row.z_out_of_sample == null ? "—" : row.z_out_of_sample.toFixed(2)}</td>
          <td className="py-2 pr-3">{rate(row.roi)}</td>
          <td className="py-2 pr-3">{row.max_drawdown_cents == null ? "—" : money(row.max_drawdown_cents)}</td>
          <td className="py-2 pr-3">{row.correlated_group_size ?? 0}
            {(row.correlated_group_size ?? 0) > 0 && <span className="text-xs text-slate-500"> (+{row.correlation_adjustment?.toFixed(2)} al umbral)</span>}
          </td>
          <td className="py-2 text-xs text-slate-400">
            {row.isolated_dependency && <span className="mr-2 text-amber-300">Depende de 1 resultado</span>}
            {row.deteriorating && <span className="mr-2 text-red-400">Deterioro reciente</span>}
            {row.brier != null && row.brier_baseline != null && row.brier > row.brier_baseline
              && <span className="text-amber-300">Mal calibrado</span>}
          </td>
        </tr>)}</tbody>
      </table>
      <nav className="mt-3 flex items-center justify-between text-sm text-slate-400" aria-label="Paginación del Supervisor">
        <span>Página {page.page} de {Math.max(1, Math.ceil(page.total / page.page_size))} · {page.total} bots</span>
        <span className="flex gap-2">
          {page.page > 1 && <Link className="hover:text-accent" href={url("supervisor", {...filters, supervisor_page: String(page.page - 1)})}>Anterior</Link>}
          {page.page * page.page_size < page.total && <Link className="hover:text-accent" href={url("supervisor", {...filters, supervisor_page: String(page.page + 1)})}>Siguiente</Link>}
        </span>
      </nav>
    </section>}
  </div>;
}
