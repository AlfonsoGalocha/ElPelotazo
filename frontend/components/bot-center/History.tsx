import Link from "next/link";
import {money, rate, url, type DecisionPage} from "../../app/bot-center/dashboard";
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
  const pages = Math.max(1, Math.ceil(page.total / page.page_size));
  return <section className={panel + " overflow-x-auto"}>
    <table className="w-full min-w-[760px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr><th className="pb-2 pr-3">Partido</th><th className="pb-2 pr-3">Estrategia</th><th className="pb-2 pr-3">Mercado</th>
          <th className="pb-2 pr-3">Cuota</th><th className="pb-2 pr-3">Importe</th><th className="pb-2 pr-3">Resultado</th>
          <th className="pb-2">Beneficio</th></tr>
      </thead>
      <tbody>{page.rows.map(row => {
        const [label, color] = row.status ? OUTCOME_LABELS[row.status] ?? [row.status, ""] : ["Abstención", "text-slate-500"];
        return <tr key={row.id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3">
            <Link className="hover:text-accent" href={`/matches/${row.match_id}`}>Partido #{row.match_id}</Link>
            <div className="text-xs text-slate-400">{formatMatchDateTime(row.kickoff_utc)}</div>
          </td>
          <td className="py-2 pr-3">{row.strategy} · {row.band}</td>
          <td className="py-2 pr-3">{row.market ?? "—"}
            {row.adaptive && <details className="text-xs text-slate-400">
              <summary>CAI {row.adaptive.profile}</summary>
              <p>Probabilidad robusta {rate(row.adaptive.p_robust)} · Lote de {row.adaptive.batch_size}</p>
              <p>Disponible {money(row.adaptive.available_cents)} · Comprometido {money(row.adaptive.committed_cents)}</p>
              <p>Acierto previo {rate(row.adaptive.history.accuracy)} en {row.adaptive.history.n} operaciones</p>
              {row.settled_at && <p>Liquidada {formatMatchDateTime(row.settled_at)}</p>}
            </details>}
            {row.reason && row.decision === "abstained" && <div className="text-xs text-slate-400">{row.reason}</div>}
          </td>
          <td className="py-2 pr-3">{row.odds_price ?? "—"}</td>
          <td className="py-2 pr-3">{row.decision === "selected" ? money(row.stake_cents) : "—"}</td>
          <td className={`py-2 pr-3 font-medium ${color}`}>{label}</td>
          <td className="py-2">{money(row.profit_cents)}</td>
        </tr>;
      })}</tbody>
    </table>
    <nav className="mt-3 flex items-center justify-between text-sm text-slate-400" aria-label="Paginación del histórico">
      <span>Página {page.page} de {pages} · {page.total} decisiones</span>
      <span className="flex gap-2">
        {page.page > 1 && <Link className="hover:text-accent" href={url("history", {history_page: String(page.page - 1)})}>Anterior</Link>}
        {page.page < pages && <Link className="hover:text-accent" href={url("history", {history_page: String(page.page + 1)})}>Siguiente</Link>}
      </span>
    </nav>
  </section>;
}
