"use client";

import {SettlementOptions} from "@/components/LabSettlement";

import MobileFilters from "@/components/MobileFilters";

import {useState} from "react";
import Link from "next/link";
import {CalendarRange, ChartNoAxesColumn, Filter, Globe2, Layers, RotateCcw, Target, Trophy} from "lucide-react";
import {inCompetitionScope, type CompetitionScope} from "@/components/CompetitionScope";
import {MARKET_DISPLAY_NAMES, type Competition} from "@/types";
import {METHOD_FAMILY, METHOD_LABELS} from "@/app/capital-lab/dashboard";
import {Coins} from "lucide-react";

export type StrategyFilters = {
  band?: string; competition?: string; cohort?: string; period?: string; round_number?: string;
  scope?: string; settlement_mode?: string; market?: string; strategy?: string; date_from?: string; date_to?: string;
  tab?: string; focus?: string; capital_method?: string;
};
const route = "/opportunity-performance/strategies";
const periodOptions = {season: "Toda la temporada", round: "Jornada por número", weekend: "Último fin de semana", custom: "Fechas personalizadas"};
const scopes = {primary: "Principales", experimental: "Experimentales", all: "Todas las ligas"};
const markets = Object.entries(MARKET_DISPLAY_NAMES).filter(([key]) => !key.startsWith("cards_"));
const capitalMethodsByFamily: Record<string, string[]> = {};
for (const [name, family] of Object.entries(METHOD_FAMILY)) (capitalMethodsByFamily[family] ??= []).push(name);
const capitalFamilyLabel: Record<string, string> = {
  fixed: "Importe fijo", percent: "Porcentaje del capital disponible", reinvestment: "Reinversión de beneficios",
  reserve: "Capital protegido", kelly: "Kelly fraccionado", optimal_fraction: "Capitalización Matemática Optimizada",
  cai: "Capitalización Adaptativa Inteligente",
};

export default function Filters({filters, competitions, strategies, band, bands, capitalMethods}: {
  filters: StrategyFilters; competitions: Competition[]; strategies: Record<string, string>; band: string;
  bands: string[]; capitalMethods: string[];
}) {
  const [scope, setScope] = useState<CompetitionScope>(filters.scope === "experimental" || filters.scope === "all" ? filters.scope : "primary");
  const [period, setPeriod] = useState(filters.period ?? "season");
  const [competition, setCompetition] = useState(filters.competition ?? "");
  const experimental = scope === "experimental" || competitions.some(c => c.code === competition && c.competition_scope === "experimental");
  const available = competitions.filter(c => inCompetitionScope(c, scope));
  const options = (values: Record<string, string>) => Object.entries(values).map(([key, name]) => <option key={key} value={key}>{name}</option>);
  return <MobileFilters><form action={route} className={filters.tab === "ranking" ? "lab-filters lab-ranking-filters" : "lab-filters"} aria-label="Filtros del Laboratorio">
    {filters.tab && <input type="hidden" name="tab" value={filters.tab}/>}
    {filters.focus && <input type="hidden" name="focus" value={filters.focus}/>}
    {filters.cohort && <input type="hidden" name="cohort" value={filters.cohort}/>}
    <div className="lab-filter-grid">
      <label className="lab-field"><span className="sr-only">Ámbito</span><Globe2 aria-hidden/><select name="scope" value={scope} onChange={event => {
        const value = event.target.value as CompetitionScope;
        setScope(value);
        const selected = competitions.find(c => c.code === competition);
        if ((selected && !inCompetitionScope(selected, value)) || (competition === "continental_champions" && value === "experimental")) setCompetition("");
      }}>{options(scopes)}</select></label>
      <label className="lab-field"><span className="sr-only">Periodo</span><CalendarRange aria-hidden/><select name="period" value={period} onChange={event => setPeriod(event.target.value)}>{options(periodOptions)}</select></label>
      <label className="lab-field"><span className="sr-only">Competición</span><Trophy aria-hidden/><select name="competition" value={competition} onChange={event => setCompetition(event.target.value)}>
        <option value="">Todas las competiciones</option>
        {scope !== "experimental" && <option value="continental_champions">Champions UEFA y AFC Elite</option>}
        {available.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}
      </select></label>
      {experimental && <label className="lab-field"><span className="sr-only">Liquidación experimental</span>
        <select name="settlement_mode" defaultValue={filters.settlement_mode ?? "auto"}><SettlementOptions/></select>
      </label>}
      <label className="lab-field"><span className="sr-only">Mercado</span><ChartNoAxesColumn aria-hidden/><select name="market" defaultValue={filters.market ?? ""}>
        <option value="">Todos los mercados</option><option value="no_corners">Sin córners</option><option value="only_corners">Solo córners</option>
        <optgroup label="Córners por línea">{markets.filter(([key]) => key.startsWith("corners_")).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</optgroup>
        {markets.filter(([key]) => !key.startsWith("corners_")).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
      <label className="lab-field"><span className="sr-only">Rango de cuota</span><Target aria-hidden/><select name="band" defaultValue={band}>
        {bands.map(value => <option key={value} value={value}>{value === "principal" ? "Principal · 1,35–1,90" : value.replaceAll(".", ",").replace("-", "–")}</option>)}
      </select></label>
      <label className="lab-field" title="Estrategias incluidas al comparar"><span className="sr-only">Estrategia</span><Layers aria-hidden/><select name="strategy" defaultValue={filters.strategy ?? ""}>
        <option value="">Todas las estrategias</option>{options(strategies)}
      </select></label>
      <label className="lab-field" title="Método de capital usado para estimar importes y beneficio virtual">
        <span className="sr-only">Método de capital</span><Coins aria-hidden/>
        <select name="capital_method" defaultValue={filters.capital_method ?? "fijo_10"}>
          {Object.entries(capitalMethodsByFamily).map(([family, names]) => <optgroup key={family} label={capitalFamilyLabel[family]}>
            {names.map(name => <option key={name} value={name}>{METHOD_LABELS[name]}</option>)}
          </optgroup>)}
          {!!capitalMethods.length && <optgroup label="Configuraciones personalizadas">
            {capitalMethods.map(name => <option key={name}>{name}</option>)}
          </optgroup>}
        </select>
      </label>
      <button className="lab-apply" type="submit"><Filter aria-hidden/>Aplicar filtros</button>
      <Link href={route} className="lab-reset" title="Restablecer filtros" aria-label="Restablecer filtros"><RotateCcw className="h-4 w-4" aria-hidden/></Link>
    </div>
    {period === "round" && <label className="lab-extra">Número de jornada<input type="number" name="round_number" min={1} max={150} step={1} required defaultValue={filters.round_number}/></label>}
    {period === "custom" && <div className="flex flex-wrap gap-3">
      <label className="lab-extra">Desde<input type="date" name="date_from" defaultValue={filters.date_from}/></label>
      <label className="lab-extra">Hasta<input type="date" name="date_to" defaultValue={filters.date_to}/></label>
    </div>}
  </form></MobileFilters>;
}
