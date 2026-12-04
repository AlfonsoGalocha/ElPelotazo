import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {action, field, Pager, SelectField} from "./ListControls";
import {
  CHAMPION_STATUS_LABELS, EVOLUTION_STATUS_LABELS, money, rate, type ChampionRow, type EvolutionProposalRow, type Paged, type Query, botUrl,
} from "../../app/bot-center/dashboard";
import EvolutionProposalActions from "./EvolutionProposalActions";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";

function ChampionsTable({rows}: {rows: ChampionRow[]}) {
  if (!rows.length) return <section className={panel} role="status">
    Todavía no hay evaluaciones de Campeón-Aspirante -- se ejecutan a diario (job &ldquo;run-bot-champions&rdquo;),
    siempre después de recalcular la Arena y el Supervisor. Un campeón nunca se sustituye por una sola jornada: un
    aspirante debe sostener su evidencia al menos 14 días antes de poder coronarse.
  </section>;
  return <section className={panel + " overflow-x-auto"}>
    <h2 className="mb-3 text-base font-semibold">Campeones por categoría</h2>
    <ResponsiveTable mode="cards" primary="0,1,3" className="w-full min-w-[820px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr>
          <th className="pb-2 pr-3">Categoría</th><th className="pb-2 pr-3">Campeón actual</th>
          <th className="pb-2 pr-3">Última evaluación</th><th className="pb-2 pr-3">Estado</th>
          <th className="pb-2 pr-3">Motivo</th><th className="pb-2">Aspirantes considerados</th>
        </tr>
      </thead>
      <tbody>{rows.map(row => <ResponsiveRow key={row.category} className="border-t border-surface-border/60 align-top">
        <td className="py-2 pr-3 font-mono text-xs">{row.category}</td>
        <td className="py-2 pr-3">{row.bot_id ? <Link className="text-purple-200" href={botUrl(row.bot_id)}>{row.bot_name ?? `#${row.bot_id}`}</Link> : <span className="text-slate-500">Vacante</span>}</td>
        <td className="py-2 pr-3">{new Date(row.decided_at).toLocaleDateString("es-ES")}</td>
        <td className="py-2 pr-3">{CHAMPION_STATUS_LABELS[row.status] ?? row.status}</td>
        <td className="py-2 pr-3 max-w-xs text-xs text-slate-400">{row.reason}</td>
        <td className="py-2 text-xs text-slate-400">
          {row.considered_challengers.length === 0 ? "—" : <details><summary>{row.considered_challengers.length} aspirantes</summary>{row.considered_challengers.map(c => (
            <div key={c.bot_id}>#{c.bot_id} {c.state} · z={c.evidence_score?.toFixed(2) ?? "—"} ·{" "}
              {c.eligible ? "elegible" : c.reason_not_promoted}</div>
          ))}</details>}
        </td>
      </ResponsiveRow>)}</tbody>
    </ResponsiveTable>
  </section>;
}

function ProposalsTable({rows}: {rows: EvolutionProposalRow[]}) {
  if (!rows.length) return <section className={panel} role="status">
    Todavía no hay propuestas de evolución -- el Supervisor solo propone variantes a partir de bots en estado
    &ldquo;élite&rdquo;/&ldquo;candidato a élite&rdquo;, un único parámetro por propuesta, nunca más de una abierta
    por bot padre a la vez.
  </section>;
  return <section className={panel + " overflow-x-auto"}>
    <h2 className="mb-3 text-base font-semibold">Propuestas de evolución</h2>
    <ResponsiveTable mode="cards" primary="0,2,3,4" className="w-full min-w-[920px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr>
          <th className="pb-2 pr-3">Padre</th><th className="pb-2 pr-3">Propuesta</th>
          <th className="pb-2 pr-3">Justificación</th><th className="pb-2 pr-3">Estado</th>
          <th className="pb-2">Acción</th>
        </tr>
      </thead>
      <tbody>{rows.map(row => <ResponsiveRow key={row.id} className="border-t border-surface-border/60 align-top">
        <td className="py-2 pr-3"><Link className="text-purple-200" href={botUrl(row.parent_bot_id)}>#{row.parent_bot_id}</Link></td>
        <td className="py-2 pr-3 font-mono text-xs max-w-xs">{JSON.stringify(row.parameter_diff)}</td>
        <td className="py-2 pr-3 max-w-sm text-xs text-slate-400">{row.justification}</td>
        <td className="py-2 pr-3">
          {EVOLUTION_STATUS_LABELS[row.status] ?? row.status}
          {row.child_bot_id != null && <div className="text-xs text-slate-500">Hijo: #{row.child_bot_id}</div>}
          {row.review_note && <div className="text-xs text-slate-500">{row.review_note}</div>}
        </td>
        <td className="py-2">
          {row.status === "proposed" ? <EvolutionProposalActions proposalId={row.id}/> : "—"}
        </td>
      </ResponsiveRow>)}</tbody>
    </ResponsiveTable>
  </section>;
}

export default function Evolution({champions, proposals, query}: {
  champions: Paged<ChampionRow>|null; proposals: Paged<EvolutionProposalRow>|null; query:Query;
}) {
  return <div className="space-y-4">
    <section className={panel} role="note">
      <h2 className="text-base font-semibold">Evolución</h2>
      <p className="mt-1 text-sm text-slate-400">
        Árbol genealógico de bots (padre → hipótesis → hijo), campeones por categoría y propuestas experimentales de
        un único parámetro. Ninguna propuesta modifica al bot padre -- aprobar siempre crea un bot hijo nuevo,
        congelado en su primera versión, que compite de forma prospectiva antes de poder convertirse en campeón.
      </p>
    </section>
    <ProposalsTable rows={proposals?.rows ?? []}/>
    {proposals && <Pager data={proposals} query={query} label="propuestas"/>}
    <form method="get" action="/bot-center" className="bot-filter">
      {Object.entries(query).filter(([k,v])=>v && !["category","category_order","champion_page"].includes(k))
        .map(([k,v])=><input type="hidden" name={k} value={v} key={k}/>)}
      <label>Categoría<input className={field} name="category" defaultValue={query.category}/></label>
      <SelectField name="category_order" title="Orden" options={{asc:"Ascendente",desc:"Descendente"}} value={query.category_order}/>
      <button type="submit" className={action}>Filtrar campeones</button>
    </form>
    <ChampionsTable rows={champions?.rows ?? []}/>
    {champions && <Pager data={champions} query={query} pageKey="champion_page" sizeKey="champion_size" label="categorías"/>}
  </div>;
}
