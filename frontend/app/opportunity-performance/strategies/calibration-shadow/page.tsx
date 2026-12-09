import Link from "next/link";
import {apiFetch} from "@/lib/api";
import Refresh from "./Refresh";
import "../lab.css";

export const dynamic = "force-dynamic";
const labels: Record<string, string> = {
  original: "Original", corrected: "Corregida activa", market: "Mercado sin margen",
  coherence_only: "Solo coherencia", platt: "Platt", beta: "Beta",
  temperature: "Temperatura multiclase", regularized_isotonic: "Isotónica regularizada",
  partial: "Corrección parcial", hierarchical: "Jerárquica",
};
type Score = {n: number; matches: number; brier: number; log_loss: number; ece: number; auc: number | null};
type Selection = {
  selected: number; settled: number; hits: number; misses: number;
  appeared: number; disappeared: number; changed: number; virtual_profit: number; roi: number | null;
};
type Report = {
  as_of: string; captured: number; settled_matches: number; evaluated_matches: number; last_capture: string | null;
  last_trained_at: string | null; reconstructed_artifacts: number; prospective_only_artifacts: number;
  artifacts: {hash: string; competition: string; base_version_id: number; trained_at: string; evaluation_status: string | null}[];
  metrics: {
    method: string; competition: string; market: string; candidate: Score; original: Score;
    brier_delta: number; log_loss_delta: number; insufficient_sample: boolean;
  }[];
  competitions: string[];
  selection: Record<string, Selection>;
};
type Search = {limit?: string; scope?: string; band?: string; competition?: string};
const bands = ["principal", "1.20-1.34", "1.35-1.50", "1.51-1.70", "1.71-1.90", "1.20-1.90", "1.30-1.70"];
const number = (value: number | null, digits = 4) =>
  value === null ? "—" : value.toLocaleString("es-ES", {minimumFractionDigits: digits, maximumFractionDigits: digits});
const date = (value: string | null) => value ? new Date(value).toLocaleString("es-ES", {timeZone: "Europe/Madrid"}) : "—";

export default async function CalibrationShadow({searchParams}: {searchParams: Search}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(searchParams)) if (value) params.set(key, value);
  const report = await apiFetch<Report>(`/publications/calibration-shadow?${params}`).catch(() => null);
  const results = report?.metrics.filter(row => row.market === "all" && row.competition === "all") ?? [];
  const families = report?.metrics.filter(row => row.competition === "family") ?? [];
  const breakdown = report?.metrics.filter(row => row.market !== "all" && row.competition !== "family") ?? [];
  const segment = searchParams.scope ?? "all";
  return <main className="lab-shell space-y-6 p-4">
    <Refresh/>
    <Link href="/opportunity-performance/strategies" className="text-teal-300">← Strategy Lab</Link>
    <header>
      <h1 className="text-2xl font-bold">Calibración predictiva en sombra</h1>
      <p className="text-sm text-slate-400">Resultados descriptivos desde la primera liquidación deportiva. Los candidatos experimentales no modifican las selecciones activas.</p>
    </header>
    <form className="flex flex-wrap items-end gap-3">
      <label className="text-sm">Primeros partidos liquidados
        <select name="limit" defaultValue={searchParams.limit ?? ""} className="block rounded bg-slate-800 p-2">
          <option value="">Todos</option>{[10,20,30,50,100].map(n => <option key={n}>{n}</option>)}
        </select>
      </label>
      <label className="text-sm">Mercados
        <select name="scope" defaultValue={segment} className="block rounded bg-slate-800 p-2">
          <option value="all">Todos</option><option value="no_corners">Sin córners</option><option value="corners_only">Solo córners</option>
        </select>
      </label>
      <label className="text-sm">Rango de cuotas
        <select name="band" defaultValue={searchParams.band ?? "principal"} className="block rounded bg-slate-800 p-2">
          {bands.map(band => <option key={band}>{band}</option>)}
        </select>
      </label>
      <label className="text-sm">Competición <input name="competition" list="shadow-competitions"
        defaultValue={searchParams.competition} placeholder="Todas" className="block max-w-full rounded bg-slate-800 p-2"/>
        <datalist id="shadow-competitions">{report?.competitions.map(code => <option key={code} value={code}/>)}</datalist>
      </label>
      <button className="rounded bg-teal-800 px-3 py-2">Aplicar</button>
    </form>
    {!report ? <p>La consulta de calibración no está disponible.</p> : <>
      <p className="text-sm text-slate-300">{report.captured} capturas · {report.settled_matches} partidos liquidados · {report.evaluated_matches} evaluados · {report.artifacts.length} artefactos registrados</p>
      <p className="text-sm text-slate-400">Actualizado {date(report.as_of)}{report.last_capture && ` · Última captura ${date(report.last_capture)}`}
        {" · "}último entrenamiento {date(report.last_trained_at)}
        {" · "}{report.reconstructed_artifacts} con histórico reconstruido, {report.prospective_only_artifacts} solo en seguimiento prospectivo</p>
      {results.length === 0 ? <p>En espera de liquidaciones deportivas verificadas para este filtro.</p> : <>
        <h2 className="text-lg font-semibold">Precisión predictiva</h2>
        <p className="text-sm text-slate-400">Cada candidato se compara con Original en sus mismas predicciones. La cobertura puede variar entre métodos.</p>
        <div className="overflow-x-auto"><table className="w-full text-left text-sm">
          <thead><tr>{["Método","Partidos","Predicciones","Brier","Δ vs Original","Log Loss","Error de calibración","AUC","Muestra"].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
          <tbody>{results.map(({method, candidate, original, brier_delta, insufficient_sample}) => <tr key={method}>
            {[labels[method], candidate.matches, candidate.n, number(candidate.brier), number(brier_delta),
              number(candidate.log_loss), number(candidate.ece), number(candidate.auc), insufficient_sample ? "Insuficiente" : "Suficiente"]
              .map((value,index) => <td className="p-2" key={index}>{value}</td>)}
          </tr>)}</tbody>
        </table></div>
        <details><summary>Por familia de mercado</summary>
          <ul className="space-y-2 py-2 text-sm">{families.map(row => <li key={`${row.method}:${row.market}`}>
            {labels[row.method]} · {row.market} · {row.candidate.matches} partidos · Brier {number(row.candidate.brier)} frente a {number(row.original.brier)}
          </li>)}</ul>
        </details>
        <details><summary>Detalle por competición y mercado</summary>
          <ul className="space-y-2 py-2 text-sm">{breakdown.map(row => <li key={`${row.method}:${row.competition}:${row.market}`}>
            {labels[row.method]} · {row.competition} · {row.market} · {row.candidate.matches} partidos · Brier {number(row.candidate.brier)} frente a {number(row.original.brier)}
          </li>)}</ul>
        </details>
      </>}
      <h2 className="text-lg font-semibold">Selecciones y resultado virtual</h2>
      <p className="text-sm text-slate-400">Una unidad por selección, con cuota congelada y liquidación deportiva tradicional. Los cambios se calculan frente a Original.</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{["Método","Selecciones","Aciertos","Fallos","Altas","Bajas","Mercado distinto","Beneficio (u.)","ROI"].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
        <tbody>{Object.entries(report.selection).map(([method, row]) => <tr key={method}>
          {[labels[method], row.selected, row.hits, row.misses, row.appeared, row.disappeared, row.changed,
            row.settled ? number(row.virtual_profit, 2) : "—", row.roi === null ? "—" : `${number(row.roi * 100, 2)} %`]
            .map((value,index) => <td className="p-2" key={index}>{value}</td>)}
        </tr>)}</tbody>
      </table></div>
    </>}
  </main>;
}
