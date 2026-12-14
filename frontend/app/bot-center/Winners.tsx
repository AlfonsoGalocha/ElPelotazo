import {Crown, Medal, Shield, Trophy} from "lucide-react";
import Link from "next/link";
import {apiFetch} from "@/lib/api";
import {BAND_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, STRATEGY_LABELS, type Query} from "./dashboard";
import WinnersRefresh from "./WinnersRefresh";
import "./winners.css";

const periods = {weekend:"Último fin de semana",week:"Semana",last_week:"Semana anterior",historical:"Histórico"};
const modes = {general:"General ajustada al riesgo",profit:"Mayor beneficio observado",efficiency:"Eficiencia del capital · ROI",
  defensive:"Comportamiento defensivo",risk:"Por categoría de riesgo",strategy:"Por estrategia predictiva"};
const categories = {legionarios:"Legionarios",gladiadores:"Gladiadores",campeones:"Campeones",kamikazes:"Kamikazes"};
const confidence = {simulated:"Simulación histórica",observed:"Solo liquidaciones anuladas",provisional:"Muestra provisional",
  observation:"Candidato en observación",validated:"Bot validado por el Supervisor"};
const scopes:Record<string,string> = {main:"Principales",experimental:"Experimentales",all:"Todas las competiciones",individual:"Competiciones seleccionadas"};
const components:Record<string,string> = {profit:"Beneficio relativo",growth:"Crecimiento",efficiency:"Eficiencia",protection:"Protección",robustness:"Robustez",consistency:"Consistencia"};
type PeriodName = keyof typeof periods;
type Mode = keyof typeof modes;
type Member = {id:number;name:string;correlation?:number};
type Bot = Member & {
  strategy:string;method:string;method_params:Record<string,number|string>;stake_rule:string;band:string;market_scope:string;competition_scope:string;competition_codes:string[];
  config_versions:number;initial_capital_cents:number;opening_cents:number;closing_cents:number;profit_cents:number;
  attributed_final_cents:number;pending_opening_cents:number;pending_closing_cents:number;reserve_cents:number;cash_closing_cents:number;
  carried_open_count:number;open_count:number;coverage_start:string;last_match:string;first_match:string;last_settled:string;late_settlements:number;
  growth:number|null;roi:number|null;hit_rate:number|null;wins:number;losses:number;voids:number;settled:number;valid_settlements:number;
  max_drawdown:number|null;max_drawdown_cents:number;current_drawdown:number|null;peak_exposure:number;
  peak_committed_cents:number;mean_exposure:number;stability:number|null;consistency:number|null;without_best_day_cents:number;
  best_day_profit_cents:number;matches:number;days:number;score:number|null;confidence:keyof typeof confidence;
  risk_category:keyof typeof categories; supervisor_state:string|null;supervisor_at:string|null;z_full:number|null;
  equivalent_count:number;equivalent_bots:Member[];configuration_peers:Member[];correlated_bots:Member[];position:number;tied:boolean;near:boolean;
  components:Record<string,number|null>; score_contributions:Record<string,number>;
  source:"observed"|"replay";replay_config_id?:number;replay_config_version?:number;
  no_corners:boolean;
  book_profit_cents:number;book_growth:number|null;late_profit_cents:number;carry_profit_cents:number;reconciliation_cents:number;
  estimated_risk:null|{loss_probability:number|null;ruin_probability:number|null;heavy_drawdown_probability:number|null;
    arena_at:string|null;bootstrap_at:string|null};
};
type InsufficientBot = Member & {strategy:string;valid_settlements:number};
type Period = {eligible:number;insufficient:number;insufficient_page:number;insufficient_rows:InsufficientBot[];start:string|null;end:string;in_progress?:boolean;bots:number;settlements:number;winner:Bot|null;category_leaders:Partial<Record<keyof typeof categories,Bot>>;
  strategy_leaders:Record<string,Bot>;total:number;page:number;page_size:number;rows:Bot[]};
type CalendarOption = {start:string;end:string};
type Report = {computed_at:string;last_settlement_at:string|null;update_status:string;weights:Record<string,number>;min_settlements:number;
  periods:Partial<Record<PeriodName,Period>>;
  calendar:{week:CalendarOption[];weekend:CalendarOption[]};
  coverage?:{archive_start:string|null;reconstruction_start:string|null;archive_captures:number;configurations_considered:number;
    engine:string;excluded:Record<string,number>} };

const money = new Intl.NumberFormat("es-ES",{style:"currency",currency:"EUR"});
const num = new Intl.NumberFormat("es-ES");
const pct = new Intl.NumberFormat("es-ES",{style:"percent",maximumFractionDigits:2});
const scoreFmt = new Intl.NumberFormat("es-ES",{minimumFractionDigits:2,maximumFractionDigits:2});
const dateFmt = new Intl.DateTimeFormat("es-ES",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Madrid"});
const calendarFmt = new Intl.DateTimeFormat("es-ES",{dateStyle:"medium",timeZone:"UTC"});
const calendarDate = (day:string) => calendarFmt.format(new Date(day));
const calendarSelection = (value:string|undefined, weekday:number) => {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value < "1900-01-01") return undefined;
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0,10) !== value || parsed.getUTCDay() !== weekday) return undefined;
  const today = new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Madrid",dateStyle:"short"}).format(new Date());
  return value <= today ? value : undefined;
};
const eur = (v:number) => money.format(v/100);
const percent = (v:number|null) => v == null ? "—" : pct.format(v);
const score = (v:number|null) => v == null ? "—" : scoreFmt.format(v);
const date = (v:string|null) => v ? dateFmt.format(new Date(v)) : "—";
const sign = (v:number|null) => v && v > 0 ? "win-positive" : v && v < 0 ? "win-negative" : undefined;
const marketLabel = (v:string) => v==="all" ? "Con córners" : MARKET_SCOPE_LABELS[v] ?? v;
const own = <T extends object>(obj:T,value:string|undefined):value is keyof T & string => !!value && Object.hasOwn(obj,value);

function rankingUrl(period:PeriodName, query:Query={}) {
  const params = new URLSearchParams({tab:"winners",winner_period:period});
  for (const [k,v] of Object.entries(query)) if (v !== undefined && v !== "") params.set(k,v);
  return `/bot-center?${params}#ranking-${period}`;
}

function PeriodRange({data,period}:{data:Period;period:PeriodName}) {
  const end=period!=="historical" ? new Date(Date.parse(data.end)-60000).toISOString() : data.end;
  return <p className="win-range">{date(data.start)} → {date(end)}</p>;
}

function BotLink({bot}:{bot:Member}) {
  return <Link href={`/bot-center/bots/${bot.id}`} prefetch={false}>{bot.name} <span>#{bot.id}</span></Link>;
}

function Groups({bot}:{bot:Bot}) {
  if (!bot.equivalent_count && !bot.correlated_bots.length && !bot.configuration_peers.length) return null;
  return <details className="win-groups"><summary>
    {bot.equivalent_count ? `${bot.equivalent_count + 1} bots equivalentes` : "Comportamiento similar"}
  </summary>
    {!!bot.equivalent_bots.length && <ul aria-label="Bots equivalentes">
      {bot.equivalent_bots.map(member=><li key={member.id}><BotLink bot={member}/></li>)}
    </ul>}
    {!!bot.configuration_peers.length && <div>
      <p>Configuración equivalente con otra trayectoria</p>
      <ul>{bot.configuration_peers.map(member=><li key={member.id}><BotLink bot={member}/></li>)}</ul>
    </div>}
    {!!bot.correlated_bots.length && <div>
      <p>{bot.correlated_bots.length} bots con retornos correlacionados</p>
      <ul>{bot.correlated_bots.map(member=><li key={member.id}><BotLink bot={member}/> · r = {score(member.correlation ?? null)}</li>)}</ul>
    </div>}
  </details>;
}

function shortMethod(bot:Bot) {
  const params=bot.method_params;
  if (bot.method==="percent") return `Proporcional ${percent(Number(params.fraction))}`;
  if (bot.method==="fixed") return `Fijo ${eur(Number(params.stake_cents))}`;
  if (bot.method==="kelly") return params.profile==="prudente" ? "Kelly prudente" : "Kelly moderado";
  if (bot.method==="cai") {
    const policy=typeof params.policy==="string" ? params.policy : ["prudente","equilibrada","intensiva"][Number(params.profile)];
    return policy ? `CAI ${policy}` : "CAI";
  }
  return METHOD_LABELS[bot.method] ?? bot.method;
}

function Contract({bot}:{bot:Bot}) {
  const band=bot.band==="principal" ? "1,35–1,90" : bot.band.replaceAll(".",",").replace("-","–");
  return <p className="win-contract">Cuotas {band} · {(bot.no_corners ? "Sin córners" : marketLabel(bot.market_scope))} · {scopes[bot.competition_scope] ?? bot.competition_scope}
    {!!bot.competition_codes.length && ` · ${bot.competition_codes.join(", ")}`}
    {bot.replay_config_version && ` · Configuración v${bot.replay_config_version}`}
    {bot.config_versions > 1 && ` · ${bot.config_versions} versiones en el periodo · se muestra la última liquidada`}
  </p>;
}

function ScoreBreakdown({bot}:{bot:Bot}) {
  return <details className="win-row-coverage"><summary>Desglose</summary><dl>
    {Object.entries(bot.components).map(([key,value])=><div key={key}>
      <dt>{components[key]}</dt><dd>{score(value)} / 100 · {(bot.score_contributions[key] ?? 0)>0 && "+"}
        {bot.score_contributions[key]===undefined ? "—" : score(bot.score_contributions[key])} puntos</dd>
    </div>)}
  </dl></details>;
}

function WinnerCard({period,data,title=periods[period]}:{period:PeriodName;data:Period;title?:string}) {
  const bot=data.winner;
  const Icon=period==="historical" ? Crown : period==="week" || period==="last_week" ? Medal : Trophy;
  const driver=bot && Object.entries(bot.components).filter(([,v])=>v!==null).sort((a,b)=>(b[1]??0)-(a[1]??0))[0];
  const explanations:Record<string,string> = {
    profit:`Beneficio de ${eur(bot?.profit_cents ?? 0)} sobre su banca de referencia`,
    growth:`Crecimiento atribuido de ${percent(bot?.growth ?? null)}`,
    efficiency:`ROI de ${percent(bot?.roi ?? null)} sobre el volumen liquidado`,
    protection:`Caída máxima del ${percent(bot?.max_drawdown ?? null)} y exposición máxima del ${percent(bot?.peak_exposure ?? null)}`,
    robustness:`${eur(bot?.without_best_day_cents ?? 0)} de beneficio sin la mejor jornada`,
    consistency:`${percent(bot?.consistency ?? null)} de días de liquidación positivos`,
  };
  return <article className="win-card" data-period={period}>
    <div className="win-card-title"><Icon size={22} aria-hidden/><h2>{title}</h2></div>
    <PeriodRange data={data} period={period}/>
    <p className="win-range">{num.format(data.eligible)} elegibles · {num.format(data.insufficient)} con muestra insuficiente</p>
    {data.in_progress && <p className="win-range">En curso · resultados hasta la última actualización</p>}
    {period==="historical" && <p className="win-range">{bot?.source==="replay" ? "Simulación reconstruida" : "Seguimiento observado"}</p>}
    {bot ? <>
      <div className="win-tags">
        <span>{bot.tied ? "Liderazgo compartido" : bot.confidence==="simulated" ? "Líder de la simulación" : bot.confidence==="provisional" ? "Líder provisional" : "Líder actual"}</span>
        <span>{categories[bot.risk_category]}</span>{bot.near && <span>Puntuaciones muy próximas</span>}
      </div>
      <h3 className="win-name"><Link href={`/bot-center/bots/${bot.id}`} prefetch={false}>
        {bot.strategy==="original" ? "Original" : bot.strategy==="corregida" ? "Corregida" : STRATEGY_LABELS[bot.strategy] ?? bot.strategy}
        {" · "}{shortMethod(bot)}</Link></h3>
      <Contract bot={bot}/>
      <div className="win-result"><strong className={sign(bot.profit_cents)}>{eur(bot.profit_cents)}</strong><span>Beneficio virtual</span></div>
      <dl className="win-stats">
        <div><dt>Puntuación ajustada</dt><dd>{score(bot.score)} <small>/ 100</small></dd></div>
        <div><dt>ROI</dt><dd className={sign(bot.roi)}>{percent(bot.roi)}</dd></div>
        <div><dt>Patrimonio inicial</dt><dd>{eur(bot.opening_cents)}</dd></div>
        <div><dt>Patrimonio al cierre</dt><dd>{eur(bot.closing_cents)}</dd></div>
        <div><dt>Crecimiento atribuido</dt><dd className={sign(bot.growth)}>{percent(bot.growth)}</dd></div>
        <div><dt>Caída máxima</dt><dd>{percent(bot.max_drawdown)}</dd></div>
        <div><dt>Exposición simultánea</dt><dd>{percent(bot.peak_exposure)}</dd></div>
        <div><dt>Liquidaciones</dt><dd>{bot.valid_settlements} <small>· {bot.wins} A / {bot.losses} F</small></dd></div>
        <div><dt>Acierto</dt><dd>{percent(bot.hit_rate)}</dd></div>
        <div><dt>Partidos / fechas</dt><dd>{bot.matches} / {bot.days}</dd></div>
      </dl>
      <p className="win-evidence"><Shield size={15} aria-hidden/>{confidence[bot.confidence]}</p>
      {driver && <p className="win-why">{explanations[driver[0]]}. Es su componente más fuerte en la clasificación descriptiva.</p>}
      <details className="win-balance"><summary>Cobertura, banca y riesgo</summary>
        <dl>
          <div><dt>Cobertura desde</dt><dd>{date(bot.coverage_start)}</dd></div>
          <div><dt>Partidos liquidados</dt><dd>{date(bot.first_match)} → {date(bot.last_match)}</dd></div>
          <div><dt>Última liquidación</dt><dd>{date(bot.last_settled)}</dd></div>
          <div><dt>Banca original</dt><dd>{eur(bot.initial_capital_cents)}</dd></div>
          <div><dt>Banca inicial + beneficio atribuido</dt><dd>{eur(bot.attributed_final_cents)}</dd></div>
          <div><dt>Abiertas al inicio</dt><dd>{bot.carried_open_count} · {eur(bot.pending_opening_cents)}</dd></div>
          <div><dt>Abiertas al cierre</dt><dd>{bot.open_count} · {eur(bot.pending_closing_cents)}</dd></div>
          <div><dt>Efectivo al cierre</dt><dd>{eur(bot.cash_closing_cents)}</dd></div>
          <div><dt>Reserva protegida</dt><dd>{eur(bot.reserve_cents)}</dd></div>
          <div><dt>Pico comprometido</dt><dd>{eur(bot.peak_committed_cents)}</dd></div>
          <div><dt>Caída máxima / actual</dt><dd>{eur(bot.max_drawdown_cents)} / {percent(bot.current_drawdown)}</dd></div>
          <div><dt>Estabilidad de Arena</dt><dd>{percent(bot.stability)}</dd></div>
          <div><dt>Exposición media temporal</dt><dd>{percent(bot.mean_exposure)}</dd></div>
          <div><dt>Sin la mejor jornada</dt><dd>{eur(bot.without_best_day_cents)}</dd></div>
          <div><dt>Liquidaciones del periodo tras su cierre</dt><dd>{bot.late_settlements} · {eur(bot.late_profit_cents)}</dd></div>
          <div><dt>Asientos de partidos fuera del periodo</dt><dd>{eur(bot.carry_profit_cents)}</dd></div>
          <div><dt>Variación por asientos al cierre</dt><dd>{eur(bot.book_profit_cents)} · {percent(bot.book_growth)}</dd></div>
          <div><dt>Diferencia de conciliación</dt><dd>{eur(bot.reconciliation_cents)}</dd></div>
          <div><dt>Estado del Supervisor</dt><dd>{bot.supervisor_state?.replaceAll("_"," ") ?? "Sin evaluación"} {bot.supervisor_at && `· ${date(bot.supervisor_at)}`}</dd></div>
        </dl>
        <p>Estimaciones materializadas para este historial</p>
        <dl>
          <div><dt>Probabilidad de pérdida</dt><dd>{percent(bot.estimated_risk?.loss_probability ?? null)}</dd></div>
          <div><dt>Riesgo estimado de ruina</dt><dd>{percent(bot.estimated_risk?.ruin_probability ?? null)}</dd></div>
          <div><dt>Probabilidad de caída superior al 50 %</dt><dd>{percent(bot.estimated_risk?.heavy_drawdown_probability ?? null)}</dd></div>
        </dl>
      </details>
      <Groups bot={bot}/>
      <Link className="win-jump" href={`#ranking-${period}`}>Ver clasificación</Link>
    </> : <p className="win-empty">Todavía no hay un ganador elegible en este periodo.</p>}
  </article>;
}

function Ranking({period,data,full,query,mode,title=periods[period]}:{period:PeriodName;data:Period;full:boolean;query:Query;mode:Mode;title?:string}) {
  const sectionId = full ? `ranking-${period}` : `top-10-${period}`;
  const pageLink=(page:number)=>rankingUrl(period,{...query,winner_page:String(page)});
  const labels=["Posición","Bot","Estrategia","Método","Beneficio","ROI","Caída","Exposición","Liquidaciones","Puntuación","Confianza"];
  return <section className="win-ranking" id={sectionId} aria-labelledby={`${sectionId}-title`}>
    <header>
      <div><h2 id={`${sectionId}-title`}>{full ? "Clasificación" : "Top 10"} · {title}</h2><PeriodRange data={data} period={period}/></div>
      <p>{num.format(data.bots)} bots · {num.format(data.settlements)} liquidaciones de bots</p>
    </header>
    <form className="win-filters" action={`/bot-center#ranking-${period}`} method="get">
      <input type="hidden" name="tab" value="winners"/>
      <input type="hidden" name="winner_period" value={period}/>
      {query.winner_week_start && <input type="hidden" name="winner_week_start" value={query.winner_week_start}/>}
      {query.winner_weekend_start && <input type="hidden" name="winner_weekend_start" value={query.winner_weekend_start}/>}
      {query.winner_source && <input type="hidden" name="winner_source" value={query.winner_source}/>}
      {query.winner_no_corners && <input type="hidden" name="winner_no_corners" value={query.winner_no_corners}/>}
      {query.winner_weights && <input type="hidden" name="winner_weights" value={query.winner_weights}/>}
      {query.winner_min && <input type="hidden" name="winner_min" value={query.winner_min}/>}
      <label>Clasificación<select name="winner_sort" defaultValue={mode}>
        {Object.entries(modes).map(([v,label])=><option key={v} value={v}>{label}</option>)}
      </select></label>
      <label>Categoría<select name="winner_category" defaultValue={query.winner_category ?? ""}>
        <option value="">Todas</option>{Object.entries(categories).map(([v,label])=><option key={v} value={v}>{label}</option>)}
      </select></label>
      <label>Estrategia<select name="winner_strategy" defaultValue={query.winner_strategy ?? ""}>
        <option value="">Todas</option>{Object.entries(STRATEGY_LABELS).map(([v,label])=><option key={v} value={v}>{label}</option>)}
      </select></label>
      <label>Equivalencias<select name="winner_group" defaultValue={query.winner_group ?? "true"}>
        <option value="true">Agrupar</option><option value="false">Mostrar todos</option>
      </select></label>
      <button type="submit">Aplicar</button>
    </form>
    {data.rows.length ? <div className="win-table-wrap"><table className="win-table">
      <thead><tr>{labels.map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{data.rows.map(bot=><tr key={bot.replay_config_id ?? bot.id}>
        <td data-label={labels[0]}>{bot.position}{bot.tied && <small>Empate</small>}{bot.near && <small>Muy próximo</small>}</td>
        <td data-label={labels[1]}><BotLink bot={bot}/><Groups bot={bot}/><small>{categories[bot.risk_category]}</small>
          <details className="win-row-coverage"><summary>Cobertura y banca</summary>
            <Contract bot={bot}/>
            <small>Inicio {date(bot.coverage_start)} · Banca del periodo {eur(bot.opening_cents)} · Original {eur(bot.initial_capital_cents)}</small>
          </details>
        </td>
        <td data-label={labels[2]}>{STRATEGY_LABELS[bot.strategy] ?? bot.strategy}</td>
        <td data-label={labels[3]}>{METHOD_LABELS[bot.method] ?? bot.method}<small>{bot.stake_rule}</small></td>
        <td data-label={labels[4]} className={sign(bot.profit_cents)}>{eur(bot.profit_cents)}</td>
        <td data-label={labels[5]}>{percent(bot.roi)}</td>
        <td data-label={labels[6]}>{percent(bot.max_drawdown)}</td>
        <td data-label={labels[7]}>{percent(bot.peak_exposure)}</td>
        <td data-label={labels[8]}>{bot.valid_settlements}</td>
        <td data-label={labels[9]}>{score(bot.score)}<ScoreBreakdown bot={bot}/></td>
        <td data-label={labels[10]}>{confidence[bot.confidence]}</td>
      </tr>)}</tbody>
    </table></div> : <p className="win-empty">Ningún bot cumple el mínimo de liquidaciones válidas para esta selección.</p>}
    <div className="win-pager">
      {!full && data.total > 10 && <Link href={rankingUrl(period,query)} prefetch={false}>Abrir clasificación completa</Link>}
      {full && data.total > 0 && <>
        {data.page>1 && <Link href={pageLink(data.page-1)} prefetch={false}>Anterior</Link>}
        <span>Página {data.page} de {Math.ceil(data.total/data.page_size)} · {data.total} posiciones</span>
        {data.page*data.page_size<data.total && <Link href={pageLink(data.page+1)} prefetch={false}>Siguiente</Link>}
      </>}
      {full && <Link href={`/bot-center?${new URLSearchParams(Object.entries({winner_min:query.winner_min,winner_no_corners:query.winner_no_corners,winner_weights:query.winner_weights,winner_week_start:query.winner_week_start,winner_weekend_start:query.winner_weekend_start}).filter((pair):pair is [string,string]=>!!pair[1]))}`} prefetch={false}>Volver al resumen</Link>}
    </div>
    <details className="win-category" id={full ? `muestra-${period}` : `muestra-top-10-${period}`} open={!!query.winner_sample_page}>
      <summary>Muestra insuficiente · {num.format(data.insufficient)} bots</summary>
      {data.insufficient ? <>
        <ul className="win-sample-list">
          {data.insufficient_rows.map((bot,index)=><li key={`${bot.id}-${index}`}>
            <BotLink bot={bot}/> · {bot.valid_settlements} liquidaciones válidas
          </li>)}
        </ul>
        <div className="win-pager">
          {full && data.insufficient_page>1 && <Link prefetch={false} href={rankingUrl(period,{...query,winner_sample_page:String(data.insufficient_page-1)}).replace("#ranking-","#muestra-")}>Anterior</Link>}
          {full ? <span>Página {data.insufficient_page} de {Math.ceil(data.insufficient/data.page_size)}</span> :
            data.insufficient>data.insufficient_rows.length && <Link prefetch={false}
              href={rankingUrl(period,{...query,winner_sample_page:"1"}).replace("#ranking-","#muestra-")}>Ver muestra completa</Link>}
          {full && data.insufficient_page*data.page_size<data.insufficient && <Link prefetch={false} href={rankingUrl(period,{...query,winner_sample_page:String(data.insufficient_page+1)}).replace("#ranking-","#muestra-")}>Siguiente</Link>}
        </div>
      </> : <p>Todos los bots evaluados cumplen el mínimo.</p>}
    </details>
    {mode==="strategy" && !query.winner_strategy && <details className="win-category" open>
      <summary>Líderes por estrategia predictiva</summary>
      <div>{Object.entries(STRATEGY_LABELS).map(([key,label])=>{
        const bot=data.strategy_leaders[key];
        return <article key={key}><h3>{label}</h3>{bot ? <><BotLink bot={bot}/><p>{score(bot.score)} puntos</p></> :
          <p>Sin datos evaluables</p>}</article>;
      })}</div>
    </details>}
    <details className="win-category" open={mode==="risk" && !query.winner_category}><summary>Ganadores por categoría de riesgo</summary>
      <div>{Object.entries(categories).map(([key,label])=>{
        const bot=data.category_leaders[key as keyof typeof categories];
        return <article key={key}><h3>{label}</h3>{bot ? <><BotLink bot={bot}/><p>{score(bot.score)} puntos · {bot.settled} liquidaciones</p></> :
          <p>Sin datos evaluables</p>}</article>;
      })}</div>
    </details>
  </section>;
}

export default async function Winners({query}:{query:Query}) {
  const replay=query.winner_source==="replay";
  const noCorners=query.winner_no_corners==="true";
  const suppliedMin=Number(query.winner_min);
  const minimum=Number.isSafeInteger(suppliedMin) && suppliedMin>0 ? String(suppliedMin) : undefined;
  const current=replay ? "historical" : own(periods,query.winner_period)
    ? query.winner_period : null;
  const mode=own(modes,query.winner_sort) ? query.winner_sort : "general";
  const weights=query.winner_weights?.trim();
  const validWeights=weights && /^\d{1,3}(,\d{1,3}){5}$/.test(weights) && weights.split(",").reduce((total,v)=>total+Number(v),0)===100;
  const filters:Query={
    winner_sort:mode,
    winner_week_start:calendarSelection(query.winner_week_start,1),
    winner_weekend_start:calendarSelection(query.winner_weekend_start,5),
    winner_source:replay ? "replay" : undefined,
    winner_no_corners:noCorners ? "true" : undefined,
    winner_min:minimum,
    winner_sample_page:query.winner_sample_page,
    winner_strategy:own(STRATEGY_LABELS,query.winner_strategy) ? query.winner_strategy : undefined,
    winner_category:own(categories,query.winner_category) ? query.winner_category : undefined,
    winner_group:query.winner_group==="false" ? "false" : "true",
    winner_weights:validWeights ? weights : undefined,
  };
  const topParams=new URLSearchParams();
  if (validWeights && weights) topParams.set("weights",weights);
  const expanded=new URLSearchParams({size:"25",sort:mode,group:filters.winner_group ?? "true",
    page:String(Math.max(1,Number.parseInt(query.winner_page ?? "1",10)||1))});
  if (current) expanded.set("period",current);
  for (const [param,value] of Object.entries({week_start:filters.winner_week_start,weekend_start:filters.winner_weekend_start})) {
    if (value) {
      topParams.set(param,value);
      expanded.set(param,value);
    }
  }
  if (minimum) {
    topParams.set("min_settlements",minimum);
    expanded.set("min_settlements",minimum);
  }
  if (filters.winner_sample_page) expanded.set("insufficient_page",String(Math.max(1,Number.parseInt(filters.winner_sample_page,10)||1)));
  if (replay) expanded.set("source","replay");
  if (noCorners) {
    topParams.set("no_corners","true");
    expanded.set("no_corners","true");
  }
  if (filters.winner_strategy) expanded.set("strategy",filters.winner_strategy);
  if (filters.winner_category) expanded.set("category",filters.winner_category);
  if (validWeights && weights) expanded.set("weights",weights);
  const [base,full]=await Promise.all([
    apiFetch<Report>(`/bot-center/winners?${topParams}`).catch(()=>null),
    current ? apiFetch<Report>(`/bot-center/winners?${expanded}`).catch(()=>null) : null,
  ]);
  if (!base) return <p className="win-empty" role="status">No se pudo actualizar la clasificación. Vuelve a cargar esta página.</p>;
  const primary:PeriodName[]=["week","weekend","historical"];
  const titles = {...periods,
    week:filters.winner_week_start ? "Semana seleccionada" : "Esta semana",
    weekend:filters.winner_weekend_start ? "Fin de semana seleccionado" :
      base.periods.weekend?.in_progress ? "Fin de semana en curso" : periods.weekend,
  };
  const expandedPeriod=current && full?.periods[current];
  return <div className="win-view">
    <WinnersRefresh/>
    <div className="win-toolbar">
      <p>Resultados virtuales · Europe/Madrid</p>
      <p>Actualizado {date(base.computed_at)} <span>· {base.update_status==="cached" ? "En caché" : "Al día"}</span>
      {base.last_settlement_at && <span> · Última liquidación {date(base.last_settlement_at)}</span>}</p>
    </div>
    <form method="get" action="/bot-center" className="win-market-filter">
      <input type="hidden" name="tab" value="winners"/>
      {current && <input type="hidden" name="winner_period" value={current}/>}
      {Object.entries(filters).filter(([key,value])=>!["winner_no_corners","winner_sample_page"].includes(key) && value).map(([key,value])=>
        <input key={key} type="hidden" name={key} value={value}/>)}
      <button type="submit" role="switch" aria-checked={noCorners} name="winner_no_corners" value={noCorners ? "false" : "true"}>
        <span className="win-switch-track" aria-hidden="true"/>Sin córners
      </button>
      {noCorners && <p className="win-range">Las cifras observadas usan solo operaciones sin córners y conservan sus importes registrados.</p>}
    </form>
    <form method="get" action="/bot-center" className="win-filters win-minimum">
      <input type="hidden" name="tab" value="winners"/>
      {current && <input type="hidden" name="winner_period" value={current}/>}
      {Object.entries(filters).filter(([key,value])=>!["winner_min","winner_sample_page"].includes(key) && value).map(([key,value])=>
        <input key={key} type="hidden" name={key} value={value}/>)}
      <label>Mínimo de liquidaciones válidas<input type="number" min={1} step={1} name="winner_min"
        defaultValue={base.min_settlements} required/></label>
      <button type="submit">Aplicar mínimo</button>
    </form>
    <form method="get" action="/bot-center" className="win-filters">
      <input type="hidden" name="tab" value="winners"/>
      {current && <input type="hidden" name="winner_period" value={current}/>}
      {Object.entries(filters).filter(([key,value])=>!["winner_week_start","winner_weekend_start","winner_sample_page"].includes(key) && value).map(([key,value])=>
        <input key={key} type="hidden" name={key} value={value}/>)}
      <label>Semana · lunes a domingo<select name="winner_week_start" defaultValue={filters.winner_week_start ?? ""}>
        <option value="">Esta semana</option>
        {base.calendar.week.map(({start,end})=><option key={start} value={start}>{calendarDate(start)} – {calendarDate(end)}</option>)}
      </select></label>
      <label>Fin de semana · viernes a lunes<select name="winner_weekend_start" defaultValue={filters.winner_weekend_start ?? ""}>
        <option value="">Último fin de semana · viernes a lunes</option>
        {base.calendar.weekend.map(({start,end})=><option key={start} value={start}>{calendarDate(start)} – {calendarDate(end)}</option>)}
      </select></label>
      <button type="submit">Aplicar fechas</button>
    </form>
    <div className="win-cards">{primary.map(period=><WinnerCard key={period} period={period} data={base.periods[period]!}
      title={titles[period]}/>)}</div>
    <Link className="win-week-link" href={rankingUrl("historical",{winner_source:replay ? undefined : "replay",winner_weights:filters.winner_weights,winner_no_corners:filters.winner_no_corners,winner_min:minimum,winner_week_start:filters.winner_week_start,winner_weekend_start:filters.winner_weekend_start})} prefetch={false}>
      {replay ? "Consultar seguimiento observado" : "Consultar histórico reconstruido con Capital Lab"}
    </Link>
    {replay && <section className="win-ranking" aria-label="Simulación histórica">
      <h2>Simulación histórica reconstruida</h2>
      <p>Usa capturas prepartido archivadas y liquidaciones con hora verificable. Cada versión se evalúa por separado. Su banca y operaciones son simuladas.</p>
      {full?.coverage && <p>Archivo prepartido desde {date(full.coverage.archive_start)} · Primera operación financiada reconstruible {date(full.coverage.reconstruction_start)}
        {" · "}{full.coverage.configurations_considered} configuraciones examinadas · {full.coverage.engine}</p>}
      {expandedPeriod && <div className="win-last-week"><WinnerCard period="historical" data={expandedPeriod}/></div>}
    </section>}
    {!!current && !expandedPeriod && <p className="win-empty" role="status">No se pudo cargar la clasificación ampliada.</p>}
    {current && expandedPeriod && <Ranking key={`${current}-${replay}`} period={current} data={expandedPeriod} full query={filters} mode={mode} title={titles[current]}/>}
    {primary.filter(period=>period!=="historical" || period!==current || !expandedPeriod).map(period=>
      <Ranking key={period} period={period} data={base.periods[period]!} full={false} mode="general" title={titles[period]}
               query={{winner_weights:filters.winner_weights,winner_no_corners:filters.winner_no_corners,winner_min:minimum,winner_week_start:filters.winner_week_start,winner_weekend_start:filters.winner_weekend_start}}/>)}
    <details className="win-how"><summary>Cómo se calcula el ranking</summary>
      <p>La posición general combina beneficio relativo, crecimiento sobre la banca de inicio, ROI sobre volumen liquidado, protección frente a caídas y saldo abierto, beneficio sin la mejor jornada y consistencia. Las métricas se llevan a una escala de 0 a 100. La protección solo resta puntos por riesgo. Un volumen pequeño reduce los aportes positivos de ROI y consistencia. El Top 10 desglosa las contribuciones de cada componente.</p>
      <p>El resultado se acerca a 50 con muestras pequeñas: la fracción observada es partidos distintos / (partidos distintos + 50). Se exigen {base.min_settlements} liquidaciones válidas en el periodo. Las pendientes y anuladas quedan fuera del mínimo. El estado de validación procede del informe del Supervisor.</p>
      <p>La clasificación por beneficio absoluto muestra «Cobertura y banca» para comparar capital, antigüedad y universo. El beneficio sigue la fecha del partido y usa las liquidaciones registradas a la hora de actualización. El patrimonio al cierre sigue el reloj de caja. Una liquidación tardía puede hacer que ambas cifras difieran. El riesgo se mide sobre la exposición del periodo y las caídas de su resultado atribuido.</p>
      <p>La puntuación redondeada determina el empate. El número de partidos y el ID ordenan su presentación. Una diferencia de hasta 0,25 puntos se marca como próxima. La cercanía es descriptiva. La categoría aplica las reglas de exposición media del Coliseo.</p>
      <p>Las estimaciones se muestran aparte cuando Arena o el Supervisor tienen un informe compatible. Los equivalentes comparten partidos, mercados, importes y resultados. Se muestran grupos de correlación de al menos 0,98 en retornos sobre las mismas selecciones a partir de cinco partidos.</p>
      <form className="win-filters" action="/bot-center" method="get">
        <input type="hidden" name="tab" value="winners"/>
        {noCorners && <input type="hidden" name="winner_no_corners" value="true"/>}
        {minimum && <input type="hidden" name="winner_min" value={minimum}/>}
        {filters.winner_week_start && <input type="hidden" name="winner_week_start" value={filters.winner_week_start}/>}
        {filters.winner_weekend_start && <input type="hidden" name="winner_weekend_start" value={filters.winner_weekend_start}/>}
        <label>Pesos separados por comas<input name="winner_weights" inputMode="text" defaultValue={Object.values(base.weights).join(",")}
          pattern="[0-9]+(,[0-9]+){5}" aria-describedby="winner-weights-help"/></label>
        <button type="submit">Actualizar pesos</button>
      </form>
      <small id="winner-weights-help">{Object.entries(base.weights).map(([key,value])=>`${components[key]} ${value} %`).join(" · ")}. Total requerido 100.</small>
      {weights && !validWeights && <p role="status">Los pesos deben sumar 100. Se aplicaron los valores predeterminados.</p>}
    </details>
  </div>;
}
