export const route = "/bot-center";
export const tabs = {
  summary: "Resumen", bots: "Bots activos", builder: "Constructor", arena: "Arena",
  supervisor: "Supervisor", evolution: "Evolución", history: "Histórico",
} as const;
export type View = keyof typeof tabs;
// Fases 3-5 todavia no estan implementadas -- nunca se inventan datos para
// rellenarlas, se muestra un estado vacio honesto (ver page.tsx).
export const PENDING_VIEWS: View[] = ["arena", "supervisor", "evolution"];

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
