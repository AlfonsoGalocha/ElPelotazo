"use client";

import {SettlementOptions} from "@/components/LabSettlement";

import MobileFilters from "@/components/MobileFilters";

import {useState, useTransition} from "react";
import {useRouter} from "next/navigation";
import Link from "next/link";
import {
  Filter, RotateCcw, SlidersHorizontal,
} from "lucide-react";
import {inCompetitionScope, type CompetitionScope} from "@/components/CompetitionScope";
import {MARKET_DISPLAY_NAMES, type Competition} from "@/types";
import {bandLabel, CAPITAL_BANDS, METHOD_FAMILY, METHOD_LABELS, route, input} from "./dashboard";

export type CapitalFilters = {
  strategy?: string; method?: string; band?: string; market_scope?: string; settlement_mode?: string; bankroll_mode?: string; mode?: string;
  initial_capital_eur?: string; scope?: string; competition?: string; period?: string; round_number?: string;
  cohort?: string; date_from?: string; date_to?: string;
};

const periodOptions = {
  season: "Toda la temporada", all: "Todo el histórico", date: "Fecha concreta", latest_round: "Última jornada", round: "Jornada por número", weekend: "Último fin de semana",
  last_7_days: "Últimos 7 días", last_30_days: "Últimos 30 días", custom: "Fechas personalizadas",
};
const scopes = {primary: "Principales", experimental: "Experimentales", all: "Todas las ligas"};
const markets = Object.entries(MARKET_DISPLAY_NAMES).filter(([key]) => !key.startsWith("cards_"));
const methodsByFamily: Record<string, string[]> = {};
for (const [name, family] of Object.entries(METHOD_FAMILY)) (methodsByFamily[family] ??= []).push(name);
const familyLabel: Record<string, string> = {
  fixed: "A · Importe fijo", percent: "B · Porcentaje del capital disponible", reinvestment: "C · Reinversión de beneficios",
  reserve: "D · Capital protegido", kelly: "E · Kelly fraccionado",
  optimal_fraction: "F · Capitalización Matemática Optimizada",
  cai: "G · Capitalización Adaptativa Inteligente",
};

export default function Filters({filters, competitions, tab, customMethods}: {filters: CapitalFilters; competitions: Competition[]; tab: string; customMethods: string[]}) {
  const router = useRouter();
  const [updating, startTransition] = useTransition();
  const [scope, setScope] = useState<CompetitionScope>(
    filters.scope === "experimental" || filters.scope === "all" ? filters.scope : "primary",
  );
  const [method, setMethod] = useState(filters.method ?? "fijo_10");
  const adaptive = METHOD_FAMILY[method] === "cai";
  const [period, setPeriod] = useState(filters.period ?? "season");
  const [competition, setCompetition] = useState(filters.competition ?? "");
  const [marketMode, setMarketMode] = useState(
    filters.market_scope === "no_corners" || filters.market_scope === "corners_only" ? filters.market_scope :
      filters.market_scope && filters.market_scope !== "all" ? "specific" : "all",
  );
  const experimental = scope === "experimental" || competitions.some(c => c.code === competition && c.competition_scope === "experimental");
  const available = competitions.filter(c => inCompetitionScope(c, scope));
  const options = (values: Record<string, string>) =>
    Object.entries(values).map(([key, name]) => <option key={key} value={key}>{name}</option>);
  return <MobileFilters><form action={route} className="flex flex-col gap-3 rounded-xl border border-surface-border bg-card p-4"
    aria-label="Filtros del Laboratorio de Capital" onSubmit={event => {
      event.preventDefault();
      const query = new URLSearchParams();
      new FormData(event.currentTarget).forEach((value, key) => {
        if (typeof value === "string" && value) query.set(key, value);
      });
      startTransition(() => router.push(`${route}?${query}`, {scroll:false}));
    }}>
    {tab && <input type="hidden" name="tab" value={tab}/>}
    <input type="hidden" name="strategy" value={filters.strategy ?? "original"}/>
    <div className="capital-primary-filters">
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Método de gestión</span>
        <select name="method" value={method} onChange={event => setMethod(event.target.value)} className="w-full bg-transparent">
          {Object.entries(methodsByFamily).map(([family, names]) => <optgroup key={family} label={familyLabel[family]}>
            {names.map(name => <option key={name} value={name}>{METHOD_LABELS[name]}</option>)}
          </optgroup>)}
          {!!customMethods.length && <optgroup label="Configuraciones personalizadas">{customMethods.map(name=><option key={name}>{name}</option>)}</optgroup>}
        </select>
      </label>
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Capital inicial (€)</span>
        <input type="number" name="initial_capital_eur" min={1} step={1} defaultValue={filters.initial_capital_eur ?? "300"}
          className="w-full bg-transparent" title="Capital inicial virtual, en euros"/>
      </label>
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Periodo</span>
        <select name="period" value={period} className="w-full bg-transparent" onChange={event => setPeriod(event.target.value)}>
          {options(periodOptions)}
        </select>
      </label>
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Rango de cuota</span>
        <select name="band" defaultValue={filters.band ?? "principal"} className="w-full bg-transparent">
          {CAPITAL_BANDS.map(value => <option key={value} value={value}>
            {bandLabel(value)}
          </option>)}
        </select>
      </label>
    </div>
    <details className="capital-filter-disclosure">
      <summary><SlidersHorizontal size={16} aria-hidden/> Filtros avanzados
        <span>{scopes[filters.scope as keyof typeof scopes] ?? scopes.primary} · {competitions.find(item => item.code === filters.competition)?.name ?? (filters.competition === "continental_champions" ? "Champions UEFA y AFC Elite" : "Todas las competiciones")} · {new Map(markets).get(filters.market_scope ?? "") ?? (filters.market_scope === "no_corners" ? "Sin córners" : filters.market_scope === "corners_only" ? "Solo córners" : "Todos los mercados")} · {filters.mode === "prospective" ? "Prospectivo" : "Histórico"} · {filters.bankroll_mode === "per_round" ? "Por jornada" : "Acumulado"}</span>
      </summary>
      <div className="capital-extra-filters">
      <label>Escenario<select name="mode" defaultValue={filters.mode ?? "historical"}>
        <option value="historical">Simulación histórica</option><option value="prospective">Seguimiento prospectivo</option>
      </select></label>
      {adaptive ? <><input type="hidden" name="bankroll_mode" value="cumulative"/>
        <div>Modo de banca · Acumulado</div></> : <label>Modo de banca<select name="bankroll_mode" defaultValue={filters.bankroll_mode ?? "cumulative"}>
        <option value="cumulative">Acumulado</option><option value="per_round">Por jornada</option>
      </select></label>}

      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Ámbito</span>
        <select name="scope" value={scope} className="w-full bg-transparent" onChange={event => {
          const value = event.target.value as CompetitionScope;
          setScope(value);
          const selected = competitions.find(c => c.code === competition);
          if ((selected && !inCompetitionScope(selected, value)) || (competition === "continental_champions" && value === "experimental")) setCompetition("");
        }}>{options(scopes)}</select>
      </label>
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Competición</span>
        <select name="competition" value={competition} className="w-full bg-transparent"
          onChange={event => setCompetition(event.target.value)}>
          <option value="">Todas las competiciones</option>
          {scope !== "experimental" && <option value="continental_champions">Champions UEFA y AFC Elite</option>}
          {available.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </label>
      {experimental && tab !== "live" && <label>Liquidación experimental
        <select name="settlement_mode" defaultValue={filters.settlement_mode ?? "auto"}><SettlementOptions/></select>
      </label>}
      <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Mercado</span>
        <select value={marketMode} className="w-full bg-transparent" onChange={event => setMarketMode(event.target.value)}>
          <option value="all">Todos los mercados</option>
          <option value="no_corners">Sin córners</option>
          <option value="corners_only">Solo córners</option>
          <option value="specific">Mercado específico…</option>
        </select>
      </label>
      {marketMode === "specific" ? <label className="flex min-h-9 items-center gap-1.5 rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm">
        <span>Línea de mercado</span><select name="market_scope" defaultValue={
          filters.market_scope && filters.market_scope !== "all" && filters.market_scope !== "no_corners"
            && filters.market_scope !== "corners_only" ? filters.market_scope : ""
        } className="w-full bg-transparent">
          {markets.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </label> : <input type="hidden" name="market_scope" value={marketMode}/>}
      </div>
    </details>
    <div className="capital-filter-actions">
      <button type="submit" className="flex min-h-9 items-center justify-center gap-1.5 rounded-md border border-accent/70 bg-accent/20 px-3 text-sm font-medium text-white hover:bg-accent/30">
        <Filter className="h-4 w-4" aria-hidden/>{updating ? "Actualizando…" : "Aplicar filtros"}
      </button>
      <Link href={route} className="flex min-h-9 items-center justify-center gap-1.5 rounded-md border border-surface-border px-3 text-sm text-slate-300 hover:bg-surface-raised"
        title="Restablecer filtros"><RotateCcw className="h-4 w-4" aria-hidden/>Restablecer</Link>
    </div>
    {period === "round" && <label className="text-sm text-slate-300">Número de jornada
      <input type="number" name="round_number" min={1} max={150} step={1} required defaultValue={filters.round_number}
        className="ml-2 min-h-8 rounded-md border border-surface-border bg-surface-raised px-2"/>
    </label>}
    {period === "date" && <label className="text-sm">Fecha <input type="date" name="date_from"
      required defaultValue={filters.date_from} className={input}/></label>}
    {period === "custom" && <div className="flex flex-wrap gap-3 text-sm text-slate-300">
      <label>Desde <input type="date" name="date_from" defaultValue={filters.date_from}
        className="ml-1 min-h-8 rounded-md border border-surface-border bg-surface-raised px-2"/></label>
      <label>Hasta <input type="date" name="date_to" defaultValue={filters.date_to}
        className="ml-1 min-h-8 rounded-md border border-surface-border bg-surface-raised px-2"/></label>
    </div>}
  </form></MobileFilters>;
}
