import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {botUrl} from "../../app/bot-center/dashboard";
import {
  BAND_LABELS, METHOD_LABELS, STRATEGY_LABELS, SUPERVISOR_STATE_LABELS, SUPERVISOR_STATE_TONE, money, rate, url,
  type SupervisorPage,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";

export default function Elite({page}: {page: SupervisorPage | null}) {
  return <div className="space-y-4">
    <section className={panel} role="note">
      <h2 className="text-base font-semibold">Élite</h2>
      <p className="mt-1 text-sm text-slate-400">
        Bots en estado &ldquo;élite&rdquo; o &ldquo;candidato a élite&rdquo;, ordenados por evidencia estadística
        (z ajustado por comparaciones múltiples) -- nunca por beneficio bruto. Llegar aquí exige al menos 300-500
        resultados liquidados, validación fuera de muestra tras el hito de 500, y ningún aviso de dependencia de un
        único resultado o mala calibración.
      </p>
    </section>
    {!page || !page.rows.length ? <section className={panel} role="status">
      Todavía ningún bot alcanza evidencia suficiente para élite/candidato a élite -- es esperable con poca
      liquidación acumulada; el Supervisor nunca adelanta esa conclusión sin la muestra que exige.
    </section> : <section className={panel + " overflow-x-auto"}>
      <ResponsiveTable mode="cards" primary="0,3,4,6" className="w-full min-w-[860px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-400">
          <tr>
            <th className="pb-2 pr-3">Bot</th><th className="pb-2 pr-3">Estrategia · banda</th>
            <th className="pb-2 pr-3">Capital</th><th className="pb-2 pr-3">Estado</th>
            <th className="pb-2 pr-3">Muestra (n)</th><th className="pb-2 pr-3">z (fuera de muestra)</th>
            <th className="pb-2 pr-3">ROI</th><th className="pb-2">Drawdown</th>
          </tr>
        </thead>
        <tbody>{page.rows.map(row => <ResponsiveRow key={row.bot_id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3"><Link className="text-purple-200 hover:underline" href={botUrl(row.bot_id)}>{row.name}</Link></td>
          <td className="py-2 pr-3">{STRATEGY_LABELS[row.strategy] ?? row.strategy} · {BAND_LABELS[row.band] ?? row.band}</td>
          <td className="py-2 pr-3">{METHOD_LABELS[row.capital_method] ?? row.capital_method}</td>
          <td className={`py-2 pr-3 font-medium ${SUPERVISOR_STATE_TONE[row.state] ?? ""}`}>
            {SUPERVISOR_STATE_LABELS[row.state] ?? row.state}
          </td>
          <td className="py-2 pr-3">{row.n ?? "—"}</td>
          <td className="py-2 pr-3">{row.z_out_of_sample == null ? "—" : row.z_out_of_sample.toFixed(2)}</td>
          <td className="py-2 pr-3">{rate(row.roi)}</td>
          <td className="py-2">{row.max_drawdown_cents == null ? "—" : money(row.max_drawdown_cents)}</td>
        </ResponsiveRow>)}</tbody>
      </ResponsiveTable>
      <p className="mt-3 text-xs text-slate-500">
        <Link className="hover:text-accent" href={url("supervisor")}>Ver todos los estados en el Supervisor →</Link>
      </p>
    </section>}
  </div>;
}
