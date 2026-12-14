"use client";

import Link from "next/link";
import {useRouter} from "next/navigation";
import {useCallback, useEffect, useMemo, useState} from "react";
import {BarChart3, CalendarDays, Filter, FlaskConical, RefreshCw, Trophy} from "lucide-react";
import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {
  CAPITAL_BANDS, METHOD_LABELS, STRATEGY_LABELS, bandLabel, money, rate, panel, input, chip, active, idle,
  type CapitalTicket,
} from "@/app/capital-lab/dashboard";
import Sparkline from "./Sparkline";
import {url, type Search} from "./dashboard";

const MARKET_SCOPE_LABELS: Record<string, string> = {
  all: "Todos los mercados", no_corners: "Sin córners", corners_only: "Solo córners",
};
const SORT_OPTIONS: Record<string, string> = {
  profit: "Mayor beneficio", roi: "Mayor ROI",
  accuracy: "Mayor acierto predictivo", streak: "Mejor racha", drawdown: "Menor drawdown",
};
const SETTLED_OPTIONS = [10, 20, 30, 50, 100];
const PAGE_SIZES = [10, 25, 50];
const SUBVIEWS = {
  ranking: "Mejores estrategias", evolution: "Evolución temporal", markets: "Análisis por mercado",
  weekend: "Top fin de semana", monthly: "Top mensual", historical: "Top histórico",
} as const;
type Subview = keyof typeof SUBVIEWS;

type Predictive = {
  strategy: string; band: string; variant: string; wins: number; losses: number; profit_cents: number;
  current_win_streak: number; settled: number; accuracy: number; roi: number;
};
type Row = {
  id: string; strategy: string; band: string; method: string; family: string; market_scope: string;
  scope: string; sparkline?: number[]; eligible: boolean; grade: {lower: number; upper: number; coverage: number};
  scores: Record<string, number | null>; predictive: Predictive | null;
  metrics: {
    initial_capital_cents: number; final_capital_cents: number; net_profit_cents: number; roi: number | null;
    volume_cents: number; max_drawdown_pct: number; max_drawdown_cents: number; peak_exposure_cents: number;
    wins: number; losses: number; pending: number; abstained: number; opportunities: number;
    current_win_streak: number; opening_committed_cents: number; inherited_settled: number; inherited_pending: number;
  };
  confidence: {sample: number; days: number; hit_interval: [number, number] | null};
  evidence?: {status: string; ledger_settled: number; supervisor?: {n: number; bot_id: number; state: string} | null};
};
type Detail = {curve: {at: string; equity_cents: number; kind: string}[]; tickets: (CapitalTicket & {inherited?: boolean})[]};
type PendingSettlement = {match_id: number; match: string; kickoff: string; league: string};
type Result = {
  top: Row[]; rows: Row[]; detail: Detail | null; start: string; end: string; mode: string;
  evaluated: number; eligible: number; pareto_count: number; page: number; pages: number; total: number;
  min_settled: number; below_min_settled: number; max_profit: Row | null;
  pending_settlements: PendingSettlement[]; first_capture_at: string | null; refreshing?: boolean;
};

const name = (row: Row) => METHOD_LABELS[row.method] ?? row.method;
const strategyName = (row: Row) => STRATEGY_LABELS[row.strategy] ?? row.strategy;
const leagueLabels: Record<string, string> = {all: "Todas las ligas", primary: "Principales", experimental: "Experimentales"};

function useRanking(query: string | null, retain = true) {
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!retain) setResult(null);
    if (query == null) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    let poll: ReturnType<typeof setTimeout> | undefined;
    const load = () => fetch("/capital-lab/ranking?" + query, {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(60000)]),
    })
      .then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "No se pudo consultar la clasificación.");
        if (!controller.signal.aborted) {
          setResult(body);
          setError("");
          if (body.refreshing) poll = setTimeout(load, 5000);
        }
      })
      .catch(e => { if (!controller.signal.aborted) setError(e.name === "TimeoutError" ? "La consulta ha tardado demasiado. Pulsa Actualizar para reintentar." : e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    void load();
    return () => { controller.abort(); clearTimeout(poll); };
  }, [query, retain]);
  return {result, loading, error};
}

// Construye la query base compartida (filtros del formulario de Laboratorio
// de estrategias: competicion/banda/ambito) sobre la que cada vista pide su
// propio periodo/orden/minimo -- nunca se recalculan aqui, solo se combinan.
function baseParams(search: Search, overrides: Record<string, string | undefined>) {
  const params = new URLSearchParams({
    scope: search.scope === "experimental" || search.scope === "all" ? search.scope : "primary",
    market_scope: "combined", mode: "independent",
  });
  params.set("compact", "true");
  if (search.competition) params.set("competition", search.competition);
  if (overrides.period === "custom") {
    if (search.date_from) params.set("date_from", search.date_from);
    if (search.date_to) params.set("date_to", search.date_to);
  }
  if (overrides.period === "round" && search.round_number) params.set("round_number", search.round_number);
  for (const [key, value] of Object.entries(overrides)) if (value != null) params.set(key, value);
  return params;
}

function MiniCurve({row}: {row: Row}) {
  return <Sparkline points={(row.sparkline ?? []).map(equity_cents => ({equity_cents}))}/>;
}

function strategyResultsUrl(row: Row, params: URLSearchParams) {
  return url({
    tab: "results", focus: row.strategy, strategy: row.strategy, scope: row.scope,
    competition: params.get("competition") ?? undefined, band: row.band, capital_method: row.method,
    market: row.market_scope === "corners_only" ? "only_corners" : row.market_scope === "no_corners" ? "no_corners" : undefined,
    period: params.get("period") ?? "all", round_number: params.get("round_number") ?? undefined,
    date_from: params.get("date_from") ?? undefined, date_to: params.get("date_to") ?? undefined,
  });
}

function LeaderCard({title, rank, params}: {
  title: string; rank: number; params: URLSearchParams;
}) {
  const {result, error} = useRanking(params.toString() + "&leaders=1");
  const row = result?.top[0];
  return <article className={`best-leader best-leader-${rank}`}>
    <header><Trophy size={19} aria-hidden/><h3>{title}</h3><span aria-hidden>{rank}</span></header>
    {!result && !error && <p className="capital-note">Cargando clasificación…</p>}
    {error && <p role="alert" className="capital-note">{error}</p>}
    {result?.refreshing && <p className="capital-note" role="status">Datos hasta {formatMatchDateTime(result.end)} · Actualizando…</p>}
    {result && !row && <p className="capital-note">Sin combinaciones con muestra suficiente.</p>}
    {row && <>
      <Link className="best-leader-link" prefetch={false}
        href={strategyResultsUrl(row, params)}>
        Ver resultados de {strategyName(row)}
      </Link>
      <div className="best-leader-body">
        <dl>
          <div><dt>Estrategia</dt><dd>{strategyName(row)}</dd></div>
          <div><dt>Método de capital</dt><dd>{name(row)}</dd></div>
          <div><dt>Competiciones</dt><dd>{leagueLabels[row.scope]}</dd></div>
          <div><dt>Mercados</dt><dd>{MARKET_SCOPE_LABELS[row.market_scope]}</dd></div>
          <div><dt>Rango de cuotas</dt><dd>{bandLabel(row.band)}</dd></div>
        </dl>
        <MiniCurve row={row}/>
      </div>
      <dl className="best-leader-metrics">
        <div><dt>Beneficio</dt><dd className={row.metrics.net_profit_cents >= 0 ? "text-emerald-300" : "text-red-300"}>{money(row.metrics.net_profit_cents)}</dd></div>
        <div><dt>ROI</dt><dd>{rate(row.metrics.roi)}</dd></div>
        <div><dt>Caída máx.</dt><dd>{rate(row.metrics.max_drawdown_pct)}</dd></div>
        <div><dt>Financiadas</dt><dd>{row.confidence.sample}</dd></div>
      </dl>
    </>}
  </article>;
}

const selectionStatus: Record<string, {label: string; tone: string}> = {
  won: {label: "Acierto", tone: "text-emerald-300"},
  lost: {label: "Fallo", tone: "text-red-300"},
  pending: {label: "Pendiente", tone: "text-amber-300"},
  abstained: {label: "Sin apuesta", tone: "text-slate-400"},
  void: {label: "Anulada", tone: "text-slate-400"},
};
const selectionDate = {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"} as const;
const selectionOdds = new Intl.NumberFormat("es-ES", {minimumFractionDigits: 2, maximumFractionDigits: 2});

function Detail({row, data, onClose}: {row: Row; data: Detail; onClose?: () => void}) {
  const [offset, setOffset] = useState(0);
  const end = Math.min(offset + 20, data.tickets.length);
  return <section className={`${panel} best-selection-history`} aria-label="Detalle de la combinación">
    <div className="flex items-start justify-between gap-3">
      <div>
        <h3 className="text-lg font-semibold text-white">{strategyName(row)}</h3>
        <p className="capital-note">{bandLabel(row.band)} · {name(row)} · {MARKET_SCOPE_LABELS[row.market_scope]}</p>
      </div>
      {onClose && <button className={input} onClick={onClose}>Cerrar</button>}
    </div>
    <div className="best-selection-summary">
      <span className="text-emerald-300">{row.metrics.wins} aciertos</span>
      <span className="text-red-300">{row.metrics.losses} fallos</span>
      <span>Balance <strong className={row.metrics.net_profit_cents >= 0 ? "text-emerald-300" : "text-red-300"}>{money(row.metrics.net_profit_cents)}</strong></span>
    </div>
    <div className="capital-table-scroll">
      <ResponsiveTable mode="cards" primary="0,1,3" className="capital-data-table">
        <thead><tr>{["Partido", "Selección", "Importe", "Resultado"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{data.tickets.slice(offset, end).map(ticket => {
          const status = selectionStatus[ticket.status] ?? {label: "Sin resolver", tone: "text-slate-400"};
          const settled = ticket.status === "won" || ticket.status === "lost";
          return <ResponsiveRow key={ticket.match_id}>
            <td><strong className={settled ? status.tone : "text-white"}>{ticket.match}</strong>
              <small>{formatMatchDateTime(ticket.kickoff, selectionDate)}{ticket.inherited && " · Heredada"}</small></td>
            <td><strong>{ticket.market ? MARKET_DISPLAY_NAMES[ticket.market] ?? ticket.market : "—"}</strong>
              {ticket.price != null && <small>Cuota {selectionOdds.format(ticket.price)}</small>}</td>
            <td>{ticket.status === "abstained" ? "—" : money(ticket.stake_cents)}</td>
            <td><strong className={status.tone}>{status.label}</strong>
              {settled && <small className={status.tone}>{money(ticket.profit_cents)}</small>}</td>
          </ResponsiveRow>;
        })}</tbody>
      </ResponsiveTable>
      {data.tickets.length === 0 && <p className="capital-note">Sin selecciones en este periodo.</p>}
    </div>
    {data.tickets.length > 20 && <nav className="best-pages" aria-label="Paginación de selecciones">
      <button className={input} disabled={!offset} onClick={() => setOffset(offset - 20)}>Anterior</button>
      <span>{offset + 1}–{end} de {data.tickets.length}</span>
      <button className={input} disabled={end >= data.tickets.length} onClick={() => setOffset(offset + 20)}>Siguiente</button>
    </nav>}
  </section>;
}

const periods = {season: "Toda la temporada", weekend: "Último fin de semana", last_7_days: "Últimos 7 días",
  last_30_days: "Último mes", all: "Histórico", round: "Jornada por número", custom: "Fechas personalizadas"};
const tableColumns = [
  ["#", ""], ["Estrategia", "strategy"], ["Ligas", "scope"], ["Cuota", "band"], ["Mercados", "market"],
  ["Método de capital", "method"], ["Acierto", "accuracy"], ["Aciertos", "wins"], ["Fallos", "losses"],
  ["Beneficio", "profit"], ["ROI", "roi"], ["Caída máx.", "drawdown"], ["Ops. fin.", "funded"],
  ["Curva de capital", ""], ["Riesgo", "risk"], ["Acciones", ""],
];
type HeaderFilter = "strategy" | "scope" | "band" | "market" | "method";

function RankingTable({search, period, methods, refresh, onLoaded}: {
  search: Search; period: string; methods: string[]; refresh: number; onLoaded: (stamp?: string) => void;
}) {
  const router = useRouter();
  const defaults = {
    scope: (search.scope && Object.hasOwn(leagueLabels, search.scope)) ? search.scope : "all",
    period, market: search.market === "only_corners" ? "corners_only" : search.market === "no_corners" ? "no_corners" : "",
    method: methods.includes(search.capital_method ?? "") ? search.capital_method! : "", minimum: "10", strategy: "", band: "", category: "profit", drawdown: "", positive: false,
    from: search.date_from ?? "", to: search.date_to ?? "", round: search.round_number ?? "",
  };
  const [draft, setDraft] = useState(defaults);
  const [filters, setFilters] = useState(defaults);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(10);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [columnSort, setColumnSort] = useState<{key: string; direction: "asc" | "desc"} | null>(null);
  const [comparison, setComparison] = useState<Row[]>([]);
  const base = baseParams({...search, scope: filters.scope, date_from: filters.from, date_to: filters.to,
    round_number: filters.round}, {period: filters.period});
  const baseQuery = base.toString();
  const query = baseQuery + "&" + new URLSearchParams({
    category: filters.category, min_settled: filters.minimum, page: String(page), size: String(size),
    ...(filters.strategy ? {strategy: filters.strategy} : {}),
    ...(filters.band ? {only_band: filters.band} : {}),
    ...(filters.market ? {only_market: filters.market} : {}),
    ...(filters.method ? {method: filters.method} : {}),
    ...(filters.positive ? {positive: "true"} : {}),
    ...(filters.drawdown ? {drawdown: String(Number(filters.drawdown) / 100)} : {}),
    ...(columnSort ? {column_sort: columnSort.key, direction: columnSort.direction} : filters.category === "drawdown" ? {column_sort: "drawdown", direction: "asc"} : {}),
    refresh: String(refresh),
  });
  const {result, loading, error} = useRanking(query);
  const {result: detailResult, error: detailError} = useRanking(detailId ? baseQuery + "&detail=" + encodeURIComponent(detailId) : null, false);
  useEffect(() => {
    if (result || error) onLoaded(result?.end);
  }, [result, error, onLoaded]);
  const choose = (key: "scope" | "period" | "market" | "method" | "minimum" | "strategy" | "band" | "category",
    label: string, values: Record<string, string>) => <label>{label}
      <select value={draft[key]} onChange={event => setDraft({...draft, [key]: event.target.value})}>
        {Object.entries(values).map(([id, title]) => <option key={id} value={id}>{title}</option>)}
      </select>
    </label>;
  const headerFilters: Record<HeaderFilter, Record<string, string>> = {
    strategy: {"": "Todas", ...STRATEGY_LABELS},
    scope: leagueLabels,
    band: {"": "Todas", ...Object.fromEntries(CAPITAL_BANDS.map(band => [band, bandLabel(band)]))},
    market: {"": "Todos", ...MARKET_SCOPE_LABELS},
    method: {"": "Todos", ...Object.fromEntries(methods.map(method => [method, METHOD_LABELS[method] ?? method]))},
  };
  const effectiveSort = columnSort ?? {key: filters.category, direction: filters.category === "drawdown" ? "asc" : "desc"};
  const sortLabel = columnSort ? tableColumns.find(([, key]) => key === columnSort.key)?.[0] : SORT_OPTIONS[filters.category];
  return <>
    <form className="best-filters" onSubmit={event => {
      event.preventDefault(); setFilters(draft); setColumnSort(null); setPage(1); setDetailId(null); setComparison([]);
    }}>
      {choose("period", "Periodo", periods)}
      {choose("scope", "Competiciones", leagueLabels)}
      {choose("market", "Mercados", {"": "Todos los ámbitos", ...MARKET_SCOPE_LABELS})}
      {choose("method", "Método de capital", {"": "Todos los métodos",
        ...Object.fromEntries(methods.map(method => [method, METHOD_LABELS[method] ?? method]))})}
      {choose("minimum", "Mín. financiadas", Object.fromEntries(SETTLED_OPTIONS.map(n => [String(n), `≥ ${n}`]))) }
      <button className="lab-apply" type="submit"><Filter size={15}/>Aplicar filtros</button>
      {draft.period === "custom" && <>
        <label>Desde<input type="date" required value={draft.from} onChange={event => setDraft({...draft, from: event.target.value})}/></label>
        <label>Hasta<input type="date" required min={draft.from} value={draft.to} onChange={event => setDraft({...draft, to: event.target.value})}/></label>
      </>}
      {draft.period === "round" && <label>Número de jornada<input type="number" min={1} max={150} required value={draft.round}
        onChange={event => setDraft({...draft, round: event.target.value})}/></label>}
      <details className="best-more">
        <summary>Más filtros</summary>
        <div>
          {choose("category", "Orden", SORT_OPTIONS)}
          {choose("strategy", "Estrategia", {"": "Todas", ...STRATEGY_LABELS})}
          {choose("band", "Rango de cuotas", {"": "Todos", ...Object.fromEntries(CAPITAL_BANDS.map(b => [b, bandLabel(b)]))})}
          <label>Caída máxima (%)<input type="number" min={0} max={100} value={draft.drawdown}
            onChange={event => setDraft({...draft, drawdown: event.target.value})}/></label>
          <label className="best-check"><input type="checkbox" checked={draft.positive}
            onChange={event => setDraft({...draft, positive: event.target.checked})}/>Solo beneficio positivo</label>
          <button type="button" onClick={() => {setDraft(defaults); setFilters(defaults); setColumnSort(null); setDetailId(null); setComparison([]); setPage(1);}}>Restablecer</button>
        </div>
      </details>
    </form>
    {!!comparison.length && <section className="best-table">
      <header><BarChart3 aria-hidden/><div><h2>Comparar estrategias</h2>
        <p>{comparison.length === 1 ? "Selecciona otra combinación de la tabla" : "Resultado virtual en el periodo elegido"}</p></div>
        <button className="best-action ml-auto" type="button" onClick={() => setComparison([])}>Cerrar</button>
      </header>
      <div className="best-compare">
        {comparison.map(row => <article key={row.id}><strong>{strategyName(row)} · {name(row)}</strong>
          <p>{leagueLabels[row.scope]} · {MARKET_SCOPE_LABELS[row.market_scope]} · {bandLabel(row.band)}</p>
          <MiniCurve row={row}/>
          <p>{money(row.metrics.net_profit_cents)} · ROI {rate(row.metrics.roi)} · Caída máx. {rate(row.metrics.max_drawdown_pct)}</p>
        </article>)}
      </div>
    </section>}
    <section className="best-table">
      <header>
        <BarChart3 aria-hidden/>
        <div><h2>Clasificación de estrategias</h2><p>{result ? `${result.total} combinaciones · ${sortLabel}` : "Rentabilidad y evolución del capital virtual"}</p></div>
        <label>Mostrar <select value={size} onChange={event => {setSize(Number(event.target.value)); setPage(1);}}>
          {PAGE_SIZES.map(n => <option key={n}>{n}</option>)}
        </select></label>
      </header>
      {loading && <p role="status" className="best-status">{result ? "Actualizando…" : "Calculando la clasificación…"}</p>}
      {error && <p role="alert" className="best-status">{error}</p>}
      {result && result.rows.length === 0 && <p className="best-status">Sin combinaciones para los filtros seleccionados.</p>}
      {!!result?.rows.length && <>
        <div className="capital-table-scroll">
          <ResponsiveTable mode="cards" primary="0,1,7,8,9,15" className="capital-data-table">
            <thead><tr>{tableColumns.map(([label, key]) => {
              const headerFilter = Object.hasOwn(headerFilters, key) ? key as HeaderFilter : undefined;
              const selected = effectiveSort.key === key;
              return <th key={label} aria-sort={selected ? (effectiveSort.direction === "asc" ? "ascending" : "descending") : undefined}>
                {key ? <button type="button" className="best-column-sort" onClick={() => {
                  const direction = selected ? (effectiveSort.direction === "asc" ? "desc" : "asc")
                    : headerFilter || key === "drawdown" || key === "risk" ? "asc" : "desc";
                  setColumnSort({key, direction}); setPage(1);
                }}>{label} <span aria-hidden>{selected ? (effectiveSort.direction === "asc" ? "↑" : "↓") : "↕"}</span></button> : label}
                {headerFilter && <select className="best-column-filter" aria-label={`Filtrar ${label.toLowerCase()}`}
                  value={filters[headerFilter]} onChange={event => {
                    const value = event.target.value;
                    setFilters({...filters, [headerFilter]: value}); setDraft({...draft, [headerFilter]: value});
                    setPage(1); setDetailId(null); setComparison([]);
                  }}>
                  {Object.entries(headerFilters[headerFilter]).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
                </select>}
              </th>;
            })}</tr></thead>
            <tbody>{result.rows.map((row, i) => {
              const rank = (result.page - 1) * size + i + 1;
              const dd = row.metrics.max_drawdown_pct;
              const risk = dd >= .25 ? "Alto" : dd >= .12 ? "Medio" : "Bajo";
              const href = strategyResultsUrl(row, base);
              return <ResponsiveRow key={row.id} className="best-result-row" onClick={event => {
                if (event.target instanceof Element && !event.target.closest("a, button")) router.push(href);
              }}>
                <td><span className={`best-position best-position-${rank}`}>{rank}</span></td>
                <td><Link className="best-tag best-strategy-link" href={href} prefetch={false}>{strategyName(row)}</Link></td>
                <td><span className="best-tag best-league">{leagueLabels[row.scope]}</span></td>
                <td>{bandLabel(row.band).replace("Principal · ", "")}</td><td>{MARKET_SCOPE_LABELS[row.market_scope]}</td>
                <td>{name(row)}</td>
                <td>{rate(row.predictive?.accuracy)}</td>
                <td className="text-emerald-300">{row.predictive?.wins ?? "—"}</td>
                <td className="text-red-300">{row.predictive?.losses ?? "—"}</td>
                <td className={row.metrics.net_profit_cents >= 0 ? "text-emerald-300" : "text-red-300"}>{money(row.metrics.net_profit_cents)}</td>
                <td>{rate(row.metrics.roi)}</td><td>{rate(dd)}</td>
                <td>{row.confidence.sample} / {row.predictive?.settled ?? row.confidence.sample}</td>
                <td><MiniCurve row={row}/></td><td><span className={`best-risk best-risk-${risk.toLowerCase()}`}>{risk}</span></td>
                <td><div className="best-actions">
                  <button className="best-action" type="button" aria-pressed={comparison.some(item => item.id === row.id)}
                    onClick={() => setComparison(rows => rows.some(item => item.id === row.id)
                      ? rows.filter(item => item.id !== row.id) : [...rows.slice(-1), row])}>Comparar</button>
                  <button className="best-detail" type="button" aria-label="Ver detalle" title="Ver detalle"
                    onClick={() => setDetailId(row.id)}>⋯</button>
                </div></td>
              </ResponsiveRow>;
            })}</tbody>
          </ResponsiveTable>
        </div>
        <nav className="best-pages" aria-label="Paginación">
          <button disabled={result.page <= 1 || loading} onClick={() => setPage(result.page - 1)}>Anterior</button>
          <span>Página {result.page} de {result.pages}</span>
          <button disabled={result.page >= result.pages || loading} onClick={() => setPage(result.page + 1)}>Siguiente</button>
        </nav>
      </>}
    </section>
    {detailId && !detailResult && <p role="status" className="capital-note">{detailError || "Cargando detalle…"}</p>}
    {detailId && detailResult?.detail && detailResult.rows[0] &&
      <Detail row={detailResult.rows[0]} data={detailResult.detail} onClose={() => setDetailId(null)}/>}
  </>;
}

function EvolutionView({search}: {search: Search}) {
  const base = useMemo(() => baseParams(search, {period: "all"}), [search]);
  const query = base.toString() + "&category=profit&size=1";
  const {result, loading, error} = useRanking(query);
  const combo = result?.top[0] ?? null;
  const detailQuery = combo ? base.toString() + "&detail=" + encodeURIComponent(combo.id) : null;
  const {result: detail} = useRanking(detailQuery);
  return <section className={panel + " space-y-2"}>
    <h2 className="text-base font-semibold text-white">Evolución temporal de la mejor combinación histórica</h2>
    <p className="capital-note">Curva de capital virtual de {combo ? `${strategyName(combo)} · ${bandLabel(combo.band)} · ${name(combo)}` : "—"} a lo largo de toda la temporada.</p>
    {loading && <p className="capital-note">Calculando…</p>}
    {error && <p role="alert" className="capital-note">{error}</p>}
    {detail?.detail && <div className="h-40">
      <Sparkline points={detail.detail.curve.filter(p => p.kind === "settlement")} width={640} height={140}/>
    </div>}
    {combo && <p className="capital-note">Beneficio acumulado {money(combo.metrics.net_profit_cents)} · ROI {rate(combo.metrics.roi)}
      {" · "}Acierto acumulado {rate(combo.predictive?.accuracy)} · Caída máxima {rate(combo.metrics.max_drawdown_pct)}</p>}
    <p className="capital-note">Para comparar la evolución de otra combinación, ábrela desde la tabla de &ldquo;Mejores estrategias&rdquo; y pulsa su fila.</p>
  </section>;
}

function MarketBreakdownView({search}: {search: Search}) {
  // Cruce por market_scope (todos/sin córners/solo córners), que es la
  // dimension de mercado que YA calcula capital_ranking por combinación. Un
  // desglose por mercado EXACTO (1X2, O/U goles, ambos marcan...) no existe
  // todavia como agregado reutilizable -- se deja documentado como siguiente
  // iteracion en vez de fingir un filtro que no filtraria nada real.
  const base = useMemo(() => baseParams(search, {period: "all"}), [search]);
  const query = base.toString() + "&category=general&size=50&min_settled=0";
  const {result, loading, error} = useRanking(query);
  return <section className={panel + " space-y-2"}>
    <h2 className="text-base font-semibold text-white">Análisis por mercado</h2>
    <p className="capital-note">Acierto, muestra, beneficio y riesgo de cada combinación, cruzados con el ámbito de mercado (todos los mercados / sin córners / solo córners).</p>
    {loading && <p className="capital-note">Calculando…</p>}
    {error && <p role="alert" className="capital-note">{error}</p>}
    {result && <div className="capital-table-scroll">
      <ResponsiveTable mode="cards" primary="0,1,2" className="capital-data-table">
        <thead><tr>{["Estrategia", "Método", "Mercados", "Acierto", "A/F", "Beneficio", "ROI", "Riesgo"].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{result.rows.slice(0, 30).map(row => <ResponsiveRow key={row.id}>
          <td>{strategyName(row)}</td><td>{name(row)}</td><td>{MARKET_SCOPE_LABELS[row.market_scope]}</td>
          <td>{rate(row.predictive?.accuracy)}</td>
          <td>{row.predictive ? `${row.predictive.wins}/${row.predictive.losses}` : "—"}</td>
          <td className={row.metrics.net_profit_cents >= 0 ? "text-emerald-300" : "text-red-300"}>{money(row.metrics.net_profit_cents)}</td>
          <td>{rate(row.metrics.roi)}</td><td>{rate(row.metrics.max_drawdown_pct)}</td>
        </ResponsiveRow>)}</tbody>
      </ResponsiveTable>
    </div>}
  </section>;
}

function LeaderSelections({search}: {search: Search}) {
  const params = baseParams(search, {period: search.leader_period ?? "all", detail: search.leader_detail});
  const {result, error, loading} = useRanking(params.toString(), false);
  const backHref = url({...search, leader_detail: undefined, leader_period: undefined});
  const row = result?.rows[0];
  return <section className="best-dashboard">
    <Link href={backHref} prefetch={false} className="w-fit text-sm text-violet-300 hover:underline">← Volver a Mejores estrategias</Link>
    <h1 className="text-2xl font-semibold">Selecciones del líder</h1>
    {result && <p className="capital-note">{formatMatchDateTime(result.start)} – {formatMatchDateTime(result.end)}</p>}
    {loading && <p role="status" className="capital-note">Cargando selecciones…</p>}
    {error && <p role="alert" className="capital-note">{error}</p>}
    {row && result.detail && <Detail key={row.id} row={row} data={result.detail}/>}
  </section>;
}

export default function BestStrategies(props: {search: Search; customMethods: string[]}) {
  if (props.search.leader_detail) return <LeaderSelections search={props.search}/>;
  return <StrategiesRanking {...props}/>;
}

function StrategiesRanking({search, customMethods}: {search: Search; customMethods: string[]}) {
  const [subview, setSubview] = useState<Subview>("ranking");
  const [refresh, setRefresh] = useState(0);
  const [updated, setUpdated] = useState("");
  const onLoaded = useCallback((stamp?: string) => {
    if (stamp) setUpdated(stamp);
  }, []);
  const methods = [...new Set([...Object.keys(METHOD_LABELS).filter(name => name !== "optima_retrospectiva"), ...customMethods])];
  const period = subview === "weekend" ? "weekend" : subview === "monthly" ? "last_30_days"
    : subview === "historical" ? "all" : search.period ?? "season";
  const leaders = [["Líder del último fin de semana", "weekend"], ["Líder de los últimos siete días", "last_7_days"],
    ["Líder histórico", "all"]];
  return <div className="best-dashboard">
    <header className="best-heading">
      <FlaskConical aria-hidden/>
      <div><h1>Mejores estrategias</h1><p>Clasificación de estrategias, mercados y métodos de capital</p></div>
      <div className="best-update"><CalendarDays size={17} aria-hidden/>
        <span>Datos hasta<br/>{updated ? formatMatchDateTime(updated) : "Cargando…"}</span>
        <button type="button" aria-label="Actualizar clasificación" title="Actualizar clasificación"
          onClick={() => {setRefresh(Date.now());}}><RefreshCw size={17}/></button>
      </div>
    </header>
    <div className="best-leaders">{leaders.map(([title, p], i) => <LeaderCard key={p} title={title}
      rank={i + 1} params={baseParams(search, {period: p, refresh: String(refresh)})}/>)}</div>
    <nav className="best-tabs" aria-label="Vistas de Mejores estrategias">
      {(Object.entries(SUBVIEWS) as [Subview, string][]).map(([key, label]) => <button key={key} type="button"
        className={`${chip} ${subview === key ? active : idle}`} aria-pressed={subview === key}
        onClick={() => setSubview(key)}>{label}</button>)}
    </nav>
    {subview === "evolution" ? <EvolutionView key={refresh} search={search}/> :
      subview === "markets" ? <MarketBreakdownView key={refresh} search={search}/> :
      <RankingTable key={subview} search={search} period={period} methods={methods} refresh={refresh} onLoaded={onLoaded}/>}
  </div>;
}
