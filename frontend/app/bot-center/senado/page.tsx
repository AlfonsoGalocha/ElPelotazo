import Link from "next/link";
import {Landmark} from "lucide-react";
import {apiFetch} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {BAND_LABELS, MARKET_SCOPE_LABELS, STRATEGY_LABELS} from "../dashboard";

type SessionItem = {id:number; cutoff:string; created_at:string};
type Evidence = {
  id:string; band:string; market_scope:string; sample:number; matches:number; days:number; wins:number;
  brier:number; average_odds:number; average_probability:number; fixed_result_eur:number; best_day:string;
  without_best_day_eur:number|null; decision_ids:number[]; conflicts_excluded:number;
};
type Delegation = {strategy:string; evidence:Evidence[];
  interventions:{kind:string; role:string; text:string; evidence_id:string}[]};
type Session = SessionItem & {payload:{
  version:string; effective_matches:number; effective_events:number; delegations:Delegation[]; limitations:string[];
}};
const path = "/bot-center/senado";
const api = "/bot-center/senate/sessions";
const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4";
const money = new Intl.NumberFormat("es-ES",{style:"currency",currency:"EUR"});
const date = (utc:string) => formatMatchDateTime(utc.endsWith("Z") ? utc : utc+"Z",{dateStyle:"short",timeStyle:"short"});

export default async function Senate({searchParams}: {searchParams:{page?:string;session?:string}}) {
  const page = Math.max(1, Number.parseInt(searchParams.page ?? "",10) || 1);
  const index = await apiFetch<{total:number;size:number;sessions:SessionItem[]}>(api+`?page=${page}`).catch(()=>null);
  const id = /^\d+$/.test(searchParams.session ?? "") ? searchParams.session : index?.sessions[0]?.id;
  const session = id ? await apiFetch<Session>(api+`/${id}`).catch(()=>null) : null;
  return <main className="space-y-4 pb-8">
    <header className={panel+" bg-gradient-to-br from-violet-950 to-slate-950"}>
      <Link className="text-sm text-violet-200 underline" href="/bot-center">Centro de Bots</Link>
      <h1 className="my-2 flex items-center gap-2 text-3xl font-semibold text-amber-200"><Landmark aria-hidden/>El Gran Senado</h1>
      <p className="text-sm text-slate-300">Investigación experimental sobre operaciones virtuales liquidadas.</p>
    </header>
    {!index ? <p role="status">No se pudo consultar el Senado.</p> : <section className={panel}>
      <h2 className="font-semibold">Sesiones registradas</h2>
      <nav className="mt-2 flex flex-wrap gap-2" aria-label="Sesiones del Senado">
        {index.sessions.map(item=><Link className="rounded border border-violet-700 px-3 py-2 text-sm text-violet-200" key={item.id}
          aria-current={Number(id)===item.id?"page":undefined} href={`${path}?session=${item.id}&page=${page}`}>
          #{item.id} · {date(item.cutoff)}</Link>)}
        {page>1&&<Link href={`${path}?page=${page-1}`}>Anterior</Link>}
        {page*index.size<index.total&&<Link href={`${path}?page=${page+1}`}>Siguiente</Link>}
      </nav>
      {!index.total&&<p className="text-sm text-slate-400">Todavía no hay sesiones ejecutadas.</p>}
    </section>}
    {id&&!session&&<p role="status">No se pudo abrir la sesión.</p>}
    {session&&<>
      <section className={panel}>
        <h2 className="font-semibold">Sesión #{session.id}</h2>
        <p className="text-sm text-slate-300">Corte {date(session.cutoff)} · {session.payload.effective_matches} partidos · {session.payload.effective_events} eventos · {session.payload.version}</p>
        <ul className="mt-2 list-inside list-disc text-sm text-amber-200">{session.payload.limitations.map(item=><li key={item}>{item}</li>)}</ul>
      </section>
      <div className="grid gap-3 lg:grid-cols-2">
        {session.payload.delegations.map(delegation=><section className={panel} key={delegation.strategy}>
          <h2 className="text-lg font-semibold text-violet-200">{STRATEGY_LABELS[delegation.strategy] ?? delegation.strategy}</h2>
          {!delegation.evidence.length&&<p className="text-sm text-slate-400">Sin evidencia liquidada verificable en el corte.</p>}
          {delegation.evidence.map(evidence=><details className="mt-2 border-t border-surface-border pt-2" key={evidence.id}>
            <summary className="cursor-pointer text-sm">
              {BAND_LABELS[evidence.band] ?? evidence.band} · {MARKET_SCOPE_LABELS[evidence.market_scope] ?? evidence.market_scope} · {evidence.sample} eventos
            </summary>
            <p className="my-2 text-sm text-slate-300">{evidence.wins} aciertos · {evidence.sample-evidence.wins} fallos · {evidence.matches} partidos · {evidence.days} días · Brier {evidence.brier.toFixed(3)}</p>
            <p className="text-sm">Control de importe fijo: {money.format(evidence.fixed_result_eur)} virtuales.</p>
            {evidence.without_best_day_eur!==null&&<p className="text-sm text-slate-300">Sin el día más favorable ({evidence.best_day}): {money.format(evidence.without_best_day_eur)}.</p>}
            {delegation.interventions.filter(i=>i.evidence_id===evidence.id).map(i=><p className="mt-2 rounded-md bg-violet-950/60 p-2 text-sm" key={i.kind}><strong>{i.role} · {i.kind}</strong> {i.text}</p>)}
            <p className="mt-2 break-words text-xs text-slate-400">Decisiones de referencia: {evidence.decision_ids.join(", ")}.</p>
          </details>)}
        </section>)}
      </div>
    </>}
  </main>;
}
