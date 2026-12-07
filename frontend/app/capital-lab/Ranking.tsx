"use client";

import {EarlyPayoutSummary, SettlementDetailsText} from "@/components/LabSettlement";

import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import {useEffect, useState} from "react";
import {formatMatchDateTime} from "@/lib/dates";
import CapitalCurve from "./CapitalCurve";
import {bandLabel, money, rate, METHOD_LABELS, STRATEGY_LABELS, panel, input, type CapitalReport,
  type CapitalSummary, type CapitalTicket, type Search} from "./dashboard";

const metricLabels: Record<string,string> = {
  growth:"Crecimiento ajustado", efficiency:"Eficiencia emparejada", protection:"Protección",
  robustness:"Robustez", opportunities:"Aprovechamiento", consistency:"Consistencia", liquidity:"Liquidez",
};
const categories: Record<string,string> = {
  general:"Mejor equilibrio general", growth:"Mayor crecimiento", protection:"Mejor protección",
  efficiency:"Mayor eficiencia", consistency:"Mayor consistencia", robustness:"Mejor resistencia",
  pareto:"Frontera de Pareto",
};
const families: Record<string,string> = {
  fixed:"Importe fijo", percent:"Porcentaje", reinvestment:"Reinversión", reserve:"Reserva",
  kelly:"Kelly", optimal_fraction:"Óptima matemática", cai:"CAI",
};
const defaults = [25,20,20,15,10,5,5];
const decimal = new Intl.NumberFormat("es-ES", {maximumFractionDigits:2});
const number = (value:number|null|undefined) => value == null ? "No evaluable" : decimal.format(value);
type Row = {
  id:string; strategy:string; band:string; method:string; family:string; eligible:boolean;
  grade:{lower:number; upper:number; coverage:number};
  scores:Record<string,number|null>; reasons:string[]; sensitivity:[number,number] | null;
  equivalent:number; related:string[]; pareto:boolean;
  risk:{paths:number;probability_loss:number;cvar_5:number;stress_probability_loss:number;stress_cvar_5:number;stress:Record<string,{probability_loss:number;cvar_5:number}>}|null;
  control:{volume_cents:number;peak_exposure_cents:number;selections:number;uniform_roi:number;delta_roi:number}|null;
  metrics:CapitalSummary & {peak_exposure_cents:number; inherited_settled:number; inherited_pending:number; opening_committed_cents:number; opportunities:number};
  confidence:{sample:number; days:number; hit_interval:[number,number]|null};
  evidence?:{status:string;ledger_settled:number;supervisor?:{n:number;bot_id:number;state:string}|null};
};
type RankingTicket = CapitalTicket & {inherited?:boolean};
type Detail = {
  curve:{at:string;equity_cents:number;cash_cents:number;committed_cents:number;kind:string}[];
  tickets:RankingTicket[];
};
type Result = {
  top:Row[]; rows:Row[]; detail:Detail|null; weights:Record<string,number>;
  start:string; end:string; mode:string; method_version:string; engine_version?:string; evaluated:number; eligible:number;
  pareto_count:number; page:number; pages:number; total:number; max_profit:Row|null; max_profit_reference:Row|null;
};

const name = (row:Row) => METHOD_LABELS[row.method] ?? row.method;
const strategyName = (row:Row) => STRATEGY_LABELS[row.strategy] ?? row.strategy;

function Evidence({row}: {row:Row}) {
  const {sample,days,hit_interval} = row.confidence;
  const level = sample === 0 ? "Sin muestra" : sample < 30 || days < 5 ? "Muestra reducida" : sample < 100 || days < 10 ? "Muestra moderada" : "Muestra amplia";
  const status = row.evidence?.status === "validated" ? "Validación prospectiva del Supervisor"
    : row.evidence?.status === "preliminary" ? "Evidencia prospectiva preliminar" : "Evidencia retrospectiva";
  return <p className="capital-note">{status} · {level} · {sample} liquidadas en {days} días
    {hit_interval && <> · Intervalo nominal de acierto {rate(hit_interval[0])}–{rate(hit_interval[1])}</>}
    {!!row.evidence?.ledger_settled && <> · Ledger prospectivo {row.evidence.ledger_settled}</>}
    {row.evidence?.supervisor && <> · Bot #{row.evidence.supervisor.bot_id} · {row.evidence.supervisor.n} liquidadas</>}
  </p>;
}

function Breakdown({row, weights}: {row:Row; weights:Result["weights"]}) {
  return <details>
    <summary className="cursor-pointer">Puntuación, riesgos y limitaciones</summary>
    <dl className="mt-2 grid grid-cols-2 gap-2 text-xs">
      {Object.entries(metricLabels).map(([key,label]) => <div key={key}>
        <dt>{label} · {weights[key]} %</dt><dd>{number(row.scores[key])}</dd>
      </div>)}
      <div><dt>Probabilidad simulada de pérdida</dt><dd>{row.risk ? rate(row.risk.probability_loss) : "No evaluable"}</dd></div>
      <div><dt>CVaR del 5 %</dt><dd>{row.risk ? rate(row.risk.cvar_5) : "No evaluable"}</dd></div>
      <div><dt>Pérdida en estrés</dt><dd>{row.risk ? rate(row.risk.stress_probability_loss) : "No evaluable"}</dd></div>
      <div><dt>CVaR en estrés</dt><dd>{row.risk ? rate(row.risk.stress_cvar_5) : "No evaluable"}</dd></div>
      <div><dt>ROI uniforme emparejado</dt><dd>{row.control ? rate(row.control.uniform_roi) : "No evaluable"}</dd></div>
      <div><dt>Posición al variar pesos</dt><dd>{row.sensitivity ? row.sensitivity.join("–") : "No evaluable"}</dd></div>
    </dl>
    {row.risk && <p className="capital-note">Estrés por tope de acierto y probabilidad de pérdida · {Object.entries(row.risk.stress)
      .map(([level, stress])=>level + " % → " + rate(stress.probability_loss)).join(" · ")}</p>}
    {!!row.related.length && <p className="capital-note">Variantes con importes equivalentes · {row.related.map(id=>{
      const [strategy,band,method] = id.split(":");
      return (STRATEGY_LABELS[strategy]??strategy) + " · " + bandLabel(band) + " · " + (METHOD_LABELS[method]??method);
    }).join(" / ")}</p>}
    {!!row.reasons.length && <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-400">
      {row.reasons.map(reason => <li key={reason}>{metricLabels[reason] ? "Componente débil · " + metricLabels[reason] : reason}</li>)}
    </ul>}
  </details>;
}

function Details({data,onClose}: {data:Result; onClose:()=>void}) {
  const [offset,setOffset] = useState(0);
  const row = data.rows[0];
  const detail = data.detail;
  if (!row || !detail) return null;
  const initial = row.metrics.initial_capital_cents;
  let previous = initial;
  const chart = detail.curve.filter(p => p.kind === "settlement").map(p => {
    const point = {at:p.at, equity_cents:p.equity_cents, before_cents:previous, kind:"settlement"};
    previous = p.equity_cents;
    return point;
  });
  const report = {summary:row.metrics, chart_curve:chart, chart_clock:"adaptive_historical"} satisfies Pick<CapitalReport,"summary"|"chart_curve"|"chart_clock">;
  return <section className={panel} aria-label="Simulación de la combinación">
    <div className="flex items-start justify-between gap-3">
      <h3>{strategyName(row)} · {bandLabel(row.band)} · {name(row)}</h3>
      <button className={input} onClick={onClose}>Cerrar simulación</button>
    </div>
    <p className="capital-note">Banca de apertura {money(initial)} · Banca de cierre {money(row.metrics.final_capital_cents)}
      {" · "}Compromiso heredado {money(row.metrics.opening_committed_cents)} · Liquidaciones heredadas {row.metrics.inherited_settled}</p>
    <CapitalCurve report={report}/>
    <EarlyPayoutSummary stats={row.metrics.early_payout}/>
    <div className="capital-table-scroll">
      <ResponsiveTable mode="cards" primary="0,3,5,6" className="capital-data-table">
        <thead><tr>{["Partido","Decisión","Liquidación","Mercado","Cuota","Importe","Estado","Beneficio"].map(label=><th key={label}>{label}</th>)}</tr></thead>
        <tbody>{detail.tickets.slice(offset,offset+20).map(t => <ResponsiveRow key={t.match_id}>
          <td>{t.match}{t.inherited && " · Heredada"}</td><td>{formatMatchDateTime(t.decision_at)}</td>
          <td>{t.settled_at ? formatMatchDateTime(t.settled_at) : "—"}</td><td>{t.early_payout_evidence ? <details><summary className="cursor-pointer">{t.market}</summary>
            <SettlementDetailsText ticket={t}/></details> : t.market}</td><td>{t.price}</td>
          <td>{money(t.stake_cents)}</td><td>{{won:"Ganada", lost:"Perdida", pending:"Pendiente", abstained:"Abstención", void:"Anulada"}[t.status] ?? t.status}</td>
          <td>{money(t.profit_cents)}</td>
        </ResponsiveRow>)}</tbody>
      </ResponsiveTable>
    </div>
    {detail.tickets.length > 20 && <div className="flex gap-2">
      <button className={input} disabled={!offset} onClick={()=>setOffset(offset-20)}>Anterior</button>
      <button className={input} disabled={offset+20>=detail.tickets.length} onClick={()=>setOffset(offset+20)}>Siguiente</button>
    </div>}
  </section>;
}

export default function Ranking({search}: {search:Search}) {
  const [mode,setMode] = useState("independent");
  const [category,setCategory] = useState("general");
  const [family,setFamily] = useState("");
  const [grouped,setGrouped] = useState(true);
  const [draft,setDraft] = useState(defaults.map(String));
  const [weights,setWeights] = useState(defaults.join(","));
  const [page,setPage] = useState(1);
  const [result,setResult] = useState<Result|null>(null);
  const [loading,setLoading] = useState(true);
  const [error,setError] = useState("");
  const [detail,setDetail] = useState<string|null>(null);
  const [simulation,setSimulation] = useState<Result|null>(null);
  const [simulationError,setSimulationError] = useState("");
  const capital = Number(search.initial_capital_eur);
  const period = search.period ?? "season";
  const base = new URLSearchParams({
    period, scope:search.scope ?? "primary", market_scope:search.market_scope ?? "all", mode, weights,
    initial_capital_cents:String(Number.isFinite(capital) && capital>0 ? Math.round(capital*100) : 30000),
  });
  if (search.settlement_mode === "early_payout") base.set("settlement_mode", search.settlement_mode);
  if (period === "round" && search.round_number) base.set("round_number",search.round_number);
  if (search.competition) base.set("competition",search.competition);
  if (search.date_from && (period==="date" || period==="custom")) base.set("date_from",search.date_from);
  if (search.date_to && period==="custom") base.set("date_to",search.date_to);
  const common = base.toString();
  const query = common + "&" + new URLSearchParams({category, family, grouped:String(grouped), page:String(page)});
  useEffect(()=>{
    const controller = new AbortController();
    setLoading(true);
    setError("");
    fetch("/capital-lab/ranking?"+query,{signal:controller.signal})
      .then(async response=>{
        const body = await response.json();
        if (!response.ok) throw new Error(typeof body.detail==="string" ? body.detail : "Filtros de clasificación inválidos.");
        if (!controller.signal.aborted) setResult(body);
      })
      .catch(e=>{if (!controller.signal.aborted) setError(e.message);})
      .finally(()=>{if (!controller.signal.aborted) setLoading(false);});
    return ()=>controller.abort();
  },[query]);
  useEffect(()=>{
    const controller = new AbortController();
    if (detail) fetch("/capital-lab/ranking?"+common+"&detail="+encodeURIComponent(detail), {signal:controller.signal})
      .then(async response=>{
        if (!response.ok) throw new Error("No se pudo consultar la simulación del periodo.");
        const data = await response.json();
        if (!controller.signal.aborted) setSimulation(data);
      }).catch(e=>{if (!controller.signal.aborted) setSimulationError(e.message);});
    return ()=>controller.abort();
  },[detail,common]);
  const change = () => {setPage(1); setDetail(null); setSimulation(null);};
  const open = (id:string) => {setSimulation(null); setSimulationError(""); setDetail(id);};
  const validWeights = draft.every(value=>/^\d+$/.test(value)) && draft.reduce((sum,w)=>sum+Number(w),0)===100;
  return <section id="clasificacion" className={panel} aria-labelledby="ranking-title">
    <h2 id="ranking-title" className="mb-1 text-base font-semibold">Clasificación de gestión de capital</h2>
    <p className="capital-note">Evalúa las ocho estrategias, los seis rangos y todos los métodos compatibles con los filtros de periodo, competición y mercado.</p>
    <label className="mt-2 inline-flex items-center gap-2">Banca del periodo
      <select className={input} value={mode} onChange={event=>{change();setMode(event.target.value);}}>
        <option value="independent">Comparación independiente</option><option value="accumulated">Evolución acumulada</option>
      </select>
    </label>
    {loading && <p role="status" className="capital-note">Actualizando clasificación…</p>}
    {error && <p role="alert" className="capital-note">{error}</p>}
    {result && !error && <>
      <p className="capital-note">{result.evaluated} combinaciones evaluadas · {result.eligible} con muestra clasificable ·
         {" "}{formatMatchDateTime(result.start)} a {formatMatchDateTime(result.end)} · {result.method_version}{result.engine_version ? ` · ${result.engine_version}` : ""}</p>
      <p className="capital-note">Pertenencia por inicio del partido. El cierre deja abiertas las operaciones pendientes.
        {result.mode==="accumulated" ? " La banca arrastra las decisiones previas y contabiliza sus liquidaciones dentro del intervalo."
          : " Cada combinación parte de la banca configurada desde su primera decisión incluida."}</p>
      {result.top.length ? <div className="capital-observed">
        {result.top.map((row,index)=><article className="capital-observed-card" key={row.id}><div>
          <h3>#{index+1} · {strategyName(row)}</h3>
          <p>{bandLabel(row.band)} · {name(row)}</p>
          <strong>{number(row.grade.lower)} / 100</strong>
          <p>Intervalo de puntuación {number(row.grade.lower)}–{number(row.grade.upper)} · Cobertura {row.grade.coverage} %</p>
          <p>{money(row.metrics.initial_capital_cents)} → {money(row.metrics.final_capital_cents)} · Neto {money(row.metrics.net_profit_cents)} · ROI {rate(row.metrics.roi)}</p>
          <p>{row.metrics.wins} aciertos · {row.metrics.losses} fallos · {rate(row.confidence.sample ? row.metrics.wins/row.confidence.sample : null)}
            {" · "}{row.metrics.abstained} abstenciones</p>
          <p>Drawdown {rate(row.metrics.max_drawdown_pct)} · Volumen {money(row.metrics.volume_cents)} · Pico {money(row.metrics.peak_exposure_cents)}</p>
          {row.equivalent > 1 && <p>{row.equivalent} combinaciones equivalentes</p>}
          <p className="capital-note">Mayor aporte · {Object.entries(row.scores)
            .filter(([,score])=>score!=null)
            .sort(([k1,s1],[k2,s2])=>(s2??0)*result.weights[k2]-(s1??0)*result.weights[k1])
            .slice(0,2).map(([key])=>metricLabels[key]).join(" · ")}</p>
          <Evidence row={row}/>
          <Breakdown row={row} weights={result.weights}/>
          <button type="button" className={input+" mt-2"} onClick={()=>open(row.id)}>Abrir simulación</button>
        </div></article>)}
      </div> : <p className="capital-note">Este periodo aún carece de liquidaciones clasificables.</p>}
      {result.max_profit && <p className="capital-note">Mayor beneficio absoluto · {strategyName(result.max_profit)} · {bandLabel(result.max_profit.band)}
        {" · "}{name(result.max_profit)} · {money(result.max_profit.metrics.net_profit_cents)}</p>}
      {result.max_profit_reference && result.max_profit_reference.id !== result.max_profit?.id &&
        <p className="capital-note">Mayor beneficio entre las referencias incluyendo ajuste retrospectivo · {name(result.max_profit_reference)}
          {" · "}{money(result.max_profit_reference.metrics.net_profit_cents)}</p>}
      <details className="mt-3" open={detail ? true : undefined}>
        <summary className="cursor-pointer">Clasificación completa y pesos</summary>
        <div className="my-2 flex flex-wrap gap-2">
          <label>Clasificación <select className={input} value={category} onChange={event=>{change();setCategory(event.target.value);}}>
            {Object.entries(categories).map(([key,label])=><option key={key} value={key}>{label}</option>)}
          </select></label>
          <label>Familia <select className={input} value={family} onChange={event=>{change();setFamily(event.target.value);}}>
            <option value="">Todas</option>{Object.entries(families).map(([key,label])=><option key={key} value={key}>{label}</option>)}
          </select></label>
          <label className="flex items-center gap-1"><input type="checkbox" checked={grouped} onChange={event=>{change();setGrouped(event.target.checked);}}/> Agrupar resultados equivalentes</label>
        </div>
        <p className="capital-note">Frontera de Pareto: {result.pareto_count} combinaciones por crecimiento y drawdown. El Top 3 general usa todo el catálogo.</p>
        <details><summary className="cursor-pointer">Editar pesos experimentales</summary>
          <div className="my-2 grid gap-2 sm:grid-cols-4">
            {Object.entries(metricLabels).map(([key,label],i)=><label key={key} className="text-xs">{label}
              <input className={input+" block w-24"} type="number" min={0} max={100} value={draft[i]} onChange={event=>{
                setDraft(values=>values.map((value,j)=>j===i?event.target.value:value));
              }}/>
            </label>)}
          </div>
          <button type="button" className={input} disabled={!validWeights} onClick={()=>{change();setWeights(draft.join(","));}}>Aplicar pesos</button>
          {!validWeights && <p className="capital-note">Usa pesos enteros que sumen 100.</p>}
          <p className="capital-note">Las métricas ausentes mantienen un intervalo de puntuación. El orden usa el límite inferior. La sensibilidad varía un peso un 20 % y renormaliza.</p>
        </details>
        <div className="capital-table-scroll">
          <ResponsiveTable mode="cards" primary="0,1,2,3,4,8" className="capital-data-table">
            <thead><tr>{["Estrategia","Cuota","Método","Puntos","Neto","ROI","Drawdown","Liquidadas","Simulación"].map(h=><th key={h}>{h}</th>)}</tr></thead>
            <tbody>{result.rows.map(row=><ResponsiveRow key={row.id}>
              <td>{strategyName(row)}</td><td>{bandLabel(row.band)}</td><td>{name(row)}{row.equivalent>1 && " ×"+row.equivalent}</td>
              <td>{row.eligible ? number(row.grade.lower)+"–"+number(row.grade.upper) : "No clasificable"}</td>
              <td>{money(row.metrics.net_profit_cents)}</td><td>{rate(row.metrics.roi)}</td>
              <td>{rate(row.metrics.max_drawdown_pct)}</td><td>{row.confidence.sample}</td>
              <td><button className={input} type="button" onClick={()=>open(row.id)}>Abrir</button></td>
            </ResponsiveRow>)}</tbody>
          </ResponsiveTable>
        </div>
        <nav className="my-2 flex items-center gap-2" aria-label="Paginación de clasificación">
          <button className={input} disabled={result.page<=1 || loading} onClick={()=>setPage(result.page-1)}>Anterior</button>
          <span>Página {result.page} de {result.pages} · {result.total} filas</span>
          <button className={input} disabled={result.page>=result.pages || loading} onClick={()=>setPage(result.page+1)}>Siguiente</button>
        </nav>
      </details>
    </>}
    {detail && !simulation && <p role="status" className="capital-note">{simulationError || "Cargando simulación del periodo…"}</p>}
    {detail && simulation && <Details key={detail} data={simulation} onClose={()=>setDetail(null)}/>}
  </section>;
}
