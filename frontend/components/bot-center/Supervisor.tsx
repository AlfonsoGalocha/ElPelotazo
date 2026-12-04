import {protocols} from "@/app/pre-match/states";
import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {
  BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, STRATEGY_LABELS, SUPERVISOR_STATES, SUPERVISOR_STATE_LABELS,
  SUPERVISOR_STATE_TONE, money, rate, url, botUrl, type SupervisorPage,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const field = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2 text-sm text-slate-100";

export default function Supervisor({page}: {page: SupervisorPage|null}) {
  return <div className="space-y-3">
    {!page || !page.rows.length ? <section className={panel} role="status">
      Todavía no hay evaluaciones del Supervisor para este filtro -- se recalculan periódicamente (job
      &ldquo;run-bot-supervisor&rdquo;) a partir de decisiones ya liquidadas. Nunca clasifica un bot sin tamaño de
      muestra: &ldquo;experimental&rdquo; es el punto de partida honesto.
    </section> : <section className={panel + " overflow-x-auto"}>
      <h2 className="mb-3 text-base font-semibold">Clasificación del Supervisor</h2>
      <ResponsiveTable mode="cards" primary="0,3,4,7" className="w-full min-w-[980px] text-sm">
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
        <tbody>{page.rows.map(row => <ResponsiveRow key={row.bot_id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3"><Link className="text-purple-200 hover:underline" href={botUrl(row.bot_id)}>{row.name}</Link>{row.temporal_protocol && <small className="block text-slate-400">{protocols[row.temporal_protocol]}</small>}</td>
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
        </ResponsiveRow>)}</tbody>
      </ResponsiveTable>

    </section>}
  </div>;
}
