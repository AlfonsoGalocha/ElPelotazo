export type SettlementDetails = {
  traditional_outcome?: string | null;
  final_score?: [number, number] | null;
  economic_outcome?: string | null;
  promotion_source?: string | null;
  early_payout_evidence?: "verified" | "hypothetical" | "insufficient" | "not_triggered" | null;
};

// La ventaja de 2 goles es acierto SIEMPRE (pedido explícito del usuario) --
// esta nota es solo informativa (por qué se considera acierto), nunca un
// segundo resultado alternativo. Nunca se muestra un toggle para activarla
// o desactivarla ni un resumen aparte de "pago anticipado".
export function SettlementDetailsText({ticket}: {ticket: SettlementDetails}) {
  if (ticket.economic_outcome !== "won" || ticket.traditional_outcome !== "lost" || !ticket.early_payout_evidence) return null;
  return <div className="text-xs text-slate-300">
    <p>Acierto por ventaja de 2 goles{ticket.final_score && ` · marcador final ${ticket.final_score.join("–")}`}</p>
    {ticket.promotion_source && <p>Evidencia · {ticket.promotion_source}</p>}
  </div>;
}
