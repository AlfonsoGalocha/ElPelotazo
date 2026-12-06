import Link from "next/link";
import {notFound} from "next/navigation";
import {apiFetch} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import History from "@/components/bot-center/History";
import type {Comparison} from "@/components/bot-center/Arena";
import Series from "@/components/bot-center/LazyCapitalSeries";
import {Filters, Pager, SelectField} from "@/components/bot-center/ListControls";
import {
  BAND_LABELS, METHOD_LABELS, STRATEGY_LABELS, STATUS_LABELS, SUPERVISOR_STATE_LABELS, botUrl, money, rate, url,
  type ArenaRow, type Bot, type DecisionPage, type LineageLink, type Paged, type Query, type SupervisorRow,
} from "../../dashboard";
import "../../../opportunity-performance/strategies/lab.css";
import "../../bot-center.css";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4";
const tabs = {summary:"Resumen",operations:"Operaciones",risk:"Riesgo",supervisor:"Supervisor",evolution:"Evolución"};
type Analysis = {details:Comparison["rows"][number]["details"]; arena:ArenaRow|null; supervisor:SupervisorRow|null};
type ColiseumRisk = {rule:string; equity:number; net:number; life:number; max_dd:number; exposure_mean:number;
  warning:string|null; unavailable:string|null; estimate:{expected:number; ruin:number; drawdown_risk:number}|null};
type Report = {run_at:string; report_type:string; payload:Record<string,unknown>};
type Version = {id:number; version:number; name:string; reason:string|null; created_at:string};
type StatusEntry = {id:number; state:string; at:string};
const eur=(n:number|null|undefined)=>money(n);

function Metrics({items}:{items:[string,string|number][]}) {
  return <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
    {items.map(([label,value])=><div key={label} className={panel}>
      <dt className="text-sm text-slate-400">{label}</dt><dd className="mt-1 text-lg font-medium">{value}</dd>
    </div>)}
  </dl>;
}

export default async function BotDetail({params,searchParams}:{params:{id:string};searchParams:Query}) {
  if (!/^\d+$/.test(params.id) || !Number.isSafeInteger(Number(params.id))) notFound();
  const id=Number(params.id), root=botUrl(id), endpoint=`/bot-center/bots/${id}`;
  const tab=Object.hasOwn(tabs,searchParams.tab ?? "") ? searchParams.tab as keyof typeof tabs : "summary";
  const pageSize=[10,25,50,100].includes(Number(searchParams.page_size)) ? searchParams.page_size : "25";
  const query:Query={...searchParams,tab,page_size:pageSize};
  const pageParams=new URLSearchParams(Object.entries(query).filter(([k,v])=>v && k!=="tab") as [string,string][]);
  const stateParams = new URLSearchParams({page: query.state_page ?? "1", page_size:query.state_size ?? "25"});
  const [bot,analysis,operations,reports,versions,lineage,states,coliseum] = await Promise.all([
    apiFetch<Bot>(endpoint).catch(()=>null),
    tab==="summary" || tab==="risk" || tab==="operations" ? apiFetch<Analysis>(endpoint+"/analysis").catch(()=>null) : null,
    tab==="operations" ? apiFetch<DecisionPage>(endpoint+"/decisions?"+pageParams).catch(()=>null) : null,
    tab==="supervisor" ? apiFetch<Paged<Report>>(endpoint+"/supervisor?"+pageParams).catch(()=>null) : null,
    tab==="evolution" ? apiFetch<Paged<Version>>(endpoint+"/versions?"+pageParams).catch(()=>null) : null,
    tab==="evolution" ? apiFetch<{chain:LineageLink[]}>(endpoint+"/lineage").catch(()=>null) : null,
    tab==="evolution" ? apiFetch<Paged<StatusEntry>>(endpoint+"/states?"+stateParams).catch(()=>null) : null,
    tab==="risk" || tab==="supervisor" ? apiFetch<ColiseumRisk>(`/bot-center/coliseum/bots/${id}`).catch(()=>null) : null,
  ]);
  if(!bot) notFound();
  const {config,ledger}=bot;
  const stats=analysis?.details, arena=analysis?.arena, supervisor=analysis?.supervisor;
  return <div className="lab-shell bot-center space-y-3">
    <header className="lab-hero">
      <Link href={url("arena")} className="text-sm text-purple-200">Centro de Bots · Arena</Link>
      <h1 className="lab-heading">{config.name}</h1>
      <p className="text-sm text-slate-300">#{id} · v{config.version} · {STATUS_LABELS[bot.status] ?? bot.status}
        {" · "}{STRATEGY_LABELS[config.strategy] ?? config.strategy} · {BAND_LABELS[config.band] ?? config.band}
        {" · "}{METHOD_LABELS[config.capital_method] ?? config.capital_method}</p>
    </header>
    <nav className="lab-secondary-nav" aria-label="Ficha del bot">{Object.entries(tabs).map(([key,title])=>
      <Link key={key} href={root+"?tab="+key} aria-current={tab===key?"page":undefined} prefetch={false}>{title}</Link>)}</nav>
    {tab==="summary" && <>
      <Metrics items={[
        ["Capital inicial",eur(config.initial_capital_cents)],["Capital actual",eur(ledger?.equity_cents)],
        ["Beneficio acumulado",eur(ledger ? ledger.realized_profit_cents-ledger.realized_loss_cents:null)],
        ["ROI",rate(arena?.roi)],["Aciertos / fallos",stats ? `${stats.wins} / ${stats.losses}`:"—"],
        ["Acierto",stats && stats.wins+stats.losses ? rate(stats.wins/(stats.wins+stats.losses)): "—"],
        ["Pendientes",stats?.pending ?? "—"],["Abstenciones",stats?.abstentions ?? "—"],["Volumen",eur(stats?.volume)],
        ["Puesto por beneficio en Arena",stats?.rank ?? "Sin evidencia"],
      ]}/>
      <section className={panel}><h2 className="mb-2 font-semibold">Evolución de capital</h2>
        <Series sets={[{name:"Capital virtual",points:stats?.curve ?? []}]}/>
        <p className="text-sm text-slate-400">Supervisor · {supervisor ? SUPERVISOR_STATE_LABELS[supervisor.state] : "Sin evaluación"}
          {arena?.supervisor_score != null && " · Evidencia ajustada "+arena.supervisor_score.toFixed(2)}</p>
      </section>
      <details className={panel}><summary className="cursor-pointer">Configuración completa v{config.version}</summary>
        <pre className="mt-2 overflow-auto text-xs">{JSON.stringify(config,null,2)}</pre></details>
    </>}
    {tab==="operations" && <>
      <Metrics items={[
        ["Aciertos / fallos",stats ? `${stats.wins} / ${stats.losses}` : "—"],
        ["Acierto",stats && stats.wins+stats.losses ? rate(stats.wins/(stats.wins+stats.losses)) : "—"],
        ["Pendientes",stats?.pending ?? "—"],["Abstenciones",stats?.abstentions ?? "—"],
      ]}/>
      <Filters path={root} tab={tab} query={query} placeholder="ID del partido o mercado">
        <SelectField title="Decisión" name="decision" options={{"":"Todas",selected:"Selección",abstained:"Abstención"}} value={query.decision}/>
        <SelectField title="Resultado" name="result" options={{"":"Todos",pending:"Pendiente",won:"Acierto",lost:"Fallo",void:"Anulada"}} value={query.result}/>
        <SelectField title="Ordenar por" name="sort_by" options={{kickoff:"Inicio",stake:"Importe",profit:"Beneficio",odds:"Cuota"}} value={query.sort_by}/>
        <SelectField title="Orden" name="order" options={{desc:"Descendente",asc:"Ascendente"}} value={query.order}/>
      </Filters>
      {operations && <><History page={operations}/><Pager data={operations} path={root} query={query} label="decisiones"/></>}
    </>}
    {tab==="risk" && <>
      <Metrics items={[
        ["Disponible",eur(ledger?.available_cents)],["Comprometido",eur(ledger?.committed_cents)],
        ["Reservado",eur(ledger?.protected_reserve_cents)],["Exposición individual máxima",eur(stats?.max_stake)],
        ["Pico simultáneo",eur(stats?.peak_exposure)],["Drawdown",eur(arena?.max_drawdown_cents)],
        ["Drawdown porcentual",rate(stats?.drawdown_pct)],["Riesgo simulado de pérdidas",rate(arena?.simulated_loss_probability)],
        ["Ajuste al riesgo",arena?.risk_adjusted_return?.toFixed(2) ?? "—"],
      ]}/>
      <section className={panel}><h2 className="mb-2 font-semibold">Evolución del acierto observado</h2>
        {stats?.curve.some(p=>p.reliability!=null) ? <ol className="flex items-end gap-px h-32" aria-label="Acierto acumulado por liquidación">
          {stats.curve.map(p=><li key={p.at} className="flex-1 rounded-t bg-purple-400"
            style={{height:rate(p.reliability ?? 0).replace(",",".")}} title={`${formatMatchDateTime(p.at)} · ${rate(p.reliability)}`}/>)}
        </ol> : <p className="text-sm text-slate-400">Aún no hay evidencia liquidada.</p>}
      </section>
    </>}
    {coliseum && <section className={panel}>
      <h2 className="mb-2 font-semibold">El Coliseo</h2>
      <p className="my-2">{coliseum.rule}</p>
      <Metrics items={[
        ["Resultado liquidado · banca virtual",eur(coliseum.net)],["Vida de la banca",rate(coliseum.life)],
        ["Drawdown máximo",rate(coliseum.max_dd)],["Exposición media",rate(coliseum.exposure_mean)],
        ["Resultado esperado · estimación",eur(coliseum.estimate?.expected)],["P(ruina) · estimación",rate(coliseum.estimate?.ruin)],
        ["P(drawdown > 50 %) · estimación",rate(coliseum.estimate?.drawdown_risk)],
      ]}/>
      {coliseum.warning && <p className="mt-2 text-amber-300">{coliseum.warning}</p>}
      {coliseum.unavailable && <p className="text-sm text-slate-400">{coliseum.unavailable}</p>}
    </section>}
    {tab==="supervisor" && <section className={panel}>
      <h2 className="mb-2 font-semibold">Evaluaciones publicadas</h2>
      {!reports?.total && <p className="text-sm text-slate-400">Todavía no existen evaluaciones para este bot.</p>}
      {reports?.rows.map(r=><details key={r.run_at+r.report_type} className="border-t border-surface-border py-2">
        <summary>{formatMatchDateTime(r.run_at)} · {SUPERVISOR_STATE_LABELS[String(r.payload.state)] ?? "Informe estadístico"}</summary>
        <pre className="overflow-auto text-xs">{JSON.stringify(r.payload,null,2)}</pre>
      </details>)}
      {reports && <Pager data={reports} path={root} query={query} label="informes"/>}
    </section>}
    {tab==="evolution" && <>
      <section className={panel}><h2 className="mb-2 font-semibold">Genealogía</h2>
        {lineage?.chain.map(node=><p key={node.bot_id}><Link className="text-purple-200" href={botUrl(node.bot_id)}>
          #{node.bot_id} · {node.name}</Link> · Generación {node.generation}</p>)}
      </section>
      <section className={panel}><h2 className="mb-2 font-semibold">Cambios de estado</h2>
        {!states?.total && <p>Último estado conocido: {STATUS_LABELS[bot.status]} · {formatMatchDateTime(bot.status_changed_at)}.</p>}
        {states?.rows.map(s=><p key={s.id}>{formatMatchDateTime(s.at)} · {STATUS_LABELS[s.state] ?? s.state}</p>)}
        {states && states.total>0 && <Pager data={states} path={root} query={query} pageKey="state_page" sizeKey="state_size" label="cambios"/>}
      </section>
      <section className={panel}><h2 className="mb-2 font-semibold">Versiones</h2>
        {versions?.rows.map(v=><p key={v.id}>v{v.version} · {formatMatchDateTime(v.created_at)} · {v.reason ?? v.name}</p>)}
        {versions && <Pager data={versions} path={root} query={query} label="versiones"/>}
      </section>
    </>}
  </div>;
}
