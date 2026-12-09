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
type Selection = {selected: number; settled: number; appeared: number; disappeared: number; changed: number; virtual_profit: number; roi: number | null};
type Report = {
  as_of: string; captured: number; settled_matches: number; evaluated_matches: number; last_capture: string | null;
  artifacts: string[]; metrics: {method: string; competition: string; market: string; candidate: Score; original: Score}[];
  competitions: string[];
  selection: Record<string, Selection>;
};
type Search = {limit?: string; scope?: string; band?: string; competition?: string};
const bands = ["principal", "1.20-1.34", "1.35-1.50", "1.51-1.70", "1.71-1.90", "1.20-1.90", "1.30-1.70"];
const number = (value: number | null, digits = 4) =>
  value === null ? "—" : value.toLocaleString("es-ES", {minimumFractionDigits: digits, maximumFractionDigits: digits});
const date = (value: string) => new Date(value).toLocaleString("es-ES", {timeZone: "Europe/Madrid"});

export default async function CalibrationShadow({searchParams}: {searchParams: Search}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(searchParams)) if (value) params.set(key, value);
  const report = await apiFetch<Report>(`/publications/calibration-shadow?${params}`).catch(() => null);
  const results = report?.metrics.filter(row => row.market === "all") ?? [];
  const breakdown = report?.metrics.filter(row => row.market !== "all") ?? [];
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
      <p className="text-sm text-slate-400">Actualizado {date(report.as_of)}{report.last_capture && ` · Última captura ${date(report.last_capture)}`}</p>
      {results.length === 0 ? <p>En espera de liquidaciones deportivas verificadas para este filtro.</p> : <>
        <h2 className="text-lg font-semibold">Precisión predictiva</h2>
        <p className="text-sm text-slate-400">Cada candidato se compara con Original en sus mismas predicciones. La cobertura puede variar entre métodos.</p>
        <div className="overflow-x-auto"><table className="w-full text-left text-sm">
          <thead><tr>{["Método","Partidos","Predicciones","Brier","Brier Original","Log Loss","Error de calibración","AUC"].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
          <tbody>{results.map(({method, candidate, original}) => <tr key={method}>
            {[labels[method], candidate.matches, candidate.n, number(candidate.brier), number(original.brier),
              number(candidate.log_loss), number(candidate.ece), number(candidate.auc)]
              .map((value,index) => <td className="p-2" key={index}>{value}</td>)}
          </tr>)}</tbody>
        </table></div>
        <details><summary>Detalle por competición y mercado</summary>
          <ul className="space-y-2 py-2 text-sm">{breakdown.map(row => <li key={`${row.method}:${row.competition}:${row.market}`}>
            {labels[row.method]} · {row.competition} · {row.market} · {row.candidate.matches} partidos · Brier {number(row.candidate.brier)} frente a {number(row.original.brier)}
          </li>)}</ul>
        </details>
      </>}
      <h2 className="text-lg font-semibold">Selecciones y resultado virtual</h2>
      <p className="text-sm text-slate-400">Una unidad por selección, con cuota congelada y liquidación deportiva tradicional. Los cambios se calculan frente a Original.</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{["Método","Selecciones","Liquidadas","Altas","Bajas","Mercado distinto","Beneficio (u.)","ROI"].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
        <tbody>{Object.entries(report.selection).map(([method, row]) => <tr key={method}>
          {[labels[method], row.selected, row.settled, row.appeared, row.disappeared, row.changed,
            row.settled ? number(row.virtual_profit, 2) : "—", row.roi === null ? "—" : `${number(row.roi * 100, 2)} %`]
            .map((value,index) => <td className="p-2" key={index}>{value}</td>)}
        </tr>)}</tbody>
      </table></div>
    </>}
  </main>;
}
