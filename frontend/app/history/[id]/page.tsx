import {ResponsiveTable} from "@/components/ResponsiveTable";
import { notFound } from "next/navigation";
import { getHistoryDetail } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import { MARKET_DISPLAY_NAMES } from "@/types";
import type { HistoryPrediction } from "@/types";
import AnomalyBadges from "@/components/AnomalyBadge";

// Fase 4 (seccion 8): detalle histórico de UN partido finalizado -- TODAS
// sus predicciones (no solo la mejor) comparadas contra la realidad, para
// poder auditar por qué el modelo eligió lo que eligió.
// Mismo criterio de colores que HistoryBoard.tsx: gris para pendiente Y
// anulada (texto distinto para no confundirlas), amarillo para media
// ganancia/perdida (sin mercado real que las produzca todavia).
function ResultCell({ prediction }: { prediction: HistoryPrediction }) {
  if (prediction.settlement_status === "void") {
    return <span className="text-xs font-semibold text-slate-500">ANULADA</span>;
  }
  if (prediction.settlement_status === "half_won" || prediction.settlement_status === "half_lost") {
    return (
      <span className="text-xs font-semibold text-amber-400">
        {prediction.settlement_status === "half_won" ? "MEDIA GANANCIA" : "MEDIA PÉRDIDA"}
      </span>
    );
  }
  if (prediction.settlement_verification === "unverified" || prediction.settlement_verification === "disputed") {
    return <span className="text-xs text-slate-400">{prediction.settlement_verification === "disputed" ? "Liquidación discrepante" : "Córners sin verificar"}</span>;
  }
  if (prediction.is_correct === null) {
    return <span className="text-xs text-slate-500">sin resolver</span>;
  }
  return prediction.is_correct ? (
    <span className="text-xs font-semibold text-emerald-400">ACERTADA ✓</span>
  ) : (
    <span className="text-xs font-semibold text-red-400">FALLADA ✕</span>
  );
}

// Closing Line Value (ver backend/app/market/clv.py): cuanto se movio la
// cuota entre generar la prediccion y el cierre del mercado. Distinto de
// "acertada/fallada" a proposito -- un CLV positivo consistente es señal
// de valor real detectado antes de que el mercado se moviera, con
// independencia de si ESTA prediccion concreta acerto o no.
function ClvCell({ prediction }: { prediction: HistoryPrediction }) {
  if (prediction.closing_line_value === null) {
    return <span className="text-xs text-slate-500">—</span>;
  }
  const pct = prediction.closing_line_value * 100;
  const color = pct > 0 ? "text-edge-positive" : pct < 0 ? "text-edge-negative" : "text-slate-400";
  return (
    <span className={`text-xs ${color}`} title="Closing Line Value: cuanto se movio la cuota desde que se generó la predicción hasta el cierre del mercado">
      {pct >= 0 ? "+" : ""}
      {pct.toFixed(1)}%
    </span>
  );
}

export default async function HistoryDetailPage({ params }: { params: { id: string } }) {
  const matchId = Number(params.id);
  if (Number.isNaN(matchId)) notFound();

  const data = await getHistoryDetail(matchId).catch(() => null);
  if (!data) notFound();

  const { match, predictions, best_prediction_id } = data;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <div className="text-xs uppercase tracking-wide text-slate-500">
          {match.competition.name}
          {match.matchday != null && ` · Jornada ${match.matchday}`}
        </div>
        <h1 className="text-2xl font-semibold text-slate-100">
          {match.home_team.canonical_name} <span className="text-slate-500">vs</span>{" "}
          {match.away_team.canonical_name}
        </h1>
        <div className="text-sm text-slate-500">
          {formatMatchDateTime(match.kickoff_utc)} · Resultado final:{" "}
          <span className="font-semibold text-slate-200">
            {match.home_goals} - {match.away_goals}
          </span>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-surface-border">
        <ResponsiveTable className="w-full text-sm">
          <thead className="bg-surface-raised text-left text-[11px] uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">Mercado</th>
              <th className="px-3 py-2">Modelo</th>
              <th className="px-3 py-2">Calibrada</th>
              <th className="px-3 py-2">Mercado</th>
              <th className="px-3 py-2">Cuota</th>
              <th className="px-3 py-2">Edge</th>
              <th className="px-3 py-2">EV</th>
              <th className="px-3 py-2">CLV</th>
              <th className="px-3 py-2">Resultado real</th>
              <th className="px-3 py-2">Estado</th>
            </tr>
          </thead>
          <tbody>
            {predictions.map((p) => (
              <tr key={p.id} className="border-t border-surface-border">
                <td className="px-3 py-2 text-slate-200">
                  <div className="flex items-center gap-1.5">
                    {p.id === best_prediction_id && <span className="text-amber-400">★</span>}
                    {MARKET_DISPLAY_NAMES[p.market] ?? p.market}
                  </div>
                  {p.anomaly_flags?.length > 0 && (
                    <div className="mt-1">
                      <AnomalyBadges flags={p.anomaly_flags} />
                    </div>
                  )}
                  {/* Pedido real de usuario: "que el modelo pueda aprender
                      de sus propios fallos" empieza por poder VER por que
                      se equivocó -- mismos factores reales del modelo
                      (nunca inventados) que ya usa /predictions/{id}/detail. */}
                  {p.explanation?.length > 0 && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-[11px] text-slate-500 hover:text-slate-300">
                        ¿Por qué predijo esto?
                      </summary>
                      <ul className="mt-1 flex flex-col gap-0.5 text-[11px] text-slate-400">
                        {p.explanation.map((f, i) => (
                          <li key={i}>
                            {f.direction === "increases_probability" ? "↑" : "↓"} {f.display_name}
                            {f.contribution != null && ` (${(f.contribution * 100).toFixed(1)}%)`}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </td>
                <td className="px-3 py-2">{(p.model_probability * 100).toFixed(1)}%</td>
                <td className="px-3 py-2 text-slate-300">
                  {p.calibrated_probability !== null ? `${(p.calibrated_probability * 100).toFixed(1)}%` : "—"}
                </td>
                <td className="px-3 py-2">
                  {p.market_probability !== null ? `${(p.market_probability * 100).toFixed(1)}%` : "—"}
                </td>
                <td className="px-3 py-2">{p.market_odds !== null ? p.market_odds.toFixed(2) : "—"}</td>
                <td className="px-3 py-2">{p.edge !== null ? `${(p.edge * 100).toFixed(1)} pp` : "—"}</td>
                <td className="px-3 py-2">
                  {p.expected_value !== null ? (
                    <span className={p.expected_value >= 0 ? "text-edge-positive" : "text-edge-negative"}>
                      {p.expected_value >= 0 ? "+" : ""}
                      {(p.expected_value * 100).toFixed(1)}%
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td className="px-3 py-2">
                  <ClvCell prediction={p} />
                </td>
                <td className="px-3 py-2 text-slate-300">{p.actual_result ?? "—"}</td>
                <td className="px-3 py-2">
                  <ResultCell prediction={p} />
                </td>
              </tr>
            ))}
            {predictions.length === 0 && (
              <tr>
                <td colSpan={10} className="px-3 py-4 text-center text-slate-500">
                  Sin predicciones guardadas para este partido.
                </td>
              </tr>
            )}
          </tbody>
        </ResponsiveTable>
      </div>
    </div>
  );
}
