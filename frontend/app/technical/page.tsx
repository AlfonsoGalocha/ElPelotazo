import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {Wrench} from "lucide-react";
import {apiFetch, getModelLearning, getOddsDiagnostics, getCompetitions, getPublicationCoverage, getCompetitionResearch} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {OpportunityDiagnosticsPanel} from "@/components/OfficialOpportunityPanel";
import "../opportunity-performance/strategies/lab.css";

const tabs = {status:"Estado del sistema",models:"Modelos y aprendizaje",research:"Investigación por competición",
  opportunities:"Diagnóstico de oportunidades",coverage:"Calidad y cobertura de datos"};
const box="rounded-xl border border-surface-border bg-card p-4 min-w-0";
const table="w-full text-left text-sm [&_td]:px-2 [&_td]:py-2 [&_th]:px-2 [&_th]:py-2 [&_tr]:border-b [&_tr]:border-surface-border";
const date = (value?:string|null) => value ? formatMatchDateTime(value) : "Sin registro";
const decimal = (n:number) => Number.isFinite(n) ? n.toFixed(3) : "—";

type Status = {database:string;scheduler_last_scan:string|null;scheduler_lab_recent:boolean|null;scheduler_last_ok:boolean|null;
  last_fixture_update:string|null;last_capture:string|null;last_training:string|null;last_settlement:string|null;
  capital_last_settlement:string|null;pending_lab_fixtures:number;recent_errors:{at:string;kind:string|null;scope:string|null}[];
  capital:{registered:number;processed:number;tickets:number;settled:number}};
type ModelRow=Awaited<ReturnType<typeof getModelLearning>>[number] & {
  experimental_capture_count?:number;
  experimental_research?:Record<string,{paired:number;settled:number;scores:Record<string,{brier:number;log_loss:number;ece:number}>}>;
  experimental_by_version?:Record<string,Record<string,{paired:number;settled:number;scores:Record<string,{brier:number;log_loss:number;ece:number}>}>>;
};

async function System() {
  const [health,info,odds]=await Promise.all([apiFetch<{status:string}>("/health").catch(()=>null),
    apiFetch<Status>("/technical/status").catch(()=>null),getOddsDiagnostics().catch(()=>null)]);
  const scheduler = !info || info.scheduler_lab_recent===null ? "Sin telemetría" :
    info.scheduler_lab_recent ? info.scheduler_last_ok ? "Escaneo reciente correcto" : "Escaneo reciente con error" : "Sin escaneo reciente";
  return <div className="grid gap-4 xl:grid-cols-2">
    <section className={box}><h2 className="font-semibold">Servicios y actividad</h2>
      <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
        {Object.entries({"Backend":health?.status==="ok" ? "Responde" : "No disponible","Base de datos":info?.database==="reachable" ? "Consulta verificada" : "Sin comprobar",
          "Scheduler · Laboratorio":scheduler,"Último escaneo":date(info?.scheduler_last_scan),"Última ingesta de fixtures":date(info?.last_fixture_update),
          "Última cuota persistida":date(odds?.most_recent_odds_recorded_at),"Último corte":date(info?.last_capture),"Última versión registrada":date(info?.last_training),
          "Última liquidación predictiva":date(info?.last_settlement),"Última liquidación de Capital":date(info?.capital_last_settlement),
          "Pendientes de corte (5 h)":info?.pending_lab_fixtures ?? "Sin telemetría"}).map(([label,value])=>
          <div className="rounded border border-surface-border p-2" key={label}><dt className="text-xs text-slate-400">{label}</dt><dd className="mt-1">{value}</dd></div>)}
      </dl>
    </section>
    <section className={box+" space-y-3"}><h2 className="font-semibold">Incidencias y seguimiento</h2>
      {info?.capital && <p className="text-sm">{info.capital.processed} de {info.capital.registered} escenarios con decisiones registradas · {info.capital.tickets} decisiones · {info.capital.settled} liquidaciones.</p>}
      <p className="text-xs text-slate-400">El estado del scheduler se mide por sus escaneos guardados. La fecha de versión corresponde al registro de entrenamiento.</p>
      <ul className="space-y-2 text-sm text-amber-300">{(info?.recent_errors ?? []).map((e,i)=><li key={i}>{date(e.at)} · {e.scope ?? "General"} · {e.kind ?? "Error sin clasificar"}</li>)}</ul>
      {info && !info.recent_errors.length && <p className="text-sm text-slate-400">Sin errores registrados en los últimos avisos del Laboratorio.</p>}
      <Link href="/technical?tab=models" className="text-sm text-accent">Consultar bloqueos y procedencia temporal →</Link>
    </section>
  </div>;
}

function Evidence({data}:{data:NonNullable<ModelRow["experimental_research"]>}) {
  return <ul className="my-2 space-y-1 text-xs">{Object.entries(data).flatMap(([market,e])=>
    Object.entries(e.scores).map(([name,s])=><li key={market+name}>{market} · {name} · {e.paired} pares · Brier {decimal(s.brier)} · Log Loss {decimal(s.log_loss)} · ECE {decimal(s.ece)}</li>))}</ul>;
}

async function Models({search}:{search:Record<string,string|undefined>}) {
  const [report,competitions]=await Promise.all([getModelLearning().catch(()=>null),getCompetitions().catch(()=>[])]);
  const codes=new Map(competitions.map(c=>[c.code,c.competition_scope]));
  const rows=(report ?? []) as ModelRow[];
  const state:Record<string,string>={no_titular:"Sin titular",insufficient_sample:"Muestra insuficiente",paired_evidence_available:"Comparación disponible"};
  const displayed=rows.filter(r=>(!search.competition||r.competition===search.competition) &&
    (!search.scope||codes.get(r.competition)===search.scope) && (!search.state||r.comparison_status===search.state));
  return <section className={box}>
    <h2 className="font-semibold">Versiones y validación prospectiva</h2>
    <form action="/technical" className="my-3 flex flex-wrap items-end gap-2 text-sm">
      <input type="hidden" name="tab" value="models"/>
      {([["competition","Competición",rows.map(r=>[r.competition,r.name])],["scope","Ámbito",[["primary","Principales"],["experimental","Experimentales"]]],
        ["state","Validación",Object.entries(state)]] as [string,string,string[][]][]).map(([key,title,options])=>
          <label key={key} className="grid gap-1">{title}<select name={key} defaultValue={search[key]??""} className="rounded border border-surface-border bg-surface-raised p-2">
            <option value="">Todas</option>{options.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>)}
      <button className="lab-apply">Aplicar</button>
    </form>
    {!report ? <p>No se pudo consultar el aprendizaje.</p> : <div className="overflow-auto"><ResponsiveTable className={table+" min-w-[900px]"}>
      <thead><tr>{["Competición","Ámbito","Titular","Candidato","Último entrenamiento (candidato)","Partidos nuevos","Capturas","Validación","Promoción"].map(x=><th key={x}>{x}</th>)}</tr></thead>
      <tbody>{displayed.map(row=><tr key={row.competition}>
        <td><details><summary className="cursor-pointer font-medium">{row.name}</summary>
          {row.titular?.certification === "inconsistent_training_cutoff" && <p className="text-amber-300">Procedencia temporal sin certificar.</p>}
          <p>Última jornada del candidato: {row.candidate?.last_round ?? "Sin certificar"}</p>
          <ul className="text-xs text-slate-300">{row.history.map(v=><li key={v.id}>#{v.id} · {v.state==="in_service"?"En servicio":v.state==="legacy"?"Heredada":"Sin promover"} · {date(v.created_at)}</li>)}</ul>
          {Object.entries(row.metrics).map(([market,m])=><p key={market} className="text-xs">{market} · {m.matches} partidos · Brier {decimal(m.titular.brier)} / {decimal(m.candidate.brier)} · Log Loss {decimal(m.titular.log_loss)} / {decimal(m.candidate.log_loss)}</p>)}
          {row.experimental_research && <Evidence data={row.experimental_research}/>}
          {Object.entries(row.experimental_by_version ?? {}).map(([id,e])=><details key={id}><summary>Versión #{id}</summary><Evidence data={e}/></details>)}
        </details></td>
        <td>{codes.get(row.competition)==="experimental"?"Experimental":"Principal"}</td>
        <td>{row.titular ? `#${row.titular.id}` : "—"}{row.titular?.certification==="inconsistent_training_cutoff" && <span className="block text-xs text-amber-300">Sin certificar</span>}</td>
        <td>{row.candidate?`#${row.candidate.id}`:"—"}</td><td>{date(row.candidate?.trained_at)}</td><td>{row.candidate?.new_fit_matches??"—"}</td>
        <td>{row.experimental_capture_count ?? "—"}</td><td>{state[row.comparison_status]}</td><td className="text-amber-300">Bloqueada</td>
      </tr>)}</tbody></ResponsiveTable>
      {!displayed.length && <p className="p-3 text-slate-400">Sin competiciones para los filtros seleccionados.</p>}</div>}
  </section>;
}

async function Research() {
  const results=await getCompetitionResearch().catch(()=>null);
  return <section className={box+" space-y-3"}><h2 className="font-semibold">Investigación por competición</h2>
    <p className="text-sm text-slate-400">Evaluación temporal de candidatos y capturas prospectivas por separado.</p>
    <div className="overflow-auto"><ResponsiveTable className={table+" min-w-[650px]"}>
      <thead><tr>{["Competición","Datos","Candidato","Evaluación temporal","Capturas","Finalizadas"].map(x=><th key={x}>{x}</th>)}</tr></thead>
      <tbody>{results?.map(row=><tr key={row.code}><td><details><summary className="cursor-pointer">{row.name}</summary>
        <ul className="my-2 text-xs">{row.seasons.map(s=><li key={s.season}>{s.season} · {s.finished} finalizados · {s.goals} con goles · {s.corners} con córners</li>)}</ul>
        <ul className="text-xs">{Object.entries(row.model?.validation?.metrics ?? {}).map(([market,m])=>{
          const v=m.calibrated??m.original;return <li key={market}>{market} · n={m.n} · Brier {decimal(v.brier)} · Log Loss {decimal(v.log_loss)} · ECE {decimal(v.ece)}</li>;
        })}</ul>
      </details></td><td>{row.seasons.length ? `${row.seasons.length} temporadas` : "Pendiente"}</td>
      <td>{row.model?`#${row.model.id}`:"—"}</td><td>{row.model?.validation?.evaluation_matches??"—"}</td><td>{row.captures}</td><td>{row.settled_captures}</td></tr>)}</tbody>
    </ResponsiveTable></div>
    {!results && <p>No se pudo cargar la investigación.</p>}
    <div className="flex flex-wrap gap-4 text-sm text-accent"><Link href="/model?tab=competiciones">Evaluaciones históricas y competiciones</Link>
      <Link href="/model?tab=versiones">Modelos y versiones</Link><Link href="/model?tab=fiabilidad-selector">Fiabilidad del selector y calibración</Link>
      <Link href="/technical?tab=models">Comparación titular y candidato</Link></div>
  </section>;
}

async function Coverage() {
  const [data,odds]=await Promise.all([getPublicationCoverage().catch(()=>null),getOddsDiagnostics().catch(()=>null)]);
  const corpus=data?.training_corpus;
  return <div className="grid gap-4 lg:grid-cols-2">
    <section className={box+" space-y-2"}><h2 className="font-semibold">Corpus y cobertura</h2>
      <p>Partidos de entrenamiento: {corpus?.finished_matches ?? "Sin datos"} · Con córners: {corpus?.matches_with_corners??"—"}</p>
      <p>Pronósticos históricos prepartido: {data?.historical_before_kickoff??"—"} · Cortes oficiales: {data?.official_captures??"—"}</p>
      <Link href="/model" className="text-sm text-accent">Métricas y evaluaciones completas →</Link>
    </section>
    <section className={box+" space-y-2"}><h2 className="font-semibold">Actualización de cuotas</h2>
      <p>Última persistencia: {date(odds?.most_recent_odds_recorded_at)}</p><p>Partidos programados con cuotas: {odds?.scheduled_matches_with_odds??"—"}</p>
      <ul className="max-h-64 overflow-auto text-sm text-slate-300">{odds?.latest_runs.map((r,i)=><li key={i}>{r.competition_code} · {date(r.finished_at)} · {r.error ? "Error de ingesta" : `${r.matched ?? "—"} asociados`}</li>)}</ul>
      <Link href="/settings" className="text-sm text-accent">Configuración y fuentes →</Link>
    </section>
  </div>;
}

export default function Technical({searchParams}:{searchParams:Record<string,string|undefined>}) {
  const tab=Object.hasOwn(tabs,searchParams.tab??"") ? searchParams.tab as keyof typeof tabs : "status";
  return <main className="lab-shell">
    <header className="lab-hero"><div className="lab-breadcrumb">Más</div><div className="lab-heading"><span className="lab-flask"><Wrench aria-hidden/></span>
      <div><h1>Administración técnica</h1><p>Operación, modelos y calidad de datos</p></div></div></header>
    <nav className="lab-secondary-nav" aria-label="Administración técnica">{Object.entries(tabs).map(([key,label])=>
      <Link key={key} href={`/technical?tab=${key}`} aria-current={tab===key?"page":undefined} prefetch={false}>{label}</Link>)}</nav>
    {tab==="status" && <System/>}{tab==="models" && <Models search={searchParams}/>}
    {tab==="research" && <Research/>}{tab==="coverage" && <Coverage/>}
    {tab==="opportunities" && <OpportunityDiagnosticsPanel embedded searchParams={searchParams as Parameters<typeof OpportunityDiagnosticsPanel>[0]["searchParams"]}/>}
  </main>;
}
