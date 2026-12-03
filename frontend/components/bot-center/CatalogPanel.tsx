"use client";
import {useState} from "react";
import {useRouter} from "next/navigation";
import type {Catalog, CatalogStatus} from "../../app/bot-center/dashboard";

const field = "min-h-9 w-full rounded-md border border-surface-border bg-surface-raised px-2.5 text-sm text-slate-100";
const label = "flex flex-col gap-1 text-xs text-slate-300";

export default function CatalogPanel({status, catalog}: {status: CatalogStatus | null; catalog: Catalog}) {
  const router = useRouter();
  const [busy, setBusy] = useState<"sync" | "activate" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<string>("");
  const [band, setBand] = useState<string>("");
  const [method, setMethod] = useState<string>("");
  const [scope, setScope] = useState<string>("");

  async function run(action: "sync" | "activate") {
    setBusy(action);
    setError(null);
    setMessage(null);
    try {
      const body = action === "activate" ? JSON.stringify({
        strategy: strategy || null, band: band || null, capital_method: method || null, market_scope: scope || null,
      }) : undefined;
      const response = await fetch(`/bot-center/api/catalog/${action}`, {
        method: "POST", headers: body ? {"Content-Type": "application/json"} : undefined, body,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "No se pudo completar la acción.");
      setMessage(action === "sync"
        ? `${data.created} bots nuevos generados (sin activar).`
        : `${data.activated} bots activados.`);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado.");
    } finally {
      setBusy(null);
    }
  }

  return <section className="lab-panel space-y-3 p-4 sm:p-5">
    <h2 className="text-lg font-semibold">Catálogo automático</h2>
    <p className="text-sm text-slate-400">
      Un bot por cada combinación de las 8 estrategias × 6 bandas × 3 cohortes de mercado × 11 configuraciones de
      capital del Laboratorio de Capital (incluye los 3 perfiles de Capitalización Adaptativa Inteligente) --
      {status ? ` ${status.catalog_size} combinaciones en total.` : ""} Se generan en borrador: activarlos es una
      acción explícita y reversible, nunca automática. El formulario manual de abajo es la vía secundaria (spec 1).
    </p>
    {status && <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-sm">
      <div><dt className="text-xs uppercase text-slate-400">Generados</dt><dd className="font-semibold">{status.bots_generated} / {status.catalog_size}</dd></div>
      <div><dt className="text-xs uppercase text-slate-400">Activos</dt><dd className="font-semibold text-emerald-400">{status.active}</dd></div>
      <div><dt className="text-xs uppercase text-slate-400">En borrador</dt><dd className="font-semibold">{status.draft}</dd></div>
      <div><dt className="text-xs uppercase text-slate-400">Catálogo completo</dt><dd className="font-semibold">{status.fully_generated ? "Sí" : "No"}</dd></div>
    </dl>}
    <div className="flex flex-wrap items-end gap-3">
      <button type="button" disabled={busy !== null}
        className="min-h-9 rounded-md border border-accent/70 bg-accent/20 px-4 text-sm font-medium text-white hover:bg-accent/30 disabled:opacity-50"
        onClick={() => run("sync")}>{busy === "sync" ? "Generando…" : "Sincronizar catálogo"}</button>
      <label className={label}>Estrategia
        <select className={field} value={strategy} onChange={e => setStrategy(e.target.value)}>
          <option value="">Todas</option>{catalog.strategies.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <label className={label}>Banda
        <select className={field} value={band} onChange={e => setBand(e.target.value)}>
          <option value="">Todas</option>{catalog.bands.map(b => <option key={b} value={b}>{b}</option>)}
        </select>
      </label>
      <label className={label}>Método de capital
        <select className={field} value={method} onChange={e => setMethod(e.target.value)}>
          <option value="">Todos</option>{catalog.capital_methods.map(m => <option key={m} value={m}>{m}</option>)}
        </select>
      </label>
      <label className={label}>Cohorte
        <select className={field} value={scope} onChange={e => setScope(e.target.value)}>
          <option value="">Todas</option>{catalog.market_scopes.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <button type="button" disabled={busy !== null}
        className="min-h-9 rounded-md border border-surface-border px-4 text-sm font-medium text-slate-100 hover:bg-surface-raised disabled:opacity-50"
        onClick={() => run("activate")}>{busy === "activate" ? "Activando…" : "Activar filtrado (o todo si no filtras)"}</button>
    </div>
    {message && <p className="text-sm text-emerald-400">{message}</p>}
    {error && <p className="text-sm text-red-400">{error}</p>}
  </section>;
}
