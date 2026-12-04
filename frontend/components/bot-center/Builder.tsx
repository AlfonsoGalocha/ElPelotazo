"use client";
import {useState} from "react";
import {METHOD_LABELS as CONFIG_LABELS} from "../../app/capital-lab/dashboard";
import {useRouter} from "next/navigation";
import {
  BAND_LABELS, COMPETITION_SCOPE_LABELS, FAMILY_LABELS, MARKET_SCOPE_LABELS, METHOD_LABELS, STRATEGY_LABELS,
  type Catalog, type CatalogStatus,
} from "../../app/bot-center/dashboard";
import CatalogPanel from "./CatalogPanel";

const field = "min-h-9 w-full rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm text-slate-100 focus-visible:outline focus-visible:outline-accent";
const label = "flex flex-col gap-1 text-sm text-slate-300";

type ParamField = {key: string; label: string; kind: "cents" | "fraction" | "int"; default: string};
const METHOD_PARAM_FIELDS: Record<string, ParamField[]> = {
  fixed: [{key: "stake_cents", label: "Importe por selección (€)", kind: "cents", default: "10"}],
  percent: [{key: "fraction", label: "Porcentaje del capital disponible", kind: "fraction", default: "0.02"}],
  reinvestment: [
    {key: "base_stake_cents", label: "Importe base (€)", kind: "cents", default: "10"},
    {key: "lockup_selections", label: "Selecciones antes de reinvertir", kind: "int", default: "20"},
    {key: "profit_fraction", label: "Fracción de beneficios reinvertida", kind: "fraction", default: "1"},
  ],
  reserve: [
    {key: "base_stake_cents", label: "Importe por selección (€)", kind: "cents", default: "10"},
    {key: "reserve_fraction", label: "Fracción reservada del capital inicial", kind: "fraction", default: "0.5"},
  ],
  kelly: [
    {key: "kelly_fraction", label: "Fracción de Kelly", kind: "fraction", default: "0.25"},
    {key: "min_stake_cents", label: "Importe mínimo (€)", kind: "cents", default: "2"},
    {key: "min_confidence", label: "Confianza mínima", kind: "fraction", default: "0.3"},
    {key: "min_sample_n", label: "Muestra mínima del mercado", kind: "int", default: "30"},
  ],
};

function parseParamValue(kind: ParamField["kind"], raw: string): number {
  const n = Number(raw);
  if (kind === "cents") return Math.round(n * 100);
  return n;
}

export default function Builder({catalog, catalogStatus}: {catalog: Catalog; catalogStatus: CatalogStatus | null}) {
  const router = useRouter();
  const [family, setFamily] = useState<string>("static");
  const [strategy, setStrategy] = useState<string>(catalog.strategies[0] ?? "original");
  const [band, setBand] = useState<string>(catalog.bands[0] ?? "principal");
  const [method, setMethod] = useState<string>(catalog.capital_methods[0] ?? "fixed");
  const [variant,setVariant] = useState("");
  const [params, setParams] = useState<Record<string, string>>({});
  const [competitionScope, setCompetitionScope] = useState<string>("main");
  const [marketScope, setMarketScope] = useState<string>("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<number | null>(null);

  const paramFields = METHOD_PARAM_FIELDS[method] ?? [];

  async function submit(formData: FormData) {
    setBusy(true);
    setError(null);
    const competitionCodes = (formData.get("competition_codes") as string ?? "")
      .split(",").map(s => s.trim()).filter(Boolean);
    const allowedMarkets = (formData.get("allowed_markets") as string ?? "")
      .split(",").map(s => s.trim()).filter(Boolean);
    let capitalMethodParams: Record<string, unknown> = {};
    for (const f of paramFields) capitalMethodParams[f.key] = parseParamValue(f.kind, params[f.key] ?? f.default);

    if (method === "cai" && !variant) {
      capitalMethodParams.profile = Number(formData.get("cai_profile"));
      const policy = String(formData.get("cai_policy"));
      if (policy !== "v1") {
        capitalMethodParams.engine_version = 2;
        capitalMethodParams.policy = policy;
      }
    }
    const preset = catalog.capital_configurations.find(c=>c.method===method && c.name===variant);
    if(preset) capitalMethodParams = preset.params;
    const body = {
      name: formData.get("name"), description: formData.get("description") || null, family,
      strategy, band, capital_method: method, capital_method_params: capitalMethodParams,
      initial_capital_cents: Math.round(Number(formData.get("initial_capital")) * 100),
      competition_scope: competitionScope,
      competition_codes: competitionScope === "individual" ? competitionCodes : null,
      market_scope: marketScope, allowed_markets: allowedMarkets.length ? allowedMarkets : null,
      decision_timestamp_offset_minutes: Number(formData.get("offset") || 0),
      experimental_group: formData.get("experimental_group") || null,
    };
    try {
      const response = await fetch("/bot-center/api/bots", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "No se pudo crear el bot.");
      setCreated(data.id);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado al crear el bot.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="space-y-4">
  <CatalogPanel status={catalogStatus} catalog={catalog}/>
  <form action={submit} className="lab-panel space-y-4 p-4 sm:p-5">
    <h2 className="text-lg font-semibold">Constructor manual (vía secundaria)</h2>
    <p className="text-sm text-slate-400">
      Cada bot combina una de las 8 estrategias del Laboratorio de Estrategias con uno de los métodos de capital del
      Laboratorio de Capital, y tiene su propia banca virtual independiente. Una vez activado, los cambios
      sustanciales crean una nueva versión o un bot nuevo -- nunca se reinterpreta lo ya decidido. La vía principal
      para poblar el Centro de Bots es el catálogo automático de arriba; este formulario es para bots a medida.
    </p>
    <div className="grid gap-3 sm:grid-cols-2">
      <label className={label}>Nombre<input className={field} name="name" required minLength={3} maxLength={120}/></label>
      <label className={label}>Grupo experimental (opcional)<input className={field} name="experimental_group" maxLength={32}/></label>
    </div>
    {method === "cai" && !variant && <div className="grid gap-3 sm:grid-cols-2"><label className={label}>Versión y política CAI
      <select className={field} name="cai_policy" defaultValue="proteccion">
        <option value="proteccion">V2 · Protección progresiva</option><option value="riesgo">V2 · Riesgo adaptativo</option>
        <option value="compuesta">V2 · Compuesta</option><option value="v1">V1 · Referencia</option>
      </select>
    </label><label className={label}>Perfil CAI
      <select className={field} name="cai_profile" defaultValue="1">
        <option value="0">Prudente</option><option value="1">Equilibrado</option><option value="2">Intensivo</option>
      </select>
    </label></div>}
    <label className={label}>Descripción (opcional)<textarea className={field} name="description" rows={2}/></label>
    <div className="grid gap-3 sm:grid-cols-3">
      <label className={label}>Familia
        <select className={field} value={family} onChange={e => setFamily(e.target.value)}>
          {catalog.bot_families.map(f => <option key={f} value={f}>{FAMILY_LABELS[f] ?? f}</option>)}
        </select>
        {family !== "static" && <span className="text-xs text-amber-300">
          Disponible a partir de la Fase 5 -- de momento el bot se crea como estático.
        </span>}
      </label>
      <label className={label}>Estrategia
        <select className={field} value={strategy} onChange={e => setStrategy(e.target.value)}>
          {catalog.strategies.map(s => <option key={s} value={s}>{STRATEGY_LABELS[s] ?? s}</option>)}
        </select>
      </label>
      <label className={label}>Banda de cuotas
        <select className={field} value={band} onChange={e => setBand(e.target.value)}>
          {catalog.bands.map(b => <option key={b} value={b}>{BAND_LABELS[b] ?? b}</option>)}
        </select>
      </label>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <label className={label}>Familia de capital
        <select className={field} value={method} onChange={e => {setMethod(e.target.value); setVariant(""); setParams({});}}>
          {catalog.capital_methods.map(m => <option key={m} value={m}>{METHOD_LABELS[m] ?? m}</option>)}
        </select>
      </label>
      <label className={label}>Capital virtual inicial (€)
        <input className={field} name="initial_capital" type="number" min={1} step="0.01" defaultValue="300" required/>
      </label>
    </div>
    <label className={label}>Configuración de capital
      <select className={field} value={variant} onChange={event=>setVariant(event.target.value)}>
        <option value="">Personalizada</option>
        {catalog.capital_configurations.filter(c=>c.method===method).map(c=>
          <option value={c.name} key={c.name}>{CONFIG_LABELS[c.name] ?? c.name}</option>)}
      </select>
    </label>
    {!variant && <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {paramFields.map(f => <label key={f.key} className={label}>{f.label}
        <input className={field} type="number" step="any" defaultValue={f.default}
          onChange={e => setParams(prev => ({...prev, [f.key]: e.target.value}))}/>
      </label>)}
    </div>}
    <div className="grid gap-3 sm:grid-cols-2">
      <label className={label}>Competiciones
        <select className={field} value={competitionScope} onChange={e => setCompetitionScope(e.target.value)}>
          {catalog.competition_scopes.map(s => <option key={s} value={s}>{COMPETITION_SCOPE_LABELS[s] ?? s}</option>)}
        </select>
      </label>
      {competitionScope === "individual" && <label className={label}>Códigos de competición (separados por comas)
        <input className={field} name="competition_codes" placeholder="la_liga, premier_league"/>
      </label>}
      <label className={label}>Mercados
        <select className={field} value={marketScope} onChange={e => setMarketScope(e.target.value)}>
          {catalog.market_scopes.map(s => <option key={s} value={s}>{MARKET_SCOPE_LABELS[s] ?? s}</option>)}
        </select>
      </label>
      <label className={label}>Mercados permitidos, opcional (separados por comas)
        <input className={field} name="allowed_markets" placeholder="home_win, over_2_5"/>
      </label>
      <label className={label}>Minutos de espera tras la captura de la estrategia
        <input className={field} name="offset" type="number" min={0} defaultValue="0"/>
      </label>
    </div>
    <div className="flex items-center gap-3">
      <button type="submit" disabled={busy}
        className="min-h-9 rounded-md border border-accent/70 bg-accent/20 px-4 text-sm font-medium text-white hover:bg-accent/30 disabled:opacity-50">
        {busy ? "Creando…" : "Crear bot (en borrador)"}
      </button>
      {created != null && <span className="text-sm text-emerald-400">
        Bot #{created} creado como borrador -- inícialo desde la pestaña &ldquo;Bots activos&rdquo;.
      </span>}
      {error && <span className="text-sm text-red-400">{error}</span>}
    </div>
  </form>
  </div>;
}
