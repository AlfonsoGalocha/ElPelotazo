import Link from "next/link";
import {apiFetch} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {BAND_LABELS, STRATEGY_LABELS} from "./dashboard";

type Interval = [number, number] | null;
type Predictive = {events:number; matches:number; days:number; brier?:number; log_loss?:number; bias?:number;
  auc?:number; brier_delta?:number; log_loss_delta?:number; brier_interval?:Interval; log_loss_interval?:Interval};
type Selection = {id:string; strategy:string; band:string; cohort:string; scope:string; settlement_mode:string;
  matches:number; days:number; markets:string[]; competitions:string[]; period:string[]; state:string;
  roi:number|null; roi_interval?:Interval; paired_delta?:number; without_best_day?:number; coverage?:number;
  capital?:CapitalRow; payout:Record<string,number>};
type CapitalRow = {method:string; roi:number; net_profit_cents:number; max_drawdown_cents:number;
  volume_cents:number; peak_exposure_cents:number; net_vs_fixed_cents?:number; final_capital_cents:number};
type Overview = {
  at:string; state:string; inventory:Record<string,number> & {buckets:{lower:number; upper:number|null; count:number}[]};
  historical:{events:number; matches:number; days:number; incomplete_events:number; verified_events?:number};
  provenance_before?:{events:number;recovered:number;excluded:Record<string,number>};
  predictive:Record<string,Predictive>; selection_counts:Record<string,number>;
  candidates:Selection[]; equivalents:{id:string; representative:string}[];
  findings:{title:string; source:string; impact:string; evidence:string; state:string; next:string}[];
  experiment_counts:Record<string,number>; next_evaluation:string|null; january_review_at?:string|null;
  protocol_progress?: Record<string,{n:number;checkpoint:number|null}>;
};
type Segment = {dimension:string;segment:string;strategies:Record<string,Predictive>};
type Calibration = {family:string;model:number;corrected_model:number;policy:string;strategy:string;
  bins:{low:number; high:number; matches:number; events:number; days:number; probability:number; observed:number; interval:Interval}[]};
type Experiment = {id:number; starts_at:string; ends_at:string; matches:number; checkpoint:number|null; state:string;
  spec:{strategy:string; control:string; hypothesis:string; capital_engine:string; model:number; corrected_model:number;
    policy:string; baseline_only:boolean; min_days:number; min_matches:number; band:string; cohort:string; scope:string;
    settlement_mode:string; competitions:string[]; parameters:{stake_cents:number}; material_delta:number; alpha:number}};
type Capital = {strategy:string;band:string;cohort:string;scope:string;engine:string;rows:CapitalRow[]};
type Protocol = {id:string;starts_at:string;spec:{checkpoints:number[];confirmatory:number[];minimum_effective_days:number;
  look_alpha:number;engine:string;model_rule:string};progress:Record<string,{n:number;checkpoint:number|null;models:string[]}>;
  looks:{family:string;checkpoint:number;cutoff:string;tests:Record<string,{effective_days:number;adjusted_p:number;state:string}>}[];
  capital:Record<string,CapitalRow & {operations:number;pending:number;sample_size:number}>};
type Matrix = {anchor:string|null;total:number;options:{id:string;label:string;configs:number}[];
  rows:{id:string;label:string;configs:number;shared:number;shared_settled:number;dates:number;selections:number;returns:number|null;exposure:number|null}[]};
type Provenance = {match_id:number;market:string;reasons:string[]};
type Paged<T> = {total:number;page:number;size:number;rows:T[]};
const nf = new Intl.NumberFormat("es-ES");
const pf = new Intl.NumberFormat("es-ES",{style:"percent",maximumFractionDigits:2});
const cf = new Intl.NumberFormat("es-ES",{style:"currency",currency:"EUR"});
const num = (v?:number|null) => v == null ? "—" : nf.format(v);
const percent = (v?:number|null) => v == null ? "—" : pf.format(v);
const money = (v?:number|null) => v == null ? "—" : cf.format(v/100);
const score = (v?:number|null) => v == null ? "—" : v.toFixed(4).replace(".",",");
const interval = (v?:Interval, format=score) => v ? `${format(v[0])} a ${format(v[1])}` : "Muestra insuficiente";
const label = (v:string) => STRATEGY_LABELS[v] ?? v;

function Metrics({values}:{values:[string,string][]}) {
  return <dl className="research-metrics">{values.map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>;
}

function Scores({values}:{values:Record<string,Predictive>}) {
  return <div className="research-table" tabIndex={0} role="region" aria-label="Comparación predictiva emparejada">
    <table><thead><tr>{["Estrategia","Partidos","Brier","Log loss","Δ Brier","Intervalo Δ Brier","Δ Log loss","Intervalo Δ Log loss","Sesgo","AUC"].map(k=><th key={k} scope="col">{k}</th>)}</tr></thead>
    <tbody>{Object.entries(values).map(([strategy,row])=><tr key={strategy}><th scope="row">{label(strategy)}</th>
      <td>{num(row.matches)}</td><td>{score(row.brier)}</td><td>{score(row.log_loss)}</td><td>{score(row.brier_delta)}</td>
      <td>{interval(row.brier_interval)}</td><td>{score(row.log_loss_delta)}</td><td>{interval(row.log_loss_interval)}</td>
      <td>{percent(row.bias)}</td><td>{score(row.auc)}</td></tr>)}</tbody></table>
  </div>;
}

function SelectionCard({row}:{row:Selection}) {
  return <article className="research-card">
    <h3>{label(row.strategy)} · {row.band}</h3>
    <p>{row.scope === "primary" ? "Principales" : "Experimentales"} · {row.cohort.replaceAll("_"," ")} · {row.state}</p>
    <Metrics values={[["Partidos",num(row.matches)],["Fechas",num(row.days)],["ROI fijo",percent(row.roi)],
      ["Δ Brier",score(row.paired_delta)],["Intervalo del ROI",interval(row.roi_interval,percent)],
      ["ROI al excluir mejor fecha",percent(row.without_best_day)]]}/>
    <details><summary>Universo, cobertura y liquidación</summary>
      <p>{row.period.join(" a ")} · Cobertura {percent(row.coverage)}</p><p>{row.competitions.join(", ")}</p><p>{row.markets.join(", ")}</p>
      <p>{row.scope === "primary" || row.settlement_mode==="early_payout" ? "+2 goles cuando existe evidencia" : "Resultado final tradicional"}</p>
      {Object.keys(row.payout).length>0 && <p>{Object.entries(row.payout).map(([code,n])=>`${code.replaceAll("_"," ")} ${n}`).join(" · ")}</p>}
      {row.capital && <p>Referencia fija · Drawdown {money(row.capital.max_drawdown_cents)} · ROI {percent(row.capital.roi)}</p>}
      {row.capital && <p>El intervalo del importe fijo y la comparación predictiva favorecen el seguimiento. Falta validación independiente.</p>}
    </details>
  </article>;
}

function OverviewView({data}:{data:Overview}) {
  const count = data.inventory;
  return <>
    <section className="research-card research-lead">
      <p className="research-kicker">Supervisor científico</p><h2>{data.state}</h2>
      <p>{data.candidates.length ? "Candidaturas para investigación virtual." : "Ninguna configuración reúne los criterios de candidatura."}</p>
      <p>Última evaluación · {formatMatchDateTime(data.at)}</p>
      <Metrics values={[["Bots activos",num(count.active)],["Configuraciones distintas",num(count.distinct_configs)],
        ["Liquidaciones verificables únicas",num(count.prospective_events)],["Partidos históricos verificables",num(data.historical.matches)],
        ["Configuraciones con evidencia prospectiva",num(count.configurations_with_prospective)],
        ["Experimentos en validación",num(data.experiment_counts["en validación"])]]}/>
    </section>
    {data.candidates.length > 0 && <section><h2>Seguimiento virtual</h2><div className="research-grid">
      {data.candidates.map(row=><SelectionCard key={row.id} row={row}/>)}
    </div></section>}
    <section><h2>Hallazgos recientes</h2><div className="research-grid">
      {data.findings.map(row=><article key={row.title} className="research-card">
        <p className="research-kicker">{row.source} · {row.state}</p><h3>{row.title}</h3>
        <p>{row.evidence} {row.impact}</p><details><summary>Próximo paso</summary><p>{row.next}</p></details>
      </article>)}
    </div></section>
    <section className="research-card"><h2>Evolución de la investigación</h2>
      <Metrics values={Object.entries(data.experiment_counts).map(([key,v])=>[key,num(v)])}/>
      {data.next_evaluation && <p>Revisión integral de enero · {formatMatchDateTime(data.next_evaluation)}</p>}
      {data.january_review_at && <p>Revisión de enero registrada · {formatMatchDateTime(data.january_review_at)}</p>}
      {data.protocol_progress && <Metrics values={[
        ["Reloj acumulativo · predicción",num(data.protocol_progress.prediction?.n)],
        ["Reloj acumulativo · capital",num(data.protocol_progress.capital?.n)]]}/>}
      <Link href="/bot-center?tab=validation">Ver experimentos congelados</Link>
    </section>
  </>;
}

export default async function Research({view, section, cursor, family, anchor}:{view:string;section?:string;cursor?:string;family?:string;anchor?:string}) {
  const page = Math.max(1, Number.parseInt(cursor ?? "",10) || 1);
  const scope = section && ["selections","segments","calibration","capital","correlations","provenance"].includes(section) ? section : "predictive";
  const data = await apiFetch<Overview|null>("/bot-center/research").catch(()=>null);
  if (!data) return <p className="research-card" role="status">Evaluación científica aún no disponible.</p>;
  if (view === "conclusions") return <div className="research-stack"><OverviewView data={data}/></div>;
  if (view === "findings") return <div className="research-stack"><h2>Hallazgos e hipótesis</h2>
    {data.findings.map(r=><article className="research-card" key={r.title}><h3>{r.title}</h3><p>{r.source} · {r.evidence}</p>
      <p>{r.impact}</p><p>{r.state} · {r.next}</p></article>)}
    <Link href="/bot-center/senado">Consultar sesiones completas del Gran Senado</Link>
  </div>;
  const paged = view === "validation" ? "experiments" : scope;
  const filter = family ? `&family=${encodeURIComponent(family)}` : "";
  const list = ["predictive","capital","correlations"].includes(paged) ? null :
    await apiFetch<Paged<Selection|Segment|Calibration|Experiment|Provenance>>(`/bot-center/research?section=${paged}&page=${page}&size=12${filter}`).catch(()=>null);
  const capital = paged === "capital" ? await apiFetch<Capital>("/bot-center/research?section=capital").catch(()=>null) : null;
  const protocol = view === "validation" ? await apiFetch<Protocol>("/bot-center/research?section=protocol").catch(()=>null) : null;
  const anchorQuery = anchor ? `&anchor=${encodeURIComponent(anchor)}` : "";
  const matrix = paged==="correlations" ? await apiFetch<Matrix>(`/bot-center/research?section=correlations&page=${page}&size=12${anchorQuery}`).catch(()=>null) : null;
  return <div className="research-stack">
    <h2>{view==="validation" ? "Validación prospectiva" : "Configuraciones y evidencia"}</h2>
    {view!=="validation" && <nav className="research-links" aria-label="Dimensiones de investigación">
      {Object.entries({predictive:"Predicción",selections:"Selección",capital:"Gestión de capital",segments:"Segmentos",calibration:"Calibración",correlations:"Correlaciones",provenance:"Procedencia"}).map(([k,v])=>
        <Link key={k} aria-current={scope===k?"page":undefined} href={`?tab=research&section=${k}`}>{v}</Link>)}
    </nav>}
    {paged==="predictive" && <><section className="research-card"><h3>Evidencia disponible</h3>
      <Metrics values={[["Operaciones liquidadas brutas",num(data.inventory.settled_operations)],
        ["Eventos prospectivos únicos",num(data.inventory.prospective_events)],["Partidos prospectivos",num(data.inventory.prospective_matches)],
        ["Fechas prospectivas",num(data.inventory.days)],["Eventos históricos emparejados",num(data.historical.events)],["Eventos históricos verificados",num(data.historical.verified_events)],
        ["Eventos históricos incompletos",num(data.historical.incomplete_events)],["Universos de selección con 100 partidos",num(data.selection_counts.with_100)],
        ["Universos con ROI fijo positivo",num(data.selection_counts.positive_fixed)],["Universos redundantes exactos",num(data.selection_counts.redundant)],
        ["Signo opuesto entre mitades",num(data.selection_counts.inconsistent)],["Dependencia de la mejor fecha",num(data.selection_counts.concentrated)]]}/>
      <details><summary>Distribución por muestra prospectiva verificable</summary><Metrics values={data.inventory.buckets.map(b=>[
        b.upper==null ? `${b.lower} o más` : `${b.lower}–${b.upper}`,num(b.count)])}/></details>
      </section><section className="research-card"><h3>Comparación con el mercado sin margen</h3>
        <p>Pronósticos emparejados por captura, partido y mercado. Los intervalos son descriptivos y remuestrean fechas.</p>
        <Scores values={data.predictive}/></section></>}
    {paged==="selections" && list && (list.rows as Selection[]).map(row=><SelectionCard key={row.id} row={row}/>)}
    {paged==="segments" && list && (list.rows as Segment[]).map(row=><details className="research-card" key={row.dimension+row.segment}>
      <summary>{row.dimension} · {row.segment}</summary><Scores values={row.strategies}/></details>)}
    {paged==="calibration" && <nav className="research-links" aria-label="Familias de calibración">
      <Link href="?tab=research&section=calibration">Todas</Link>
      <Link href="?tab=research&section=calibration&family=corners">Córners</Link>
    </nav>}
    {paged==="calibration" && list && (list.rows as Calibration[]).map(row=><details className="research-card" key={JSON.stringify([row.family,row.model,row.corrected_model,row.policy,row.strategy])}>
      <summary>{row.family} · {label(row.strategy)} · modelo {row.model}/{row.corrected_model ?? "—"}</summary>
      <p>Política {row.policy}. Los intervalos dependen del número de fechas disponibles.</p>
      {row.bins.map(b=><div key={b.low}><h3>{percent(b.low)}–{percent(b.high)}</h3>
        <Metrics values={[["Probabilidad",percent(b.probability)],["Frecuencia",percent(b.observed)],["Partidos",num(b.matches)],
          ["Fechas",num(b.days)],["Intervalo observado",interval(b.interval,percent)]]}/></div>)}
    </details>)}
    {capital && <section className="research-card"><h3>Control de importe fijo</h3>
      <p>{label(capital.strategy)} · {BAND_LABELS[capital.band]} · {capital.cohort.replaceAll("_"," ")} · {capital.engine}</p>
      <div className="research-table" tabIndex={0} role="region" aria-label="Comparación de capital"><table><thead><tr>
        {["Método","Capital final","ROI","Drawdown","Volumen","Exposición máxima","Neto frente a fijo"].map(title=><th scope="col" key={title}>{title}</th>)}
      </tr></thead><tbody>{capital.rows.map(row=><tr key={row.method}><th scope="row">{row.method}</th><td>{money(row.final_capital_cents)}</td>
        <td>{percent(row.roi)}</td><td>{money(row.max_drawdown_cents)}</td><td>{money(row.volume_cents)}</td>
        <td>{money(row.peak_exposure_cents)}</td><td>{money(row.net_vs_fixed_cents)}</td></tr>)}</tbody></table></div>
      <Link href="/bot-center?tab=coliseum">Remuestreo y riesgo en Coliseo</Link>
    </section>}
    {matrix && <section className="research-card">
      <h3>Matriz de selecciones, retornos y exposición</h3>
      <p>Jaccard del conjunto de eventos. Pearson sobre eventos comunes con retorno registrado y exposición comprometida tras el lote. Las series constantes o con menos de tres pares se muestran sin coeficiente.</p>
      <form className="research-links" action="/bot-center">
        <input type="hidden" name="tab" value="research"/><input type="hidden" name="section" value="correlations"/>
        <label>Configuración de referencia <select name="anchor" defaultValue={matrix.anchor ?? ""} className="max-w-full bg-slate-900">
          {matrix.options.map(option=><option key={option.id} value={option.id}>{option.label} · #{option.id} ({option.configs} equivalentes)</option>)}
        </select></label><button type="submit">Comparar</button>
      </form>
      <div className="research-table" role="region" aria-label="Correlaciones" tabIndex={0}><table>
        <thead><tr>{["Configuración","Equivalentes","Eventos comunes","Liquidados comunes","Fechas","Jaccard","Retornos","Exposición"].map(title=><th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{matrix.rows.map(row=><tr key={row.id}><th scope="row">{row.label} · #{row.id}</th>
          <td>{num(row.configs)}</td><td>{num(row.shared)}</td><td>{num(row.shared_settled)}</td><td>{num(row.dates)}</td>
          <td>{percent(row.selections)}</td><td>{score(row.returns)}</td><td>{score(row.exposure)}</td></tr>)}</tbody>
      </table></div>
      <nav className="research-links" aria-label="Paginación de correlaciones">
        {page>1 && <Link href={`?tab=research&section=correlations&anchor=${matrix.anchor}&research_page=${page-1}`}>Anterior</Link>}
        {page*12<matrix.total && <Link href={`?tab=research&section=correlations&anchor=${matrix.anchor}&research_page=${page+1}`}>Siguiente</Link>}
      </nav>
    </section>}
    {paged==="provenance" && <section className="research-card"><h3>Auditoría de procedencia operativa</h3>
      <p>Un evento puede tener varios motivos de exclusión. Las referencias nuevas quedan enlazadas desde la decisión original.</p>
      <Metrics values={[["Eventos verificados",num(data.inventory.prospective_events)],
        ["Eventos excluidos",num(data.inventory.incomplete_operational_events)],
        ["Eventos con enlace explícito nuevo",num(data.inventory.linked_provenance_events)]]}/>
      {data.provenance_before && <details><summary>Auditoría del filtro anterior</summary>
        <p>{data.provenance_before.events} eventos aceptados · {data.provenance_before.recovered} recuperados.</p>
        <ul>{Object.entries(data.provenance_before.excluded).map(([reason,n])=><li key={reason}>{n} · {reason}</li>)}</ul>
      </details>}
      <ul>{(list?.rows as Provenance[] | undefined)?.map(row=><li key={row.match_id+row.market}>
        <Link href={`/matches/${row.match_id}`}>Partido {row.match_id}</Link> · {row.market} · {row.reasons.join("; ")}</li>)}</ul>
    </section>}
    {protocol && <section className="research-card">
      <h3>Protocolo por acumulación · {protocol.id}</h3>
      <p>Registrado {formatMatchDateTime(protocol.starts_at)} · {protocol.spec.engine}</p>
      <p>Checkpoints descriptivos {protocol.spec.checkpoints.join(" · ")}. Contrastes confirmatorios {protocol.spec.confirmatory.join(" · ")} con al menos {protocol.spec.minimum_effective_days} fechas efectivas, estabilidad, incertidumbre y ajuste de Holm.</p>
      <Metrics values={Object.entries(protocol.progress).map(([key,row])=>[
        key==="capital"?"Capital prospectivo":"Predicción prospectiva",
        `${row.n} liquidaciones · checkpoint ${row.checkpoint ?? "pendiente"}`])}/>
      <div className="research-table" role="region" aria-label="Capital prospectivo virtual" tabIndex={0}><table>
        <thead><tr>{["Método congelado","Liquidadas","Pendientes","Capital final","ROI","Drawdown","Exposición máxima"].map(title=><th key={title} scope="col">{title}</th>)}</tr></thead>
        <tbody>{Object.entries(protocol.capital).map(([name,row])=><tr key={name}><th scope="row">{name}</th>
          <td>{num(row.sample_size)}</td><td>{num(row.pending)}</td><td>{money(row.final_capital_cents)}</td><td>{percent(row.roi)}</td>
          <td>{money(row.max_drawdown_cents)}</td><td>{money(row.peak_exposure_cents)}</td></tr>)}</tbody>
      </table></div>
      {protocol.looks.length>0 && <details><summary>Contrastes registrados</summary>
        {protocol.looks.map(look=><p key={look.family+look.checkpoint}>{look.family} · {look.checkpoint} · {formatMatchDateTime(look.cutoff)} · {
          Object.entries(look.tests).map(([id,t])=>`${id} ${t.state}`).join(" · ")}</p>)}</details>}
    </section>}
    {paged==="experiments" && <h3>Experimentos anteriores · archivo</h3>}
    {paged==="experiments" && list && (list.rows as Experiment[]).map(row=><article className="research-card" key={row.id}>
      <h3>{row.spec.baseline_only ? "Control de mercado" : label(row.spec.strategy)} · {row.state}</h3><p>{row.spec.hypothesis}</p>
      <p>{formatMatchDateTime(row.starts_at)} — {formatMatchDateTime(row.ends_at)} · {row.matches} partidos · checkpoint {row.checkpoint ?? "pendiente"}</p>
      <details><summary>Protocolo congelado</summary>
        <p>{row.spec.band} · {row.spec.cohort.replaceAll("_"," ")} · {row.spec.competitions.join(", ")}</p>
        <p>Modelo {row.spec.model}/{row.spec.corrected_model ?? "—"} · {row.spec.policy} · {row.spec.capital_engine}</p>
        <p>Importe fijo {money(row.spec.parameters.stake_cents)} · Liquidación {row.spec.settlement_mode}</p>
        <p>Corte confirmatorio único. Mínimo {row.spec.min_matches} partidos y {row.spec.min_days} fechas. Diferencia material {score(row.spec.material_delta)} en Brier y ajuste de Holm.</p>
      </details>
    </article>)}
    {list && list.total>list.size && <nav className="research-links" aria-label="Paginación científica">
      {page>1 && <Link href={`?tab=${view}&section=${scope}&research_page=${page-1}${filter}`}>Anterior</Link>}
      <span>{page} / {Math.ceil(list.total/list.size)}</span>
      {page*list.size<list.total && <Link href={`?tab=${view}&section=${scope}&research_page=${page+1}${filter}`}>Siguiente</Link>}
    </nav>}
  </div>;
}
