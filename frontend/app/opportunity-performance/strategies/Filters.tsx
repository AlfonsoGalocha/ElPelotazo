"use client";

import {useState} from "react";
import Link from "next/link";
import {CalendarRange, SlidersHorizontal} from "lucide-react";
import {inCompetitionScope, type CompetitionScope} from "@/components/CompetitionScope";
import {MARKET_DISPLAY_NAMES, type Competition} from "@/types";

export type StrategyFilters = {
  band?: string; competition?: string; cohort?: string; period?: string; round_number?: string;
  scope?: string; market?: string; strategy?: string; date_from?: string; date_to?: string;
  tab?: string; focus?: string;
};

const field = "mt-1.5 min-h-11 w-full rounded-lg border border-surface-border bg-surface-raised px-3 text-sm text-slate-100 outline-none focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/40";
const heading = "block text-xs font-medium text-slate-300";
const scopes = [["primary", "Principales"], ["experimental", "Experimentales"], ["all", "Todas"]] as const;
const route = "/opportunity-performance/strategies";

export default function Filters({filters, competitions, strategies, band}: {
  filters: StrategyFilters; competitions: Competition[]; strategies: Record<string, string>; band: string;
}) {
  const [scope, setScope] = useState<CompetitionScope>(filters.scope === "experimental" || filters.scope === "all" ? filters.scope : "primary");
  const [period, setPeriod] = useState(filters.period ?? "season");
  const [competition, setCompetition] = useState(filters.competition ?? "");
  const available = competitions.filter(c => inCompetitionScope(c, scope));
  return (
    <form action={route} className="space-y-4 rounded-xl border border-surface-border bg-card p-4 sm:p-5">
      <input type="hidden" name="band" value={band}/>
      {filters.tab && <input type="hidden" name="tab" value={filters.tab}/>}
      {filters.focus && <input type="hidden" name="focus" value={filters.focus}/>}
      {filters.cohort && <input type="hidden" name="cohort" value={filters.cohort}/>}
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 font-semibold"><SlidersHorizontal className="h-4 w-4 text-accent"/>Filtros</h2>
        <Link href={route} className="text-sm text-slate-400 hover:text-slate-100">Restablecer</Link>
      </div>
      <fieldset>
        <legend className={heading}>Ámbito</legend>
        <div className="mt-1.5 inline-flex max-w-full flex-wrap gap-1 rounded-lg border border-surface-border bg-surface-raised p-1">
          {scopes.map(([value, name]) => <label key={value} className="cursor-pointer">
            <input type="radio" name="scope" value={value} checked={scope === value} onChange={() => {
              setScope(value);
              const selected = competitions.find(c => c.code === competition);
              if ((selected && !inCompetitionScope(selected, value)) || (competition === "continental_champions" && value === "experimental")) setCompetition("");
            }} className="peer sr-only"/>
            <span className="block rounded-md px-3 py-2 text-sm text-slate-400 peer-checked:bg-accent/15 peer-checked:font-medium peer-checked:text-slate-100 peer-focus-visible:ring-2 peer-focus-visible:ring-accent">{name}</span>
          </label>)}
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <label className={heading}><span className="flex items-center gap-1.5"><CalendarRange className="h-3.5 w-3.5"/>Periodo</span>
          <select name="period" value={period} onChange={event => setPeriod(event.target.value)} className={field}>
            <option value="season">Toda la temporada</option>
            <option value="round">Jornada por número</option>
            <option value="weekend">Último fin de semana</option>
            <option value="custom">Fechas personalizadas</option>
          </select>
        </label>
        <label className={heading}>Competición
          <select name="competition" value={competition} onChange={event => setCompetition(event.target.value)} className={field}>
            <option value="">Todas las competiciones</option>
            {scope !== "experimental" && <option value="continental_champions">Champions UEFA y AFC Elite</option>}
            {available.map(c => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
        </label>
        <label className={heading}>Mercado
          <select name="market" defaultValue={filters.market ?? ""} className={field}>
            <option value="">Todos los mercados</option>
            <option value="no_corners">Todos sin córners</option>
            {Object.entries(MARKET_DISPLAY_NAMES).filter(([key]) => !key.startsWith("cards_")).map(([key, name]) =>
              <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
        <label className={heading}>Estrategia
          <select name="strategy" defaultValue={filters.strategy ?? ""} className={field}>
            <option value="">Todas las estrategias</option>
            {Object.entries(strategies).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
      </div>
      {filters.market === "no_corners" && <p className="text-sm text-slate-400">
        Las métricas se calculan con las selecciones registradas de los demás mercados. Cada selección de córners se excluye sin sustituirla por otra.
      </p>}
      {period === "round" && <label className={`${heading} max-w-48`}>Número de jornada
        <input type="number" name="round_number" min={1} max={150} step={1} required
          defaultValue={filters.round_number} placeholder="Ej. 12" className={field}/>
      </label>}
      {period === "custom" && <div className="grid max-w-md grid-cols-2 gap-3">
        <label className={heading}>Desde<input type="date" name="date_from" defaultValue={filters.date_from} className={field}/></label>
        <label className={heading}>Hasta<input type="date" name="date_to" defaultValue={filters.date_to} className={field}/></label>
      </div>}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-surface-border pt-3">
        <p className="text-xs text-slate-400">{period === "round" ? "Usa el mismo número de jornada en cada competición seleccionada." : period === "weekend" ? "Incluye los partidos del viernes al lunes, en hora de Madrid." : period === "season" ? "Temporada en curso de cada competición seleccionada." : "Consulta los cortes registrados entre las fechas elegidas."}</p>
        <button type="submit" className="min-h-10 rounded-lg border border-accent/60 bg-accent/20 px-4 text-sm font-semibold text-slate-100 hover:bg-accent/30 focus-visible:outline focus-visible:outline-accent">Aplicar filtros</button>
      </div>
    </form>
  );
}
