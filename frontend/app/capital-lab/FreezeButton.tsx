"use client";
import {useState} from "react";
import {useRouter} from "next/navigation";
import {params, url, type Search} from "./dashboard";

export default function FreezeButton({search}: {search: Search}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return <div className="flex flex-col gap-1">
    <button type="button" disabled={busy}
      className="flex min-h-9 items-center justify-center gap-1.5 rounded-md border border-accent/70 bg-accent/20 px-3 text-sm font-medium text-white hover:bg-accent/30 disabled:opacity-50"
      onClick={async () => {
        setBusy(true);
        setError(null);
        try {
          const response = await fetch(`/capital-lab/freeze?${params(search)}`, {method: "POST"});
          const data = await response.json();
          if (!response.ok) throw new Error(data.detail ?? "No se pudo congelar la configuración.");
          router.push(url({...search, method: data.name, mode: "prospective", tab: "live"}));
        } catch (err) {
          setError(err instanceof Error ? err.message : "Error al congelar la configuración.");
        } finally {
          setBusy(false);
        }
      }}>
      {busy ? "Congelando…" : "Congelar esta configuración para seguimiento prospectivo"}
    </button>
    {error && <p className="text-xs text-red-400">{error}</p>}
    <p className="text-xs text-slate-400">
      Calcula la fracción óptima ahora mismo y crea un escenario propio con su propio capital virtual, que a partir
      de este momento sigue las próximas selecciones de forma prospectiva -- nunca recalcula lo ya decidido.
    </p>
  </div>;
}
