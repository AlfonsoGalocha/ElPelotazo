import {ResponsiveTable} from "@/components/ResponsiveTable";
import type { CrossCategoryContext as CrossCategoryContextData } from "@/lib/api";
import { MARKET_DISPLAY_NAMES } from "@/types";

const TIER_LABELS: Record<number, string> = {
  0: "Máximo nivel seguido (liga top / continental)",
  1: "Segunda categoría",
  2: "Tercera categoría (p. ej. Primera RFEF)",
  3: "Cuarta categoría (p. ej. Segunda RFEF)",
  // AFC Champions League Elite: cada tier 10..23 es un PAIS (ver
  // backend/app/models/cross_category/rating.py::COMPETITION_TIER),
  // nunca una division dentro del mismo pais como en Copa del Rey.
  10: "Arabia Saudí (Saudi Pro League)",
  11: "Emiratos Árabes Unidos (UAE Pro League)",
  12: "Catar (Qatar Stars League)",
  13: "Japón (J1 League)",
  14: "Corea del Sur (K League 1)",
  15: "China (Chinese Super League)",
  16: "Tailandia (Thai League 1)",
  17: "Uzbekistán (Uzbekistan Super League)",
  18: "Irán (Persian Gulf Pro League)",
  19: "Australia (A-League)",
  20: "Vietnam (V.League 1)",
  21: "Malasia (Malaysia Super League)",
  22: "Jordania (Jordan Pro League)",
  23: "Irak (Iraqi Premier League)",
};

const COVERAGE_LABELS: Record<string, string> = {
  A: "Histórico completo (≥30 partidos)",
  B: "Histórico suficiente (10-29 partidos)",
  C: "Histórico parcial (3-9 partidos) — estimación muy influida por la media de su categoría",
  D: "Evidencia insuficiente",
};

const ABSTAIN_REASON_LABELS: Record<string, string> = {
  evidencia_insuficiente: "Al menos uno de los dos equipos tiene muy pocos partidos reales disponibles.",
  categoria_desconocida: "No se pudo determinar la categoría de uno de los dos equipos.",
  desnivel_de_categoria_no_estimado: "Nunca se ha visto un cruce real entre estas dos categorías, así que el desnivel entre ellas no se puede estimar todavía.",
};

function TeamCard({ label, team }: { label: string; team: CrossCategoryContextData["home_team"] }) {
  if (!team) return null;
  return (
    <div className="flex-1 rounded border border-surface-border px-3 py-2">
      <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-sm text-slate-200">
        {team.tier !== null && team.tier !== undefined ? TIER_LABELS[team.tier] ?? `Categoría ${team.tier}` : "Categoría desconocida"}
      </div>
      <div className="text-xs text-slate-400">
        {team.n_matches ?? 0} partidos reales en nuestro histórico
        {team.coverage && <span> · {COVERAGE_LABELS[team.coverage] ?? team.coverage}</span>}
      </div>
      {team.elo != null && <div className="text-xs text-slate-500">Elo global: {team.elo.toFixed(0)}</div>}
    </div>
  );
}

export default function CrossCategoryContext({ context }: { context: CrossCategoryContextData }) {
  if (!context.available) return null;

  return (
    <section className="rounded-lg border border-sky-500/20 bg-sky-500/5 p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-sky-400">Motor entre categorías (experimental)</h2>
        <span className="rounded bg-sky-500/20 px-2 py-0.5 text-xs text-sky-300">Fuera del ranking principal</span>
      </div>

      {context.abstained ? (
        <p className="text-sm text-slate-400">
          Sin predicción para este partido: {ABSTAIN_REASON_LABELS[context.abstain_reason ?? ""] ?? context.abstain_reason ?? "evidencia insuficiente."}
        </p>
      ) : (
        <>
          <div className="flex flex-col gap-2 sm:flex-row">
            <TeamCard label="Local" team={context.home_team} />
            <TeamCard label="Visitante" team={context.away_team} />
          </div>

          {context.tier_offset_home !== context.tier_offset_away && (
            <p className="mt-2 text-xs text-slate-400">
              Desnivel de categoría estimado a partir de cruces reales ya disputados entre estas categorías
              (nunca asumido): {(((context.tier_offset_home ?? 0) - (context.tier_offset_away ?? 0))).toFixed(2)} en escala
              logarítmica de goles, a favor del equipo de mayor categoría.
            </p>
          )}

          {context.elo_blend_weight != null && (
            <p className="mt-1 text-xs text-slate-400">
              Probabilidad de 1X2 mezclada al {(context.elo_blend_weight * 100).toFixed(0)}% con un rating Elo
              calculado sobre todo el historial cruzado de competiciones ya disponible.
            </p>
          )}

          {context.markets && (
            <div className="mt-3 overflow-x-auto">
              <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
                <thead>
                  <tr>
                    {["Mercado", "Probabilidad", "Confianza", "Intervalo de incertidumbre"].map((label) => (
                      <th key={label} scope="col" className="p-1.5 text-xs text-slate-500">{label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(context.markets).map(([key, m]) => {
                    const [market, selection] = key.split(":");
                    const label = MARKET_DISPLAY_NAMES[market] ?? market;
                    const suffix = selection === "home" ? " (local)" : selection === "away" ? " (visitante)" : "";
                    return (
                    <tr key={key} className="border-t border-surface-border/60">
                      <td className="p-1.5">{label}{suffix}</td>
                      <td className="p-1.5">{(m.probability * 100).toFixed(1)} %</td>
                      <td className="p-1.5 text-slate-400">{(m.confidence * 100).toFixed(0)} %</td>
                      <td className="p-1.5 text-slate-400">
                        {m.uncertainty_low != null && m.uncertainty_high != null
                          ? `${(m.uncertainty_low * 100).toFixed(0)}–${(m.uncertainty_high * 100).toFixed(0)} %`
                          : "—"}
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </ResponsiveTable>
            </div>
          )}
        </>
      )}

      {context.validation_note && (
        <p className="mt-3 rounded border border-amber-500/20 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
          {context.validation_note}
        </p>
      )}
    </section>
  );
}
