import Link from "next/link";
import {apiFetch} from "@/lib/api";

const labels: Record<string, string> = {
  original: "Original", corrected: "Corregida activa", coherence_only: "Solo coherencia",
  platt: "Platt", beta: "Beta", temperature: "Temperatura multiclase",
  regularized_isotonic: "Isotónica regularizada", partial: "Corrección parcial", hierarchical: "Jerárquica",
};
type Score = {n: number; matches: number; brier: number; log_loss: number; ece: number};
type MetricRow = {
  method: string; competition: string; market: string; candidate: Score; original: Score;
  brier_delta: number; log_loss_delta: number; insufficient_sample: boolean;
};
type Selection = {
  selected: number; settled: number; hits: number; misses: number;
  appeared: number; disappeared: number; changed: number; virtual_profit: number; roi: number | null;
};
type Evolution = {day: string; n: number; brier: number; original_brier: number};
type ArtifactSummary = {hash: string; competition: string; base_version_id: number; trained_at: string; evaluation_status: string | null};
type Report = {
  captured: number; settled_matches: number; evaluated_matches: number;
  last_trained_at: string | null; reconstructed_artifacts: number; prospective_only_artifacts: number;
  artifacts: ArtifactSummary[]; metrics: MetricRow[]; evolution: Record<string, Evolution[]>; selection: Record<string, Selection>;
};

const number = (value: number | null, digits = 4) =>
  value === null ? "—" : value.toLocaleString("es-ES", {minimumFractionDigits: digits, maximumFractionDigits: digits});
const signed = (value: number, digits = 4) => `${value <= 0 ? "" : "+"}${number(value, digits)}`;
const date = (value: string | null) => value ? new Date(value).toLocaleString("es-ES", {timeZone: "Europe/Madrid"}) : "—";

export default async function ExperimentalCalibration() {
  const report = await apiFetch<Report>("/publications/calibration-shadow").catch(() => null);
  if (!report) return null;
  const overall = report.metrics.filter(row => row.competition === "all" && row.market === "all" && row.method !== "market");
  const families = report.metrics.filter(row => row.competition === "family" && row.method !== "market");
  const trend = Object.entries(report.evolution).filter(([, points]) => points.length > 0);
  return <details className="rounded-xl border border-surface-border bg-card p-4 sm:p-5 text-sm">
    <summary className="cursor-pointer font-semibold">Calibración experimental (en sombra)</summary>
    <p className="mt-2 text-slate-400">
      Seguimiento prospectivo (capturado en vivo desde la primera liquidación, nunca con información futura),
      separado del histórico reconstruido que valida cada artefacto antes de aparecer aquí.
      No sustituye a Corregida ni a las ocho estrategias activas: es puramente descriptivo.
    </p>
    <p className="mt-2 text-slate-300">
      {report.captured} capturas · {report.settled_matches} partidos liquidados · {report.evaluated_matches} evaluados
      {" · "}último entrenamiento {date(report.last_trained_at)}
      {" · "}{report.reconstructed_artifacts} artefactos con histórico reconstruido, {report.prospective_only_artifacts} solo con seguimiento prospectivo
    </p>
    {overall.length === 0 ? <p className="mt-2 text-slate-400">En espera de liquidaciones deportivas verificadas.</p> : <>
      <div className="mt-3 overflow-x-auto"><table className="w-full text-left">
        <thead><tr>{["Método", "Partidos", "Predicciones", "Brier", "Δ vs Original", "Log Loss", "Error cal.", "Muestra"].map(label =>
          <th className="p-1.5" key={label}>{label}</th>)}</tr></thead>
        <tbody>{overall.map(row => <tr key={row.method}>
          <td className="p-1.5">{labels[row.method] ?? row.method}</td>
          <td className="p-1.5">{row.candidate.matches}</td>
          <td className="p-1.5">{row.candidate.n}</td>
          <td className="p-1.5">{number(row.candidate.brier)}</td>
          <td className="p-1.5">{signed(row.brier_delta)}</td>
          <td className="p-1.5">{number(row.candidate.log_loss)}</td>
          <td className="p-1.5">{number(row.candidate.ece)}</td>
          <td className="p-1.5">{row.insufficient_sample ? "Insuficiente" : "Suficiente"}</td>
        </tr>)}</tbody>
      </table></div>
      <details className="mt-2"><summary className="cursor-pointer text-slate-300">Por familia de mercado</summary>
        <ul className="mt-2 space-y-1 text-slate-300">{families.map(row => <li key={`${row.method}:${row.market}`}>
          {labels[row.method] ?? row.method} · {row.market} · {row.candidate.matches} partidos · Brier {number(row.candidate.brier)} ({signed(row.brier_delta)} vs Original)
        </li>)}</ul>
      </details>
      <details className="mt-2"><summary className="cursor-pointer text-slate-300">Evolución acumulada</summary>
        <div className="mt-2 overflow-x-auto"><table className="w-full text-left">
          <thead><tr>{["Método", "Días con datos", "Δ Brier primer día", "Δ Brier último día"].map(label =>
            <th className="p-1.5" key={label}>{label}</th>)}</tr></thead>
          <tbody>{trend.filter(([method]) => method !== "market").map(([method, points]) => {
            const first = points[0], last = points[points.length - 1];
            return <tr key={method}>
              <td className="p-1.5">{labels[method] ?? method}</td>
              <td className="p-1.5">{points.length}</td>
              <td className="p-1.5">{signed(first.brier - first.original_brier)}</td>
              <td className="p-1.5">{signed(last.brier - last.original_brier)}</td>
            </tr>;
          })}</tbody>
        </table></div>
      </details>
    </>}
    <div className="mt-3 overflow-x-auto"><table className="w-full text-left">
      <thead><tr>{["Método", "Selecciones", "Aciertos", "Fallos", "Beneficio (u.)", "ROI"].map(label =>
        <th className="p-1.5" key={label}>{label}</th>)}</tr></thead>
      <tbody>{Object.entries(report.selection).filter(([method]) => method !== "market").map(([method, row]) => <tr key={method}>
        <td className="p-1.5">{labels[method] ?? method}</td>
        <td className="p-1.5">{row.selected}</td>
        <td className="p-1.5">{row.hits}</td>
        <td className="p-1.5">{row.misses}</td>
        <td className="p-1.5">{row.settled ? number(row.virtual_profit, 2) : "—"}</td>
        <td className="p-1.5">{row.roi === null ? "—" : `${number(row.roi * 100, 2)} %`}</td>
      </tr>)}</tbody>
    </table></div>
    <Link href="/opportunity-performance/strategies/calibration-shadow" className="mt-3 inline-block text-teal-300">Ver detalle completo, por competición y rango de cuotas →</Link>
  </details>;
}
