import type {SettlementDetails} from "@/components/LabSettlement";
import type { ShadowEconomics, ShadowReport } from "@/lib/api";
import type { StrategyFilters } from "./Filters";

export const route = "/opportunity-performance/strategies";
export const labels: Record<string, string> = {
  original: "Modelo original", corregida: "Calibración corregida", mixta_80_20: "Mezcla 80/20",
  mixta_65_35: "Mezcla 65/35", mixta_50_50: "Mezcla 50/50", mixta_35_65: "Mezcla 35/65",
  mixta_20_80: "Mezcla 20/80", mercado: "Mercado independiente",
};
export const short = ["Original", "Corregida", "80/20", "65/35", "50/50", "35/65", "20/80", "Mercado"];
export const tabs = {upcoming: "Próximos partidos", results: "Resultados", history: "Historial", comparison: "Comparativa", evolution: "Evolución",
  markets: "Análisis por mercado", calibration: "Calibración", consensus: "Investigación de consenso", ranking: "Mejores estrategias"};
export type View = keyof typeof tabs;
export type Search = StrategyFilters & {
  tab?: View; focus?: string; upcoming_page?: string; history_search?: string; history_market?: string; history_outcome?: string;
  history_sort?: string; history_direction?: string; history_page?: string; history_size?: string;
  leader_detail?: string; leader_period?: string;
  compare_sort?: string; compare_direction?: string; strategy_only?: string;
};
export type Ticket = SettlementDetails & {
  match_id: number; match: string; league: string; competition: string; kickoff: string; capture: string;
  market: string; probability: number; price: number; bookmaker: string; ev: number | null;
  outcome: string; observed_corners?: number | null; profit_cents: number | null; stake_cents?: number | null;
  teams: {name: string; logo_url: string | null}[];
};
export type HistoryPage = {rows: Ticket[]; total: number; page: number; page_size: number; win_streak?: number};
export type Bucket = {low: number; high: number; n: number; wins: number; mean: number | null; frequency: number | null};
export type Calibration = {n: number; date_blocks: number; brier: number | null; log_loss: number | null;
  ece: number | null; bins: Bucket[]};
export type Round = Pick<ShadowEconomics, "selections" | "settled" | "accuracy" | "roi" | "profit_cents" | "drawdown_cents"> & {
  competition: string; season: string | null; round: string | number; first_kickoff: string;
};
export type Dashboard = ShadowReport & {
  selection_history?: HistoryPage; selection_calibration?: Calibration; rounds?: Record<string, Round[]>;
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
export const number = (n: number | null | undefined, digits = 3) => n == null ? "—" : n.toFixed(digits);
export const tone = (n: number | null | undefined) => n == null || n === 0 ? "text-slate-400" : n > 0 ? "text-emerald-400" : "text-red-400";
export const outcomes: Record<string, [string, string]> = {
  won: ["Acierto", "text-emerald-400"], lost: ["Fallo", "text-red-400"], pending: ["Pendiente", "text-amber-300"],
  unverified: ["Sin verificar", "text-amber-300"], void: ["Anulada", "text-slate-400"],
};
export function params(values: Search) {
  return new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] => typeof entry[1] === "string" && entry[1] !== ""));
}
export const url = (values: Search) => `${route}?${params(values)}`;
export function reportQuery(search: Search, view: View | "export", focus: string) {
  const period = search.period === "latest_round" || search.period === "weekend" ? "weekend" :
    search.period === "round" || search.period === "last_7_days" || search.period === "last_30_days" || search.period === "all" ? search.period :
    search.period === "custom" || (!search.period && (search.date_from || search.date_to || search.cohort)) ? "custom" : "season";
  const values = {band: search.band, competition: search.competition, scope: search.scope, strategy: view === "upcoming" ? undefined : search.strategy,
    cohort: search.cohort, market: search.market, period: period === "custom" ? undefined : period,
    capital_method: search.capital_method,
    round_number: period === "round" ? search.round_number : undefined,
    date_from: period === "custom" ? search.date_from : undefined, date_to: period === "custom" ? search.date_to : undefined,
    history_search: search.history_search, history_market: search.history_market, history_outcome: search.history_outcome,
    history_sort: search.history_sort, history_direction: search.history_direction,
    history_page: search.history_page, history_size: search.history_size, history_preview: view === "results" ? "true" : undefined,
    focus, view: view === "consensus" ? "comparison" : view === "history" ? "results" : view};
  return {query: new URLSearchParams(Object.entries(values).filter((entry): entry is [string, string] =>
    typeof entry[1] === "string" && entry[1] !== "")), period};
}
