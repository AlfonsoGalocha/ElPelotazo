"use client";

import Link from "next/link";
import {useEffect, useState} from "react";
import {formatMatchDateOnly, formatMatchDateTime} from "@/lib/dates";
import {METHOD_LABELS, bandLabel, money, rate} from "@/app/capital-lab/dashboard";
import {labels, url} from "./dashboard";
import Sparkline from "./Sparkline";

type Candidate = {
  id: string; strategy: string; band: string; scope: string; market: string;
  method: {name: string; version: number};
};
type Metrics = {
  initial_capital_cents: number; final_capital_cents: number; net_profit_cents: number;
  roi: number | null; max_drawdown_pct: number; max_drawdown_cents: number; volume_cents: number; funded_cents?: number;
  peak_exposure_pct: number | null; pending: number;
};
type Outcome = {
  candidate: Candidate; metrics: Metrics; sports_wins: number; sports_losses: number;
  accuracy: number | null; cumulative: {metrics: Metrics} | null; excluded: number; models: number[];
};
const referenceNames = {
  selector: "Selector adaptativo", fixed: "Referencia fija", equilibrium: "Equilibrio histórico",
  previous: "Rendimiento reciente", fixed_alternative: "Referencia fija alternativa", same_picks_fixed: "Mismas selecciones · Fijo 10 €",
};
type Reference = keyof typeof referenceNames;
type Evidence = {
  score: number; reliability: number; matches: number; periods: number; days: number; group_size: number;
  profit_without_best_day_cents: number; profit_without_best_period_cents: number;
  dimensions: Record<string, number>;
};
const variants = {
  restrictive: "A · V1 restrictivo", progressive: "B · Confianza progresiva", equilibrium: "C · Equilibrio histórico",
  recent: "D · Rendimiento reciente", fixed: "E · Referencia fija", robust: "F · Consistencia y robustez",
  adaptive: "G · Histórico y reciente",
};
type Variant = {candidate: Candidate | null; score: number | null; confidence: number | null; reason: string};
type Choice = {
  kind: "week" | "weekend"; mode: "prospective" | "walk_forward"; day: string; start: string; end: string;
  cutoff: string; selected_at: string | null; reason: string; status: string; choice: Candidate | null;
  alternatives: (Evidence & {candidate: Candidate})[]; evidence: Evidence | null; version: string;
  groups?: number; universe_size?: number; scored?: number; sensitivity_top3?: number | null;
  training_periods?: number; final: boolean; variants?: Record<string, Variant>;
  evaluation: {comparison: Partial<Record<Reference, Outcome>>; variants?: Record<string, Outcome & {delta_fixed_cents: number | null}>; ideal: {id: string; profit_cents: number; candidate?: Candidate} | null};
};
type Summary = {
  periods: number; positive_periods: number;
  curves: Partial<Record<Reference, {at: string; equity_cents: number}[]>>;
  paired: Partial<Record<Reference, {periods: number; delta_cents: number; without_best_cents: number; interval_cents: number[] | null} | null>>;
};
type Preview = Pick<Choice, "kind" | "day" | "start" | "end" | "cutoff" | "choice" | "evidence" | "reason" | "variants">;
type Report = {legacy?: Report; previews?: Preview[]; version: string; engine?: string; generated_at: string | null; entries: Choice[];
  summaries: Record<string, Summary>; first_capture?: string};
const scopes: Record<string, string> = {all: "Todas las ligas", primary: "Principales", experimental: "Experimentales"};
const markets: Record<string, string> = {all: "Todos los mercados", no_corners: "Sin córners", corners_only: "Solo córners"};
const signals: Record<string, string> = {
  consistency: "Consistencia temporal", risk_return: "Rentabilidad ajustada al riesgo",
  recent: "Rendimiento reciente", robustness: "Robustez", efficiency: "Eficiencia del capital",
};
const statuses: Record<string, string> = {
  experimental: "Elección experimental", selected: "Elección registrada", fixed_reference: "Referencia fija", missed: "Sin elección registrada",
  insufficient: "Evidencia insuficiente",
};
const dateOptions = {day: "numeric", month: "short", year: "numeric"} as const;

function periodLabel(record: Pick<Choice, "start" | "end">) {
  const end = new Date(Date.parse(record.end) - 1).toISOString();
  return `${formatMatchDateOnly(record.start, dateOptions)} – ${formatMatchDateOnly(end, dateOptions)}`;
}

function candidateLabel(candidate: Candidate) {
  return `${labels[candidate.strategy] ?? candidate.strategy} · ${METHOD_LABELS[candidate.method.name] ?? candidate.method.name}`;
}

function detailHref(record: Choice, candidate: Candidate) {
  const end = new Date(Date.parse(record.end) - 1).toISOString();
  const to = new Intl.DateTimeFormat("sv-SE", {timeZone: "Europe/Madrid"}).format(new Date(end));
  return url({tab: "results", focus: candidate.strategy, scope: candidate.scope, band: candidate.band,
    market: candidate.market === "corners_only" ? "only_corners" : candidate.market === "all" ? "" : candidate.market,
    capital_method: candidate.method.name, period: "custom", date_from: record.day, date_to: to});
}

function ChoiceCard({record, title, preview}: {record?: Choice; title: string; preview?: Preview}) {
  const outcome = record?.evaluation.comparison.selector;
  const evidence = record?.evidence;
  return <article className="adaptive-card">
    <h3>{title}</h3>
    {!record ? preview ? <>
      <p className="capital-note">{periodLabel(preview)} · Vista previa experimental</p>
      <h4>{preview.choice ? candidateLabel(preview.choice) : "Sin candidata con datos evaluables"}</h4>
      {preview.choice && <p className="capital-note">{scopes[preview.choice.scope]} · {bandLabel(preview.choice.band)} · {markets[preview.choice.market]}</p>}
      {preview.evidence && <p>Puntuación {preview.evidence.score.toFixed(2)} · Confianza {rate(preview.evidence.reliability)}
        {" · "}{preview.evidence.matches} partidos en {preview.evidence.periods} periodos</p>}
      <p className="capital-note">{preview.reason} · Datos hasta {formatMatchDateTime(preview.cutoff)}</p>
    </> : <p className="capital-note">Sin elección prospectiva para este periodo.</p> : <>
      <p className="capital-note">{periodLabel(record)} · {statuses[record.status]}</p>
      {record.choice && <>
        <h4>{candidateLabel(record.choice)}</h4>
        <p className="capital-note">{scopes[record.choice.scope]} · {bandLabel(record.choice.band)} · {markets[record.choice.market]}</p>
      </>}
      <p className="capital-note">{record.mode === "walk_forward" ? "Reconstrucción cronológica" :
        record.selected_at ? `Seleccionada el ${formatMatchDateTime(record.selected_at)}` : "Periodo sin selección previa"}</p>
      {evidence && <p>Puntuación {evidence.score.toFixed(2)} · Confianza {rate(evidence.reliability)}</p>}
      {outcome && <dl className="adaptive-metrics">
        <div><dt>Acierto deportivo</dt><dd>{rate(outcome.accuracy)} ({outcome.sports_wins}/{outcome.sports_wins + outcome.sports_losses})</dd></div>
        <div><dt>Beneficio virtual</dt><dd>{money(outcome.metrics.net_profit_cents)}</dd></div>
        <div><dt>ROI</dt><dd>{rate(outcome.metrics.roi)}</dd></div>
        <div><dt>Caída máxima</dt><dd>{rate(outcome.metrics.max_drawdown_pct)} · {money(outcome.metrics.max_drawdown_cents)}</dd></div>
        <div><dt>Capital financiado</dt><dd>{money(outcome.metrics.funded_cents ?? outcome.metrics.volume_cents)}</dd></div>
        <div><dt>Banca acumulada</dt><dd>{outcome.cumulative ? money(outcome.cumulative.metrics.final_capital_cents) : "Pendiente de evidencia"}</dd></div>
      </dl>}
      <details>
        <summary>Motivos y evidencia</summary>
        <p>{record.reason}</p>
        <p>Corte de información {formatMatchDateTime(record.cutoff)} · {record.version}</p>
        <p>{record.training_periods ?? 0} periodos de entrenamiento · {record.scored ?? 0} combinaciones con resultados · {record.groups ?? 0} grupos</p>
        {evidence && <>
          <p>Puntuación {evidence.score.toFixed(2)} · {evidence.matches} partidos · {evidence.days} jornadas · {evidence.periods} periodos</p>
          <p>Factor de confianza {rate(evidence.reliability)} · {evidence.group_size} configuraciones similares</p>
          <ul>{Object.entries(evidence.dimensions).map(([signal, value]) => <li key={signal}>{signals[signal]} {value.toFixed(2)}</li>)}</ul>
          <p>Al retirar la mejor jornada {money(evidence.profit_without_best_day_cents)} · Al retirar el mejor periodo {money(evidence.profit_without_best_period_cents)}</p>
        </>}
        {record.sensitivity_top3 != null && <p>Sensibilidad mínima del Top 3 {record.sensitivity_top3}/3</p>}
        {record.alternatives.length > 0 && <p>Alternativas de investigación · {record.alternatives.map(r => candidateLabel(r.candidate)).join(" / ")}</p>}
        {outcome && <p>{outcome.excluded} cortes excluidos por trazabilidad · Modelos observados {outcome.models.join(", ") || "—"}</p>}
        {record.choice && <Link className="best-action" href={detailHref(record, record.choice)} prefetch={false}>Ver resultados de la combinación</Link>}
      </details>
    </>}
  </article>;
}

export default function AdaptiveSelector() {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const [showLegacy, setShowLegacy] = useState(false);
  const [kind, setKind] = useState<Choice["kind"]>("week");
  const [mode, setMode] = useState<Choice["mode"]>("prospective");
  useEffect(() => {
    const controller = new AbortController();
    const load = () => fetch("/capital-lab/adaptive-selector", {signal: controller.signal})
      .then(async response => {
        if (!response.ok) throw new Error("No se pudo consultar el selector adaptativo.");
        const data = await response.json() as Report;
        if (!controller.signal.aborted) { setReport(data); setError(""); }
      })
      .catch(() => { if (!controller.signal.aborted) setError("No se pudo consultar el selector adaptativo."); });
    void load();
    const timer = setInterval(load, 60_000);
    return () => { controller.abort(); clearInterval(timer); };
  }, []);
  const now = new Date();
  const latest = (key: Choice["kind"]) => report?.entries.filter(record => record.kind === key &&
    record.mode === "prospective" && Date.parse(record.end) > now.getTime()).sort((a, b) => a.day.localeCompare(b.day))[0];
  const selectedReport = showLegacy ? report?.legacy : report;
  const history = selectedReport?.entries.filter(record => record.kind === kind && record.mode === mode).slice().reverse() ?? [];
  const summary = selectedReport?.summaries[`${mode}:${kind}`];

  return <section className="adaptive-selector">
    <header>
      <h2>Estrategias elegidas</h2>
      <p className="capital-note">Evaluación provisional · Banca virtual de 300 € por referencia y tipo de periodo.</p>
      {report?.generated_at && <p className="capital-note">Actualizado el {formatMatchDateTime(report.generated_at)} · {report.version}</p>}
    </header>
    {error && <p role="alert">{error}</p>}
    {!report && !error && <p role="status">Cargando elecciones…</p>}
    <div className="adaptive-grid">
      <ChoiceCard title="Elección semanal · Martes a lunes" record={latest("week")} preview={report?.previews?.find(p => p.kind === "week")}/>
      <ChoiceCard title="Elección de fin de semana · Viernes a lunes" record={latest("weekend")} preview={report?.previews?.find(p => p.kind === "weekend")}/>
    </div>
    <div className="adaptive-controls">
      <label>Versión <select value={showLegacy ? "v1" : "v2"} onChange={event => setShowLegacy(event.target.value === "v1")}>
        <option value="v2">V2 · Confianza progresiva</option><option value="v1">V1 · Archivo original</option>
      </select></label>
      <label>Tipo de periodo <select value={kind} onChange={event => setKind(event.target.value === "weekend" ? "weekend" : "week")}>
        <option value="week">Semana</option><option value="weekend">Fin de semana</option>
      </select></label>
      <label>Evidencia <select value={mode} onChange={event => setMode(event.target.value === "walk_forward" ? "walk_forward" : "prospective")}>
        <option value="prospective">Elecciones prospectivas</option><option value="walk_forward">Reconstrucción cronológica</option>
      </select></label>
    </div>
    <article className="adaptive-card">
      <h3>Banca acumulada y referencias</h3>
      <p className="capital-note">{summary?.periods ?? 0} periodos cerrados con operaciones · {summary?.positive_periods ?? 0} positivos.
        La banca acumulada queda pendiente cuando faltan liquidaciones verificables para el siguiente periodo.</p>
      <div className="adaptive-grid">
        {(Object.keys(referenceNames) as Reference[]).map(key => {
          const points = summary?.curves[key] ?? [];
          const paired = summary?.paired[key];
          return <div key={key} className="adaptive-reference">
            <h4>{referenceNames[key]}</h4>
            {points.length ? <>
              <strong>{money(points[points.length - 1].equity_cents)}</strong>
              <Sparkline points={[{equity_cents: 30_000}, ...points]}/>
            </> : <p className="capital-note">Sin serie disponible</p>}
            {paired && <p className="capital-note">Diferencia del selector {money(paired.delta_cents)} en {paired.periods} periodos.
              {paired.interval_cents ? ` Intervalo por bloques ${paired.interval_cents.map(money).join(" a ")}.` : " Muestra insuficiente para el intervalo."}
            </p>}
          </div>;
        })}
      </div>
    </article>
    <h3>Historial de elecciones</h3>
    {!history.length && <p className="capital-note">Sin registros para esta vista.</p>}
    {history.map(record => <details className="adaptive-card" key={record.day}>
      <summary>{periodLabel(record)} · {record.choice ? candidateLabel(record.choice) : statuses[record.status]}</summary>
      <ChoiceCard record={record} title={record.mode === "walk_forward" ? "Reconstrucción verificable" : "Elección prospectiva"}/>
      <dl className="adaptive-metrics">
        {Object.entries(record.evaluation.comparison).map(([key, result]) => <div key={key}>
          <dt>{referenceNames[key as Reference]}</dt><dd>{money(result.metrics.net_profit_cents)} · ROI {rate(result.metrics.roi)}</dd>
        </div>)}
      </dl>
      {record.variants && <details>
        <summary>Comparación cronológica A–G</summary>
        <div className="adaptive-grid">
          {Object.entries(variants).map(([key, title]) => {
            const variant = record.variants?.[key];
            const outcome = record.evaluation.variants?.[key];
            return <div key={key} className="adaptive-reference">
              <h4>{title}</h4>
              <p>{variant?.candidate ? candidateLabel(variant.candidate) : "Sin elección fundamentada"}</p>
              {variant?.candidate && <p className="capital-note">{scopes[variant.candidate.scope]} · {bandLabel(variant.candidate.band)} · {markets[variant.candidate.market]}</p>}
              {variant?.score != null && <p>Puntuación {variant.score.toFixed(2)} · Confianza {rate(variant.confidence)}</p>}
              <p className="capital-note">{variant?.reason}</p>
              {outcome && <p>{money(outcome.metrics.net_profit_cents)} · ROI {rate(outcome.metrics.roi)}
                {" · "}Caída {rate(outcome.metrics.max_drawdown_pct)} · Exposición {rate(outcome.metrics.peak_exposure_pct)}
                {outcome.delta_fixed_cents != null && ` · Frente al fijo ${money(outcome.delta_fixed_cents)}`}</p>}
            </div>;
          })}
        </div>
      </details>}
      {record.evaluation.ideal && <p className="capital-note">Mejor resultado conocido después del periodo · {record.evaluation.ideal.candidate &&
        `${candidateLabel(record.evaluation.ideal.candidate)} · `}{money(record.evaluation.ideal.profit_cents)}.</p>}
    </details>)}
  </section>;
}
