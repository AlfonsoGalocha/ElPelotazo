import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import { getModelLearning } from "@/lib/api";

const timestamp = new Intl.DateTimeFormat("es-ES", {
  timeZone: "Europe/Madrid", dateStyle: "short", timeStyle: "short",
});
type MarketEvidence = { settled: number; paired: number;
  scores: Record<string, { brier: number; log_loss: number; ece: number }> };
type ExperimentalEvidence = {
  experimental_capture_count?: number;
  experimental_research?: Record<string, MarketEvidence>;
  experimental_by_version?: Record<string, Record<string, MarketEvidence>>;
};

function ExperimentalMarketTable({markets}: {markets: Record<string, MarketEvidence>}) {
  return <div className="overflow-x-auto">
    <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
      <thead><tr>{["Mercado", "Estrategia", "Pares", "Liquidados", "Brier", "Log Loss", "ECE"].map(label =>
        <th className="px-2 py-1" key={label}>{label}</th>)}</tr></thead>
      <tbody>{Object.entries(markets).flatMap(([market, {settled, paired, scores}]) => {
        const entries = Object.entries(scores);
        return (entries.length ? entries : [["Sin muestra pareada", undefined] as const]).map(([name, result]) =>
          <tr className="border-t border-surface-border" key={market + name}>
            {[market, name, paired, settled, result && number(result.brier), result && number(result.log_loss), result && number(result.ece)]
              .map((value, i) => <td className="px-2 py-1" key={i}>{value ?? "—"}</td>)}
          </tr>);
      })}</tbody>
    </ResponsiveTable>
  </div>;
}

const number = (value: number) => value.toLocaleString("es-ES", { maximumFractionDigits: 4 });

export default async function LearningPage() {
  const rows = await getModelLearning().catch(() => null);
  return (
    <main className="space-y-4">
      <Link href="/technical?tab=models" className="text-sm text-accent">Ver tabla de modelos en Administración técnica</Link>
      <h1 className="text-2xl font-bold">Aprendizaje del modelo</h1>
      <p className="text-sm text-slate-400">Comparación de pronósticos congelados antes del inicio. La promoción sigue bloqueada mientras falte certificar la disponibilidad histórica de los datos.</p>
      {!rows && <p>No se pudo consultar el aprendizaje.</p>}
      {rows?.map(row => {
        const research: ExperimentalEvidence = row as typeof row & ExperimentalEvidence;
        const experimental = research.experimental_capture_count !== undefined;
        return (
        <section key={row.competition} className="space-y-2 rounded-lg border border-surface-border bg-card p-4">
          <h2 className="font-semibold">{row.name}{experimental && " · Experimental"}</h2>
          <p className="text-sm text-slate-300">Titular {row.titular ? `#${row.titular.id}` : "sin versión en servicio"} · Candidato {row.candidate ? `#${row.candidate.id}` : "pendiente"}</p>
          {row.titular?.certification === "inconsistent_training_cutoff" && (
            <p className="text-sm text-amber-300">Titular heredado con fecha de entrenamiento incoherente. Procedencia temporal sin certificar.</p>
          )}
          {row.candidate && (
            <p className="text-sm text-slate-400">Entrenado {timestamp.format(new Date(row.candidate.trained_at))} · Última jornada en ajuste {row.candidate.last_round ?? "sin certificar"} · Partidos nuevos en ajuste {row.candidate.new_fit_matches ?? "sin verificar"}</p>
          )}
          <p className="text-sm text-amber-300">
            {experimental ? `${research.experimental_capture_count} cortes experimentales · Promoción bloqueada` :
              row.comparison_status === "no_titular" ? "Sin titular para comparar" : row.comparison_status === "insufficient_sample" ? "Muestra prospectiva insuficiente" : "Comparación prospectiva disponible"}{!experimental && " · Promoción bloqueada"}
          </p>
          {Object.keys(row.metrics).length > 0 && (
            <div className="overflow-x-auto">
              <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
                <thead><tr>{["Mercado", "Partidos", "Brier titular", "Brier candidato", "Log Loss titular", "Log Loss candidato"].map(label => <th key={label} className="px-2 py-1">{label}</th>)}</tr></thead>
                <tbody>{Object.entries(row.metrics).map(([market, metric]) => (
                  <tr className="border-t border-surface-border" key={market}>
                    {[market, metric.matches, number(metric.titular.brier), number(metric.candidate.brier), number(metric.titular.log_loss), number(metric.candidate.log_loss)].map((value, index) => <td key={index} className="px-2 py-1">{value}</td>)}
                  </tr>
                ))}</tbody>
              </ResponsiveTable>
            </div>
          )}
          {research.experimental_research && Object.keys(research.experimental_research).length > 0 && (
            <details className="text-sm text-slate-300">
              <summary className="cursor-pointer">Mercado sin margen y modelos sobre los mismos resultados</summary>
              <ExperimentalMarketTable markets={research.experimental_research}/>
              {Object.entries(research.experimental_by_version ?? {}).map(([id, markets]) =>
                <details key={id}><summary className="cursor-pointer">Versión #{id}</summary>
                  <ExperimentalMarketTable markets={markets}/>
                </details>)}
            </details>
          )}
          <details className="text-sm text-slate-400">
            <summary className="cursor-pointer">Historial de versiones</summary>
            {row.history.map(version => <p key={version.id}>#{version.id} · {timestamp.format(new Date(version.created_at))} · {{in_service:"En servicio", inactive:"Sin promover", legacy:"Heredada"}[version.state]}</p>)}
          </details>
        </section>
      );})}
    </main>
  );
}
