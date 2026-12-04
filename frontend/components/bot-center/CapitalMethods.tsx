import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {
  BAND_LABELS, METHOD_LABELS, STRATEGY_LABELS, money, rate, url, botUrl,
  type CapitalComparePayload, type CapitalEvaluationPage, type CapitalMethodGroup, type Query,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const field = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2 text-sm text-slate-100";

function categoryLabel(category: string) {
  const [strategy, band, marketScope] = category.split(":");
  return `${STRATEGY_LABELS[strategy] ?? strategy} · ${BAND_LABELS[band] ?? band} · ${marketScope}`;
}

function groupUrl(query: Query, group: CapitalMethodGroup) {
  return url("capital", {...query, cm_category: group.category, cm_method: group.capital_method,
    cm_tier: group.exposure_tier ?? "", cm_bot_a: undefined, cm_bot_b: undefined});
}

function GroupsTable({groups, query}: {groups: CapitalMethodGroup[]; query: Query}) {
  if (!groups.length) return <section className={panel} role="status">
    Todavía no hay evaluaciones de métodos de capital -- se recalculan cada noche (job
    &ldquo;compute-bot-capital-bootstrap&rdquo;) a partir de selecciones y resultados ya liquidados.
  </section>;
  return <section className={panel + " overflow-x-auto"}>
    <h2 className="mb-3 text-base font-semibold">Grupos comparables (misma pregunta, mismo método, mismo tramo de exposición)</h2>
    <ResponsiveTable mode="cards" primary="0,1,2,3" className="w-full min-w-[760px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr>
          <th className="pb-2 pr-3">Estrategia · banda · mercado</th><th className="pb-2 pr-3">Método de capital</th>
          <th className="pb-2 pr-3">Tramo de exposición</th><th className="pb-2 pr-3">Bots</th>
          <th className="pb-2">Avisos</th>
        </tr>
      </thead>
      <tbody>{groups.map(group => <ResponsiveRow key={`${group.category}:${group.capital_method}:${group.exposure_tier}`}
        className="border-t border-surface-border/60">
        <td className="py-2 pr-3">
          <Link className="text-purple-200 hover:underline" href={groupUrl(query, group)}>{categoryLabel(group.category)}</Link>
        </td>
        <td className="py-2 pr-3">{METHOD_LABELS[group.capital_method] ?? group.capital_method}</td>
        <td className="py-2 pr-3">{group.exposure_tier ?? "—"}</td>
        <td className="py-2 pr-3">{group.n_bots}</td>
        <td className="py-2 text-xs text-slate-400">
          {group.multiple_comparison_warning && <div className="text-amber-300">
            Comparación múltiple: {group.n_bots} bots compitiendo, el primero suele estar inflado por suerte
            (+{group.correlation_adjustment.toFixed(2)} al umbral de evidencia).
          </div>}
          {!group.bootstrap_applicable && <div>Bootstrap no aplicable a este método (Kelly/CAI).</div>}
        </td>
      </ResponsiveRow>)}</tbody>
    </ResponsiveTable>
  </section>;
}

function sampleWarning(row: CapitalEvaluationPage["rows"][number]) {
  if (!row.insufficient_sample) return null;
  return `Muestra insuficiente (${row.sample.settled_selections} liquidadas, ${row.sample.distinct_jornadas} jornadas) -- resultados poco fiables todavía.`;
}

function EvaluationTable({evaluation, query}: {evaluation: CapitalEvaluationPage; query: Query}) {
  if (!evaluation.rows.length) return <section className={panel} role="status">
    Ningún bot liquidado todavía en este grupo exacto.
  </section>;
  const bots = evaluation.rows;
  return <section className={panel + " overflow-x-auto"}>
    <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="text-base font-semibold">{categoryLabel(bots[0].category)} · {METHOD_LABELS[bots[0].capital_method] ?? bots[0].capital_method}
        {bots[0].exposure_tier && ` · ${bots[0].exposure_tier}`}</h2>
      {evaluation.run_at && <span className="text-xs text-slate-500">Última evaluación: {new Date(evaluation.run_at).toLocaleString("es-ES")}</span>}
    </div>
    <p className="mb-3 text-xs text-slate-400">
      Orden por crecimiento logarítmico medio (no por beneficio bruto): comparar solo por beneficio premia a quien
      encajó mejor con la racha real, no al mejor método.
    </p>
    <ResponsiveTable mode="cards" primary="0,1,2,3" className="w-full min-w-[980px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr>
          <th className="pb-2 pr-3">#</th><th className="pb-2 pr-3">Bot</th>
          <th className="pb-2 pr-3">Crec. log./apuesta</th><th className="pb-2 pr-3">Beneficio real</th>
          <th className="pb-2 pr-3">Drawdown actual / máx.</th><th className="pb-2 pr-3">Exposición media</th>
          <th className="pb-2 pr-3">Bootstrap (jornadas reales)</th><th className="pb-2">Avisos</th>
        </tr>
      </thead>
      <tbody>{bots.map(row => <ResponsiveRow key={row.bot_id} className="border-t border-surface-border/60 align-top">
        <td className="py-2 pr-3 font-mono">{row.rank}</td>
        <td className="py-2 pr-3"><Link className="text-purple-200 hover:underline" href={botUrl(row.bot_id)}>{row.bot_name}</Link></td>
        <td className="py-2 pr-3">{row.mean_log_growth_per_bet == null ? "—" : row.mean_log_growth_per_bet.toFixed(4)}</td>
        <td className="py-2 pr-3">{money(row.net_profit_cents)}</td>
        <td className="py-2 pr-3">{money(row.current_drawdown_cents)} / {money(row.max_drawdown_cents)}</td>
        <td className="py-2 pr-3">{rate(row.avg_exposure)} (pico {rate(row.max_exposure)})</td>
        <td className="py-2 pr-3 text-xs">
          {!row.bootstrap ? "—" : !row.bootstrap.applicable ? <span className="text-slate-500">No aplicable</span> : <>
            <div>Mediana: {money(row.bootstrap.median_final_capital_cents ?? null)}</div>
            <div>P5–P95: {money(row.bootstrap.p5_final_capital_cents ?? null)} – {money(row.bootstrap.p95_final_capital_cents ?? null)}</div>
            <div>P(drawdown&gt;50%): {rate(row.bootstrap.p_heavy_drawdown ?? null)} · P(ruina): {rate(row.bootstrap.p_ruin ?? null)}</div>
            <div className="text-slate-500">{row.bootstrap.n_jornadas_reales} jornadas reales · {row.bootstrap.n_paths} caminos</div>
            {row.bootstrap.hypothetical && <div className="text-amber-300">Resultado esperado · estimación (modo estrés)</div>}
          </>}
        </td>
        <td className="py-2 text-xs text-amber-300">
          {sampleWarning(row) && <div>{sampleWarning(row)}</div>}
          {row.progression_after_loss.detected && <div>Riesgo de ruina en racha negativa (sube la apuesta tras perder).</div>}
        </td>
      </ResponsiveRow>)}</tbody>
    </ResponsiveTable>
    <form method="get" action="/bot-center" className="mt-4 flex flex-wrap items-end gap-2">
      {Object.entries({...query, tab: "capital"}).filter(([k, v]) => v && !["cm_bot_a", "cm_bot_b"].includes(k))
        .map(([k, v]) => <input type="hidden" name={k} value={v} key={k}/>)}
      <label className="text-sm">Comparar
        <select className={field + " ml-2"} name="cm_bot_a" defaultValue={query.cm_bot_a}>
          {bots.map(row => <option key={row.bot_id} value={row.bot_id}>{row.bot_name}</option>)}
        </select>
      </label>
      <span className="text-sm text-slate-400">vs.</span>
      <select className={field} name="cm_bot_b" defaultValue={query.cm_bot_b}>
        {bots.map(row => <option key={row.bot_id} value={row.bot_id}>{row.bot_name}</option>)}
      </select>
      <button type="submit" className="min-h-9 rounded-md border border-surface-border bg-surface-raised px-3 text-sm hover:bg-card">
        Comparar
      </button>
    </form>
  </section>;
}

function CompareResult({compare}: {compare: CapitalComparePayload}) {
  return <section className={panel} role="status">
    <h2 className="mb-2 text-base font-semibold">
      <Link className="text-purple-200 hover:underline" href={botUrl(compare.bot_a.bot_id)}>{compare.bot_a.bot_name}</Link>
      {" "}vs.{" "}
      <Link className="text-purple-200 hover:underline" href={botUrl(compare.bot_b.bot_id)}>{compare.bot_b.bot_name}</Link>
    </h2>
    <p className="text-sm text-slate-300">{compare.sentence}</p>
  </section>;
}

export default function CapitalMethods({groups, evaluation, compare, query}: {
  groups: CapitalMethodGroup[] | null; evaluation: CapitalEvaluationPage | null;
  compare: CapitalComparePayload | null; query: Query;
}) {
  const insideGroup = !!query.cm_category;
  return <div className="space-y-3">
    <section className={panel} role="note">
      <h2 className="text-base font-semibold">Métodos de capital</h2>
      <p className="mt-1 text-sm text-slate-400">
        Compara cómo gestionan la banca los distintos métodos sobre EXACTAMENTE las mismas selecciones reales ya
        liquidadas, agrupados por tramo de exposición para que sea una comparación justa. El bootstrap por jornadas
        reales mide si la diferencia es robusta o solo la racha observada.
      </p>
    </section>
    {insideGroup && <Link className="text-sm text-purple-200 hover:underline" href={url("capital", {})}>
      ← Volver a todos los grupos
    </Link>}
    {compare && <CompareResult compare={compare}/>}
    {insideGroup
      ? evaluation && <EvaluationTable evaluation={evaluation} query={query}/>
      : <GroupsTable groups={groups ?? []} query={query}/>}
  </div>;
}
