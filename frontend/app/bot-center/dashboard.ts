import {METHOD_LABELS as CONFIG_LABELS} from "../capital-lab/dashboard";

export const route = "/bot-center";
export const tabs = {
  summary: "Resumen", bots: "Bots activos", builder: "Constructor", arena: "Arena",
  supervisor: "Supervisor", elite: "Élite", evolution: "Evolución", capital: "Métodos de capital",
  history: "Histórico",
} as const;
export type View = keyof typeof tabs;
// Las 5 fases del encargo original ya estan implementadas -- ninguna
// pestana muestra datos inventados en ninguna vista.
export const PENDING_VIEWS: View[] = [];

export const STRATEGY_LABELS: Record<string, string> = {
  original: "Modelo original", corregida: "Calibración corregida", mixta_80_20: "Mezcla 80/20",
  mixta_65_35: "Mezcla 65/35", mixta_50_50: "Mezcla 50/50", mixta_35_65: "Mezcla 35/65",
  mixta_20_80: "Mezcla 20/80", mercado: "Mercado independiente",
};
export const BAND_LABELS: Record<string, string> = {
  principal: "Principal (1.35-1.90)", "1.20-1.34": "1.20 - 1.34", "1.35-1.50": "1.35 - 1.50",
  "1.51-1.70": "1.51 - 1.70", "1.71-1.90": "1.71 - 1.90", "1.20-1.90": "1.20 - 1.90",
};
export const METHOD_LABELS: Record<string, string> = {
  fixed: "Importe fijo", percent: "Porcentaje del disponible", reinvestment: "Reinversión de beneficios",
  reserve: "Importe fijo con reserva protegida", kelly: "Kelly fraccionado", cai: "Capitalización Adaptativa Inteligente",
};
export const FAMILY_LABELS: Record<string, string> = {
  static: "Estático", adaptive: "Adaptativo", competitive: "Competitivo",
};
export const STATUS_LABELS: Record<string, string> = {
  draft: "Borrador", active: "Activo", paused: "Pausado", archived: "Archivado",
};
export const COMPETITION_SCOPE_LABELS: Record<string, string> = {
  main: "Competiciones principales", experimental: "Competiciones experimentales", all: "Todas",
  individual: "Competiciones concretas",
};
export const MARKET_SCOPE_LABELS: Record<string, string> = {
  all: "Todos los mercados", no_corners: "Sin córners", corners_only: "Solo córners",
};

export type BotConfig = {
  id: number; version: number; name: string; description: string | null; family: string; strategy: string;
  band: string; capital_method: string; capital_method_params: Record<string, unknown>;
  initial_capital_cents: number; competition_scope: string; competition_codes: string[] | null;
  market_scope: string; allowed_markets: string[] | null; decision_timestamp_offset_minutes: number;
  exposure_rules: Record<string, unknown> | null; experimental_group: string | null;
  adaptive_policy: Record<string, unknown> | null; parent_bot_id: number | null; generation: number;
  change_reason: string | null; created_at: string;
};
export type BotLedger = {
  available_cents: number; committed_cents: number; protected_reserve_cents: number; realized_profit_cents: number;
  realized_loss_cents: number; peak_equity_cents: number; initial_capital_cents: number; equity_cents: number;
};
export type Bot = {
  id: number; status: string; status_changed_at: string; created_at: string; archived_at: string | null;
  config: BotConfig; ledger?: BotLedger;
};
export type Catalog = {
  strategies: string[]; bands: string[]; capital_methods: string[]; capital_methods_restricted: string[];
  competition_scopes: string[]; primary_competitions: string[]; experimental_competitions: string[];
  market_scopes: string[]; bot_families: string[];
  capital_configurations: {method:string; name:string; params:Record<string,unknown>}[];
};
export type DecisionRow = {
  id: number; bot_id?: number; match_id: number; strategy: string; band: string; decision_at: string;
  kickoff_utc: string; market: string | null; probability: number | null; odds_price: number | null;
  odds_age_minutes: number | null; stake_cents: number; decision: "selected" | "abstained"; reason: string;
  alternatives_discarded: {strategy_band: string; market: string | null; price: number | null; probability: number | null}[] | null;
  adaptive?: {profile:string; p_robust:number; available_cents:number; committed_cents:number; batch_size:number;
    history:{n:number;accuracy:number|null}};
  settled_at?:string|null;
  status: "won" | "lost" | "void" | "pending" | null; profit_cents: number | null;
};
export type DecisionPage = {total: number; page: number; page_size: number; rows: DecisionRow[]};

export const PERIOD_LABELS: Record<string, string> = {
  daily: "Diario", weekly: "Semanal", monthly: "Mensual", cumulative: "Acumulado",
};
export const ARENA_SORT_LABELS: Record<string, string> = {
  net_profit_cents: "Beneficio neto", final_capital_cents: "Capital final", roi: "ROI",
  hit_rate: "% de acierto", settled_count: "Resultados liquidados", max_drawdown_cents: "Drawdown",
  quality:"Puntuación multicriterio", stability: "Estabilidad", risk_adjusted_return: "Rentabilidad ajustada al riesgo",
  simulated_loss_probability: "Probabilidad simulada de pérdida", consistency: "Consistencia entre jornadas",
};
export type ArenaRow = {
  bot_id: number; name: string; strategy: string; band: string; capital_method: string; market_scope: string;
  competition_scope: string; experimental_group: string | null; status: string; period: string;
  period_start: string; settled_count: number; net_profit_cents: number; final_capital_cents: number;
  roi: number | null; hit_rate: number | null; max_drawdown_cents: number | null; stability: number | null;
  risk_adjusted_return: number | null; simulated_loss_probability: number | null; consistency: number | null;
  selection_fingerprint: string | null; computed_at: string;
  quality?:{lower:number; upper:number; coverage:number};
  wins:number; losses:number; evidence_state:string|null; supervisor_score:number|null;
  initial_capital_cents:number; capital_params:Record<string,unknown>;
  same_prediction_bot_ids?: number[]; shares_selection_fingerprint_with?: number[];
};
export type ArenaPage = {total: number; page: number; page_size: number; period: string; has_evidence:boolean; rows: ArenaRow[]};
export type CatalogStatus = {catalog_size: number; bots_generated: number; active: number; draft: number; fully_generated: boolean};

export const SUPERVISOR_STATES = [
  "experimental", "en_observacion", "prometedor", "candidato_elite", "elite", "en_deterioro", "archivado",
] as const;
export const SUPERVISOR_STATE_LABELS: Record<string, string> = {
  experimental: "Experimental", en_observacion: "En observación", prometedor: "Prometedor",
  candidato_elite: "Candidato a élite", elite: "Élite", en_deterioro: "En deterioro", archivado: "Archivado",
};
export const SUPERVISOR_STATE_TONE: Record<string, string> = {
  experimental: "text-slate-400", en_observacion: "text-slate-300", prometedor: "text-amber-300",
  candidato_elite: "text-sky-300", elite: "text-emerald-400", en_deterioro: "text-red-400",
  archivado: "text-slate-500",
};
export type SupervisorRow = {
  bot_id: number; name: string; strategy: string; band: string; capital_method: string; market_scope: string;
  status: string; run_at: string; state: string; n: number | null; z_full: number | null;
  z_out_of_sample: number | null; z_required_candidate?: number; z_required_elite?: number;
  brier: number | null; brier_baseline: number | null; isolated_dependency: boolean | null;
  correlated_group_size: number | null; correlation_adjustment: number | null;
  max_drawdown_cents: number | null; drawdown_ratio: number | null; roi: number | null;
  hit_rate: number | null; consistency: number | null; deteriorating: boolean | null;
  deterioration_z: number | null; simulated_loss_probability: number | null; reason?: string;
};
export type SupervisorPage = {total: number; page: number; page_size: number; rows: SupervisorRow[]};

export const CHAMPION_STATUS_LABELS: Record<string, string> = {
  crowned: "Coronado", vacated: "Vacante", unchanged: "Sin cambios",
};
export type ChallengerConsidered = {
  bot_id: number; state: string; evidence_score: number | null; sustained_days: number; eligible: boolean;
  reason_not_promoted: string | null;
};
export type ChampionRow = {
  category: string; decided_at: string; bot_id: number | null; bot_name?: string | null;
  previous_champion_bot_id: number | null; status: string; reason: string;
  considered_challengers: ChallengerConsidered[]; evaluation_window_start: string; evaluation_window_end: string;
};

export const EVOLUTION_STATUS_LABELS: Record<string, string> = {
  proposed: "Propuesta", approved: "Aprobada", rejected: "Rechazada", superseded: "Sustituida",
};
export type EvolutionProposalRow = {
  id: number; parent_bot_id: number; proposed_at: string; parameter_diff: Record<string, unknown>;
  justification: string; data_snapshot: Record<string, unknown>; status: string; reviewed_at: string | null;
  reviewed_by: string | null; review_note: string | null; child_bot_id: number | null;
};
export type LineageLink = {bot_id: number; name: string; generation: number; parent_bot_id: number | null};

// Fase 6 -- Supervisor, evaluacion de metodos de capital: solo lee lo que ya
// escribio el job nocturno `compute-bot-capital-bootstrap` (nunca se
// recalcula en el navegador).
export type CapitalMethodGroup = {
  category: string; capital_method: string; exposure_tier: string | null; n_bots: number;
  bootstrap_applicable: boolean; correlation_adjustment: number; multiple_comparison_warning: boolean;
};
export type CapitalBootstrapSummary = {
  applicable: boolean; reason?: string; hypothetical?: boolean; n_jornadas_reales?: number; n_paths?: number;
  median_final_capital_cents?: number | null; p5_final_capital_cents?: number | null;
  p95_final_capital_cents?: number | null; p_heavy_drawdown?: number | null; p_ruin?: number | null;
};
export type CapitalEvaluationRow = {
  bot_id: number; bot_name: string; category: string; capital_method: string; exposure_tier: string | null;
  rank: number; n_bots_in_group: number; correlation_adjustment: number;
  initial_capital_cents: number; current_capital_cents: number; net_profit_cents: number;
  mean_log_growth_per_bet: number | null; mean_log_growth_per_jornada: number | null;
  n: number; roi: number | null; max_drawdown_cents: number | null; consistency: number | null;
  current_drawdown_cents: number | null; bets_since_peak: number | null; jornadas_since_peak: number | null;
  max_exposure: number | null; avg_exposure: number | null; worst_jornada_exposure: number | null;
  sample: {settled_selections: number; distinct_matches: number; distinct_jornadas: number};
  insufficient_sample: boolean;
  progression_after_loss: {detected: boolean; mean_stake_after_loss_cents?: number; mean_stake_after_win_cents?: number};
  bootstrap: CapitalBootstrapSummary | null; warnings: string[];
};
export type CapitalEvaluationPage = {rows: CapitalEvaluationRow[]; run_at: string | null};
export type CapitalComparePayload = {
  bot_a: CapitalEvaluationRow; bot_b: CapitalEvaluationRow; p_a_over_b: number | null; sentence: string;
};

const eur = new Intl.NumberFormat("es-ES", {style: "currency", currency: "EUR"});
const pct = new Intl.NumberFormat("es-ES", {style: "percent", maximumFractionDigits: 1});
export const money = (n: number | null | undefined) => n == null ? "—" : eur.format(n / 100);
export const rate = (n: number | null | undefined) => n == null ? "—" : pct.format(n);
export const tone = (n: number | null | undefined) => n == null || n === 0 ? "text-slate-400" : n > 0 ? "text-emerald-400" : "text-red-400";

export function roi(ledger: BotLedger): number | null {
  const profit = ledger.realized_profit_cents - ledger.realized_loss_cents;
  const volume = ledger.realized_profit_cents + ledger.realized_loss_cents;
  return volume > 0 ? profit / volume : null;
}
export function growth(ledger: BotLedger): number | null {
  return ledger.initial_capital_cents > 0 ? (ledger.equity_cents - ledger.initial_capital_cents) / ledger.initial_capital_cents : null;
}

export function url(view: View, extra?: Record<string, string | undefined>) {
  const params = new URLSearchParams({tab: view, ...Object.fromEntries(Object.entries(extra ?? {}).filter(([, v]) => v != null) as [string, string][])});
  return `${route}?${params}`;
}

export type Paged<T> = {total:number; page:number; page_size:number; rows:T[]};
export type Query = Record<string,string|undefined>;
export type BotTotals = {active:number; paused:number; equity:number; initial:number; profit:number};
export const botUrl = (id:number) => `/bot-center/bots/${id}`;

export function options(values:string[], labels:Record<string,string>, empty="Todas") {
  return Object.fromEntries([["",empty],...values.map(v=>[v,labels[v] ?? v])]);
}


export function capitalLabel(method:string, params:Record<string,unknown>, catalog?:Catalog) {
  const match=catalog?.capital_configurations.find(c=>c.method===method &&
    Object.keys(c.params).length===Object.keys(params).length &&
    Object.entries(c.params).every(([key,value])=>params[key]===value));
  return match ? CONFIG_LABELS[match.name] ?? match.name : METHOD_LABELS[method] ?? method;
}
