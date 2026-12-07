import type {EarlyPayoutStats, SettlementDetails} from "@/components/LabSettlement";
// Vocabulario propio del Laboratorio de Capital -- no se comparte con
// frontend/app/opportunity-performance/strategies/dashboard.ts porque los
// parámetros de consulta difieren (método, capital inicial, modo de banca,
// ámbito de mercado). Las 8 estrategias son las mismas que en el
// Laboratorio de Estrategias; se duplican aquí sus etiquetas (8 líneas)
// para no acoplar este módulo al suyo.
import type {CapitalFilters} from "./Filters";

export const route = "/capital-lab";

export const STRATEGY_LABELS: Record<string, string> = {
  original: "Modelo original", corregida: "Calibración corregida", mixta_80_20: "Mezcla 80/20",
  mixta_65_35: "Mezcla 65/35", mixta_50_50: "Mezcla 50/50", mixta_35_65: "Mezcla 35/65",
  mixta_20_80: "Mezcla 20/80", mercado: "Mercado independiente",
};
export const STRATEGY_SHORT = ["Original", "Corregida", "80/20", "65/35", "50/50", "35/65", "20/80", "Mercado"];

export const METHOD_LABELS: Record<string, string> = {
  fijo_10: "Importe fijo (10 €)", pct_baja_1: "% capital — baja (1 %)", pct_media_2: "% capital — media (2 %)",
  pct_alta_5: "% capital — alta (5 %, estrés)", reinversion_estandar: "Reinversión de beneficios",
  reserva_50: "Capital protegido (reserva 50 %)", kelly_prudente: "Kelly fraccionado — prudente",
  kelly_moderado: "Kelly fraccionado — moderado",
  optima_retrospectiva: "Capitalización Matemática Optimizada",
  cai_prudente: "CAI v1 prudente", cai_equilibrada: "CAI v1 equilibrada", cai_intensiva: "CAI v1 intensiva",
  cai_v2_compuesta: "CAI v2 compuesta", cai_v2_riesgo: "CAI v2 riesgo adaptativo", cai_v2_proteccion: "CAI v2 protección",
};
export const METHOD_FAMILY: Record<string, string> = {
  fijo_10: "fixed", pct_baja_1: "percent", pct_media_2: "percent", pct_alta_5: "percent",
  reinversion_estandar: "reinvestment", reserva_50: "reserve", kelly_prudente: "kelly", kelly_moderado: "kelly",
  optima_retrospectiva: "optimal_fraction",
  cai_prudente: "cai", cai_equilibrada: "cai", cai_intensiva: "cai",
  cai_v2_compuesta: "cai", cai_v2_riesgo: "cai", cai_v2_proteccion: "cai",
};
export const STRESS_TEST_METHODS = new Set(["pct_alta_5"]);
// Identificador reservado (nunca una fila real de CapitalMethodConfig):
// "calcula la fraccion optima ahora, sobre los filtros activos". Las
// configuraciones congeladas (modo B) tienen su propio nombre y aparecen
// solas en `custom_methods`.
export const OPTIMAL_RETROSPECTIVE_METHOD_NAME = "optima_retrospectiva";
export const HYPOTHETICAL_ACCURACY_RATES = [0.60, 0.65, 0.70, 0.72, 0.73, 0.735, 0.74, 0.75, 0.77, 0.80];

export const CAPITAL_BANDS = ["principal", "1.20-1.34", "1.35-1.50", "1.51-1.70", "1.71-1.90", "1.20-1.90", "1.30-1.70"];
export const bandLabel = (band: string) => band === "principal" ? "Principal · 1,35–1,90" :
  (band === "1.20-1.90" ? "Amplio · " : "") + band.replaceAll(".", ",").replace("-", "–");

export const tabs = {
  simulator: "Resumen", comparison: "Comparativa", evolution: "Evolución de banca",
  risk: "Análisis de riesgo", live: "Seguimiento en directo",
};
export type View = keyof typeof tabs;

export type Search = CapitalFilters & {
  tab?: View; compare_by?: "method" | "strategy";
  history_search?: string; history_status?: string; history_sort?: string; history_direction?: string;
  history_page?: string; history_size?: string; history_batch?: string;
};

export type CapitalSummary = {
  initial_capital_cents: number; final_capital_cents: number; available_cents: number; committed_cents: number;
  protected_reserve_cents: number; net_profit_cents: number; growth_pct: number | null; roi: number | null;
  volume_cents: number; operations: number; wins: number; losses: number; pending: number; abstained: number;
  early_payout?: EarlyPayoutStats; sports_wins?: number; sports_losses?: number;
  max_drawdown_cents: number; max_drawdown_pct: number; sample_size: number;
};
export function sportsAccuracy(summary?: CapitalSummary) {
  if (!summary) return null;
  const wins = summary.sports_wins ?? summary.wins;
  const settled = wins + (summary.sports_losses ?? summary.losses);
  return settled ? wins / settled : null;
}

export type CapitalTicket = SettlementDetails & {
  match_id: number; match: string; league: string; competition: string; kickoff: string; decision_at: string;
  market: string | null; probability: number | null; price: number | null; bookmaker: string | null;
  allocation?: import("@/components/CapitalAllocation").AllocationAudit | null;
  batch_id?:string|null; batch_size?:number|null; settlement_clock?:"observed"|"estimated"|null;
  adaptive?: {profile:string; version?:number; sizing_revision?:string;
    theoretical_uncapped_cents?:number; individual_cap_cents?:number; pre_proration_cents?:number;
    pre_round_cents?:number; batch_budget_cents?:number; proration_factor?:number; final_scale?:number;
    kelly?:number; drawdown?:number; historical_drawdown?:number; deterioration?:number;
    risk_drag?:number; uncertainty_drag?:number; correlation_penalty?:number; requested_cents?:number; equity_cents?:number; realized_net_cents?:number;
    effective_reserve_cents?:number; spendable_cents?:number; p_prediction:number; p_adapted:number; p_robust:number; fraction:number;
    uncertainty_width:number; posterior_sigma:number; batch_size:number; throttle:number;
    available_cents:number; committed_cents:number; cash_buffer_cents:number;
    history:{n:number; accuracy:number|null; roi:number|null}; recent:Record<string,{n:number;accuracy:number|null;roi:number|null}>};
  stake_cents: number; status: string; profit_cents: number | null; capital_before_cents: number;
  capital_available_before_cents?: number | null;
  capital_after_cents: number; reason: string; settled_at?: string | null; teams?: {name:string;logo_url:string|null}[];
};
export type CapitalHistoryPage = {rows: CapitalTicket[]; total: number; page: number; page_size: number};
export type EquityPoint = {at: string; equity_cents: number};
export type ComparisonRow = {strategy: string; method: string} & CapitalSummary;
export type RiskResult = {
  seed: number; n_paths: number; n_settled: number; assumptions: string; insufficient_data?: boolean;
  median_final_cents?: number; p5_final_cents?: number; p25_final_cents?: number; p75_final_cents?: number;
  p95_final_cents?: number; probability_of_loss?: number; max_drawdown_median_cents?: number;
  max_drawdown_p95_cents?: number; cvar_5pct_cents?: number;
  evidence_by_sample_size?: Record<string, {n: number; accuracy: number; profit_cents: number; roi: number}>;
  deterioration_scenarios?: string[];
  stress?: Record<string, {median_final_cents:number; probability_of_loss:number; cvar_5pct_cents:number}>;
};
export type OptimalCapitalizationAnalysis = {
  fraction: number | null; p_hat: number | null; n: number; wins: number; losses: number; voids: number;
  mean_price: number | null; degenerate: string[];
  breakeven_fixed: number | null; breakeven_compound: number | null;
  curve: {fraction: number; final_capital_cents: number}[];
  sensitivity: Record<string, {
    label: string; hypothetical_accuracy: number; median_final_capital_cents: number; median_profit_cents: number;
    median_growth_pct: number; median_max_drawdown_cents: number; median_min_capital_cents: number;
    median_worst_losing_streak: number; median_volume_cents: number; median_single_bet_commitment_cents: number;
  }>;
};
type CapitalChartPoint = EquityPoint & {before_cents:number;kind:string;count?:number;match?:string|null;round?:string|null;
  available_cents?:number;committed_cents?:number;reserve_cents?:number;drawdown_cents?:number};

export type CapitalReport = {
  mode: string; bankroll_mode: string; strategy: string; method: string; band: string; market_scope: string;
  method_family: string; is_stress_test: boolean; summary: CapitalSummary;
  history?: CapitalHistoryPage; equity_curve?: EquityPoint[];
  chart_curve?: CapitalChartPoint[];
  capital_timeline?: CapitalChartPoint[]; engine_version?:string;
  adaptive?: {max_committed_cents:number; milestones:{target:number;reached:boolean}[];
    timeline?:{at:string; kind:string; equity_cents:number; net_cents:number; committed_cents:number; available_cents:number; reserve_cents:number}[];
    initial_capital_cents?:number;
    points:{at:string; match_id:number; fraction:number; p_adapted:number; accuracy:number|null; committed_cents:number; stake_cents:number}[]};
  chart_clock?: "historical_settlement_estimate" | "ledger_settlement" | "adaptive_historical"; custom_methods?: string[];
  optimal_capitalization?: OptimalCapitalizationAnalysis; needs_freeze?: boolean;
  comparison_curves?: Record<string, NonNullable<CapitalReport["chart_curve"]>>;
  comparison?: {compare_by: string; note: string; rows: ComparisonRow[]};
  risk?: RiskResult;
  live?: {created_at: string | null; updated_at?: string | null; ledger_exists: boolean; recent_tickets: CapitalTicket[];
    scenarios?: {id:number;scope:string;created_at:string;updated_at:string;initial_capital_cents:number;
      available_cents:number;committed_cents:number;protected_reserve_cents:number;equity_cents:number;
      selected:number;settled:number}[]};
};

export const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
export const input = "min-h-9 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm text-slate-100 focus-visible:outline focus-visible:outline-accent";
export const chip = "shrink-0 rounded-md border px-3 py-2 text-sm focus-visible:outline focus-visible:outline-accent";
export const active = "border-accent/70 bg-accent/20 text-white";
export const idle = "border-surface-border text-slate-300 hover:bg-surface-raised";

const pct = new Intl.NumberFormat("es-ES", {style: "percent", maximumFractionDigits: 1});
const eur = new Intl.NumberFormat("es-ES", {style: "currency", currency: "EUR"});
export const rate = (n: number | null | undefined) => n == null ? "—" : pct.format(n);
export const money = (n: number | null | undefined) => n == null ? "—" : eur.format(n / 100);
export const tone = (n: number | null | undefined) => n == null || n === 0 ? "text-slate-400" : n > 0 ? "text-emerald-400" : "text-red-400";
export const outcomes: Record<string, [string, string]> = {
  won: ["Ganada", "text-emerald-400"], lost: ["Perdida", "text-red-400"], pending: ["Pendiente", "text-amber-300"],
  void: ["Anulada", "text-slate-400"], abstained: ["Abstención de capital", "text-slate-400"],
};

export function params(values: Search) {
  return new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] =>
    typeof entry[1] === "string" && entry[1] !== ""));
}
export const url = (values: Search) => `${route}?${params(values)}`;

export function reportQuery(search: Search, view: View | "export") {
  const eur = Number(search.initial_capital_eur);
  const values: Record<string, string | undefined> = {
    strategy: search.strategy, method: search.method, band: search.band, market_scope: search.market_scope,
    bankroll_mode: search.bankroll_mode, mode: search.mode,
    initial_capital_cents: Number.isFinite(eur) && eur > 0 ? String(Math.round(eur * 100)) : undefined,
    scope: search.scope, settlement_mode: search.settlement_mode === "early_payout" ? "early_payout" : undefined, competition: search.competition,
    period: search.period === "date" ? "custom" : search.period === "all" ? undefined : search.period, round_number: search.round_number, cohort: search.cohort,
    date_from: search.date_from, date_to: search.period === "date" ? search.date_from : search.date_to, compare_by: search.compare_by,
    history_search: search.history_search, history_status: search.history_status,
    history_sort: search.history_sort, history_direction: search.history_direction,
    history_page: search.history_page, history_size: search.history_size, history_batch: search.history_batch,
    view: view === "export" ? "export" : view,
  };
  return new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] =>
    typeof entry[1] === "string" && entry[1] !== ""));
}
