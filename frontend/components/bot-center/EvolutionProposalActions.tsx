"use client";
import {useState} from "react";
import {useRouter} from "next/navigation";

export default function EvolutionProposalActions({proposalId}: {proposalId: number}) {
  const router = useRouter();
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");

  async function act(action: "approve" | "reject") {
    if (action === "reject" && !note.trim()) {
      setError("El motivo de rechazo es obligatorio.");
      return;
    }
    setBusy(action);
    setError(null);
    try {
      const response = await fetch(`/bot-center/api/evolution/proposals/${proposalId}/${action}`, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({reviewed_by: "panel-web", review_note: note || null}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "No se pudo completar la acción.");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado.");
    } finally {
      setBusy(null);
    }
  }

  return <div className="flex flex-col gap-1.5">
    <input className="min-h-8 rounded-md border border-surface-border bg-surface-raised px-2 text-xs text-slate-100"
      placeholder="Motivo (obligatorio para rechazar)" value={note} onChange={e => setNote(e.target.value)}/>
    <div className="flex gap-1.5">
      <button type="button" disabled={busy !== null}
        className="rounded-md border border-accent/70 bg-accent/20 px-2 py-1 text-xs text-white hover:bg-accent/30 disabled:opacity-50"
        onClick={() => act("approve")}>{busy === "approve" ? "…" : "Aprobar"}</button>
      <button type="button" disabled={busy !== null}
        className="rounded-md border border-surface-border px-2 py-1 text-xs text-slate-200 hover:bg-surface-raised disabled:opacity-50"
        onClick={() => act("reject")}>{busy === "reject" ? "…" : "Rechazar"}</button>
    </div>
    {error && <span className="text-xs text-red-400">{error}</span>}
  </div>;
}
