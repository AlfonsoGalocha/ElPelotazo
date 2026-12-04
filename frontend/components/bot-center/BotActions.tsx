"use client";
import {useState} from "react";
import {useRouter} from "next/navigation";

const ACTIONS: Record<string, {label: string; next: string}[]> = {
  draft: [{label: "Iniciar", next: "start"}, {label: "Archivar", next: "archive"}],
  active: [{label: "Pausar", next: "pause"}, {label: "Archivar", next: "archive"}],
  paused: [{label: "Reanudar", next: "resume"}, {label: "Archivar", next: "archive"}],
  archived: [],
};

export default function BotActions({botId, status}: {botId: number; status: string}) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const actions = ACTIONS[status] ?? [];

  async function apply(next: string) {
    setBusy(next);
    setError(null);
    try {
      const response = await fetch(`/bot-center/api/bots/${botId}/${next}`, {method: "POST"});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail ?? "No se pudo aplicar la acción.");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado.");
    } finally {
      setBusy(null);
    }
  }

  return <div className="flex flex-wrap items-center gap-1.5">
    {actions.map(action => <button key={action.next} type="button" disabled={busy !== null}
      className="rounded-md border border-surface-border px-2 py-1 text-xs text-slate-200 hover:bg-surface-raised disabled:opacity-50"
      onClick={() => apply(action.next)}>{busy === action.next ? "…" : action.label}</button>)}
    {error && <span className="text-xs text-red-400">{error}</span>}
  </div>;
}
