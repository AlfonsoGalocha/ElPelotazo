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
type Comparison = {id:string; left:string; right:string; band:string; market_scope:string;
  matches:number; events:number; days:number; brier_delta:number; log_loss_delta:number;
  strongest_day:string; without_day_delta:number|null};
type Hypothesis = {id:string; author_bot_id?:number|null; target:string; band:string; market_scope:string; min_matches:number; min_days:number; state:string};
type Evaluation = {hypothesis:string; session_id:number; checkpoint:number|null; matches:number; days:number; state:string};
type Nomination = {bot_id:number; strategy:string; category:string; method:string; settled:number; days:number;
  net:number; drawdown:number; verdict:string; controls:Record<string,number|null>;
  supervisor_state?:string|null; votes?:{bot_id:number; strategy:string; role:string; vote:string; reason:string}[]};
type ControlEvaluation = {session_id:number; bot_id:number; controls:Record<string,
  {bot_id:number; result:{net:number;matches:number;decisions:number}|null}|null>};
const arms:Record<string,string> = {arena:"Arena", supervisor:"Supervisor", senate:"Senado",
  senate_with_risk_filter:"Senado con filtro de riesgo", random:"Control aleatorio"};
type Segment = {segment:string; matches:number; days:number; brier_delta:number};
type Debate = {comparison_id:string; defender:string; challenger:string; matches:number; days:number; status:string;
  competitions:Segment[]; policies:Segment[]; opposite_competitions:string[];
  interventions:{phase:number; kind:string; bot_id:number; strategy:string; text:string;
    effect?:number; day_removed?:string; remaining_effect?:number|null}[]};
type Session = SessionItem & {payload:{
  version:string; effective_matches:number; effective_events:number; delegations:Delegation[]; limitations:string[];
  comparison_count?:number; hypotheses?:Hypothesis[]; hypothesis_evaluations?:Evaluation[];
  nominations?:Nomination[]; control_evaluations?:ControlEvaluation[];
  representatives?:Record<string,{bot_id:number; method:string; role:string}[]>;
  reputation?:{bot_id:number; supported:number; refuted:number; inconclusive:number; score?:number}[]; debates?:Debate[];
}};
const path = "/bot-center/senado";
const api = "/bot-center/senate/sessions";
const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4";
const money = new Intl.NumberFormat("es-ES",{style:"currency",currency:"EUR"});
const date = (utc:string) => formatMatchDateTime(utc.endsWith("Z") ? utc : utc+"Z",{dateStyle:"short",timeStyle:"short"});

export default async function Senate({searchParams}: {searchParams:{page?:string;session?:string;contrast?:string}}) {
  const page = Math.max(1, Number.parseInt(searchParams.page ?? "",10) || 1);
  const index = await apiFetch<{total:number;size:number;sessions:SessionItem[]}>(api+`?page=${page}`).catch(()=>null);
  const id = /^\d+$/.test(searchParams.session ?? "") ? searchParams.session : index?.sessions[0]?.id;
  const session = id ? await apiFetch<Session>(api+`/${id}`).catch(()=>null) : null;
  const contrast = Math.max(1, Number.parseInt(searchParams.contrast ?? "",10) || 1);
  const pairs = session?.payload.comparison_count ? await apiFetch<{total:number;items:Comparison[]}>(
    `${api}/${id}/comparisons?page=${contrast}`).catch(()=>null) : null;
  const contrastUrl = (value:number) => `${path}?session=${id}&page=${page}&contrast=${value}#contrastes`;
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
        <nav className="mt-3 flex flex-wrap gap-3 text-sm text-violet-300" aria-label="Fases de la sesión">
          <a href="#delegaciones">Investigación y debate interno</a>
          {pairs && <a href="#contrastes">Contrastes</a>}
          {!!session.payload.debates?.length && <a href="#debate">Sala de debate</a>}
          <a href="#hipotesis">Hipótesis</a><a href="#candidatos">Nominaciones y Supervisor</a>
          <a href="#seguimiento">Controles prospectivos</a>
        </nav>
        <ul className="mt-2 list-inside list-disc text-sm text-amber-200">{session.payload.limitations.map(item=><li key={item}>{item}</li>)}</ul>
      </section>
      {pairs && <section className={panel} id="contrastes">
        <h2 className="font-semibold">Contrastes entre delegaciones</h2>
        <p className="text-sm text-slate-400">Se comparan pronósticos sobre el mismo partido y mercado. Una diferencia de Brier negativa favorece al primer pronóstico.</p>
        <div className="mt-2 space-y-2">{pairs.items.map(pair=><details key={pair.id} className="rounded border border-surface-border p-2 text-sm">
          <summary className="cursor-pointer">{STRATEGY_LABELS[pair.left]} y {STRATEGY_LABELS[pair.right]} · {pair.matches} partidos · Δ Brier {pair.brier_delta.toFixed(3)}</summary>
          <p>{BAND_LABELS[pair.band] ?? pair.band} · {MARKET_SCOPE_LABELS[pair.market_scope] ?? pair.market_scope} · {pair.days} días · Δ log loss {pair.log_loss_delta.toFixed(3)}</p>
          <p>{pair.without_day_delta === null ? "No evaluable con un solo día." : `Al excluir el día de mayor contribución (${pair.strongest_day}), Δ Brier queda en ${pair.without_day_delta.toFixed(3)}.`}</p>
          <p className="text-slate-400">Resultado descriptivo del segmento observado.</p>
        </details>)}</div>
        <nav className="mt-2 flex gap-3 text-sm text-violet-300" aria-label="Páginas de contrastes">
          {contrast>1 && <Link href={contrastUrl(contrast-1)}>Anterior</Link>}
          <span>Página {contrast} · {pairs.total} contrastes</span>
          {contrast*15<pairs.total && <Link href={contrastUrl(contrast+1)}>Siguiente</Link>}
        </nav>
      </section>}
      {!!session.payload.debates?.length && <section className={panel} id="debate">
        <h2 className="font-semibold">Sala de debate</h2>
        <p className="text-sm text-slate-400">Primera sesión plenaria, investigación de la crítica y réplica. Cada hilo usa un contraste emparejado como evidencia.</p>
        <div className="mt-2 space-y-2">{session.payload.debates.map(thread=><details key={thread.comparison_id} className="rounded border border-surface-border p-3">
          <summary className="cursor-pointer text-sm">{STRATEGY_LABELS[thread.defender]} frente a {STRATEGY_LABELS[thread.challenger]} · {thread.matches} partidos · {thread.status}</summary>
          <ol className="mt-2 space-y-2">{thread.interventions.map(entry=><li key={entry.kind} className="rounded bg-violet-950/50 p-2 text-sm">
            <Link className="text-violet-300 underline" href={`/bot-center/bots/${entry.bot_id}`}>Bot #{entry.bot_id}</Link>
            {" · "}{entry.kind} · fase {entry.phase}
            <p>{entry.text}{entry.effect != null ? ` Diferencia a favor: ${entry.effect.toFixed(5)}.` : ""}
              {entry.day_removed ? ` Día excluido: ${entry.day_removed}. Diferencia restante: ${entry.remaining_effect?.toFixed(5) ?? "no evaluable"}.` : ""}</p>
          </li>)}</ol>
          <p className="mt-2 break-all text-xs text-slate-400">Contraste {thread.comparison_id}. Un Δ Brier negativo favorece a la primera estrategia en el identificador.</p>
          {([["Por competición",thread.competitions],["Por política temporal",thread.policies]] as const).map(([label,segments])=>
            <details className="mt-2 text-sm" key={label}><summary className="cursor-pointer">{label}</summary>
              <ul>{segments.map(segment=><li key={segment.segment}>{segment.segment} · {segment.matches} partidos · Δ Brier {segment.brier_delta.toFixed(5)}</li>)}</ul>
            </details>)}
        </details>)}</div>
      </section>}
      <section className={panel} id="hipotesis">
        <h2 className="font-semibold">Hipótesis y seguimiento</h2>
        {!session.payload.hypotheses?.length && !session.payload.hypothesis_evaluations?.length &&
          <p className="text-sm text-slate-400">Esta sesión no registra nuevas hipótesis ni resultados de seguimiento.</p>}
        {session.payload.hypotheses?.map(item=><p className="mt-2 text-sm" key={item.id}>
          {STRATEGY_LABELS[item.target]} · {BAND_LABELS[item.band] ?? item.band} · {item.state}. Prueba prevista en {item.min_matches} partidos y {item.min_days} días nuevos.{item.author_bot_id ? ` Representante #${item.author_bot_id}.` : ""}
        </p>)}
        {session.payload.hypothesis_evaluations?.map(item=><p className="mt-2 text-sm" key={item.hypothesis}>
          <Link className="text-violet-300 underline" href={`${path}?session=${item.session_id}`}>Sesión #{item.session_id}</Link>
          {" · "}{item.hypothesis} · {item.matches} partidos · {item.state}.
        </p>)}
      </section>
      <section className={panel} id="candidatos">
        <h2 className="font-semibold">Consejo de candidatos</h2>
        {!session.payload.nominations?.length && <p className="text-sm text-slate-400">Sin candidatos con evidencia suficiente y grupos comparables en este corte.</p>}
        {session.payload.nominations?.map(item=><div key={item.bot_id} className="mt-2 border-t border-surface-border pt-2 text-sm">
          <Link className="text-violet-300 underline" href={`/bot-center/bots/${item.bot_id}`}>Bot #{item.bot_id}</Link>
          {" · "}{STRATEGY_LABELS[item.strategy]} · {item.category} · {item.method}
          <p>{item.settled} liquidaciones · {item.days} días · {money.format(item.net/100)} observados · drawdown {(item.drawdown*100).toFixed(1)} %</p>
          <p>Resultado esperado · estimación. {item.verdict}. Candidatura de investigación.</p>
          {item.supervisor_state&&<p>Estado del Supervisor: {item.supervisor_state.replaceAll("_"," ")}.</p>}
          {!!item.votes?.length&&<details><summary>Votos y abstenciones</summary>
            {item.votes.map(vote=><p key={vote.bot_id}>#{vote.bot_id} · {STRATEGY_LABELS[vote.strategy]} · {vote.vote}. {vote.reason}</p>)}
          </details>}
        </div>)}
      </section>
      <section className={panel} id="seguimiento">
        <h2 className="font-semibold">Comparativa prospectiva</h2>
        {!session.payload.control_evaluations?.length && <p className="text-sm text-slate-400">Sin cohortes con seguimiento disponible.</p>}
        {session.payload.control_evaluations?.map(group=><details key={`${group.session_id}:${group.bot_id}`} className="mt-2 text-sm">
          <summary className="cursor-pointer">Sesión #{group.session_id} · candidatura #{group.bot_id}</summary>
          {Object.entries(group.controls).map(([arm,entry])=><p key={arm}>{arms[arm]} · {entry ? `#${entry.bot_id}` : "No evaluable"}
            {entry?.result ? ` · ${entry.result.matches} partidos · ${money.format(entry.result.net/100)} virtuales liquidados` : entry ? " · Sin liquidaciones posteriores" : ""}</p>)}
        </details>)}
      </section>
      <section className={panel}>
        <h2 className="font-semibold">Historial de investigación</h2>
        {!session.payload.reputation?.length && <p className="text-sm text-slate-400">Reputación neutral hasta que existan seguimientos concluyentes.</p>}
        {session.payload.reputation?.map(agent=><p className="text-sm" key={agent.bot_id}>Bot #{agent.bot_id} · {agent.supported} hipótesis respaldadas · {agent.refuted} refutadas · {agent.inconclusive} inconclusas.{agent.score != null ? ` Reputación descriptiva: ${agent.score.toFixed(2)}.` : ""}</p>)}
      </section>
      <div className="grid gap-3 lg:grid-cols-2" id="delegaciones">
        {session.payload.delegations.map(delegation=><section className={panel} key={delegation.strategy}>
          <h2 className="text-lg font-semibold text-violet-200">{STRATEGY_LABELS[delegation.strategy] ?? delegation.strategy}</h2>
          {session.payload.representatives?.[delegation.strategy]?.map(agent=><p className="text-sm text-slate-400" key={agent.bot_id}>
            <Link className="text-violet-300 underline" href={`/bot-center/bots/${agent.bot_id}`}>Bot #{agent.bot_id}</Link> · {agent.role}
          </p>)}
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
