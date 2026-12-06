import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import CapitalAllocation from "../CapitalAllocation";
import {money, rate, botUrl, type DecisionPage} from "../../app/bot-center/dashboard";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {formatMatchDateTime} from "@/lib/dates";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const OUTCOME_LABELS: Record<string, [string, string]> = {
  won: ["Acierto", "text-emerald-400"], lost: ["Fallo", "text-red-400"], void: ["Anulada", "text-slate-400"],
  pending: ["Pendiente", "text-amber-300"],
};

export default function History({page}: {page: DecisionPage}) {
  if (!page.rows.length) return <section className={panel} role="status">
    Todavía no hay decisiones registradas. En cuanto los bots activos empiecen a capturar oportunidades, aparecerán
    aquí con trazabilidad completa.
  </section>;
  return <section className={panel + " overflow-x-auto"}>
    <ResponsiveTable mode="cards" primary="0,3,4,5,6" className="w-full min-w-[760px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr><th className="pb-2 pr-3">Partido</th><th className="pb-2 pr-3">Estrategia</th><th className="pb-2 pr-3">Mercado</th>
          <th className="pb-2 pr-3">Probabilidad · cuota</th><th className="pb-2 pr-3">Importe</th><th className="pb-2 pr-3">Resultado</th>
          <th className="pb-2">Beneficio</th></tr>
      </thead>
      <tbody>{page.rows.map(row => {
        const [label, color] = row.status ? OUTCOME_LABELS[row.status] ?? [row.status, ""] : ["Abstención", "text-slate-500"];
        return <ResponsiveRow key={row.id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3">
            <Link className="hover:text-accent" href={`/matches/${row.match_id}`}>{row.match_name ?? `Partido #${row.match_id}`}</Link>
            <div className="text-xs text-slate-400">{formatMatchDateTime(row.kickoff_utc)}</div>
            {row.bot_id && <Link className="text-xs text-purple-200" href={botUrl(row.bot_id)}>Bot #{row.bot_id}</Link>}
          </td>
          <td className="py-2 pr-3">{row.strategy} · {row.band}</td>
          <td className="py-2 pr-3">{row.market ? MARKET_DISPLAY_NAMES[row.market] ?? row.market : "—"}
            {row.allocation && <CapitalAllocation allocation={row.allocation}/>}
            {row.adaptive && <details className="text-xs text-slate-400">
              <summary>CAI {row.adaptive.profile}</summary>
              <p>Probabilidad robusta {rate(row.adaptive.p_robust)} · Lote de {row.adaptive.batch_size}</p>
              <p>Disponible {money(row.adaptive.available_cents)} · Comprometido {money(row.adaptive.committed_cents)}</p>
              <p>Acierto previo {rate(row.adaptive.history.accuracy)} en {row.adaptive.history.n} operaciones</p>
              {row.settled_at && <p>Liquidada {formatMatchDateTime(row.settled_at)}</p>}
            </details>}
            {row.reason && row.decision === "abstained" && <div className="text-xs text-slate-400">{row.reason}</div>}
          </td>
          <td className="py-2 pr-3">{rate(row.probability)} · {row.odds_price ?? "—"}
            <details className="text-xs text-slate-400"><summary>Trazabilidad</summary>
              <p>{row.reason} · {formatMatchDateTime(row.decision_at)}</p>
              {row.settled_at && <p>Liquidación {formatMatchDateTime(row.settled_at)}</p>}
              {row.odds_age_minutes != null && <p>Antigüedad de cuota {row.odds_age_minutes} minutos</p>}
              {row.alternatives_discarded?.map((a,i)=><p key={i}>{a.strategy_band} · {a.market ?? "—"} · {rate(a.probability)} · {a.price ?? "—"}</p>)}
            </details>
          </td>
          <td className="py-2 pr-3">{row.decision === "selected" ? money(row.stake_cents) : "—"}</td>
          <td className={`py-2 pr-3 font-medium ${color}`}>{label}</td>
          <td className="py-2">{money(row.profit_cents)}</td>
        </ResponsiveRow>;
      })}</tbody>
    </ResponsiveTable>

  </section>;
}
