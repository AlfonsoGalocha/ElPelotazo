export type SettlementDetails = {
  traditional_outcome?: string | null;
  final_score?: [number, number] | null;
  economic_outcome?: string | null;
  promotion_source?: string | null;
  early_payout_evidence?: "verified" | "hypothetical" | "insufficient" | "not_triggered" | null;
};

export type EarlyPayoutStats = {
  eligible: number;
  verified: number;
  hypothetical: number;
  insufficient: number;
  converted: number;
  extra_profit_cents: number;
};

const labels = {
  verified: "Promoción +2 verificada",
  hypothetical: "Pago anticipado hipotético",
  insufficient: "Secuencia de goles insuficiente",
  not_triggered: "Sin ventaja de dos goles",
};
const result: Record<string, string> = {won: "Acierto", lost: "Fallo"};

export function SettlementOptions() {
  return <>
    <option value="auto">Resultado final tradicional</option>
    <option value="early_payout">Pago anticipado +2 goles</option>
  </>;
}

export function SettlementDetailsText({ticket}: {ticket: SettlementDetails}) {
  if (!ticket.early_payout_evidence || !ticket.traditional_outcome) return null;
  return <div className="text-xs text-slate-300">
    <p>{labels[ticket.early_payout_evidence]}</p>
    {ticket.promotion_source && <p>Evidencia · {ticket.promotion_source}</p>}
    <p>Resultado tradicional · {result[ticket.traditional_outcome]}{ticket.final_score && ` · ${ticket.final_score.join("–")}`}</p>
    {ticket.economic_outcome !== ticket.traditional_outcome && <p>Resultado económico · {result[ticket.economic_outcome ?? ""]}</p>}
  </div>;
}

export function EarlyPayoutSummary({stats}: {stats?: EarlyPayoutStats}) {
  if (!stats?.eligible) return null;
  const amount = new Intl.NumberFormat("es-ES", {style: "currency", currency: "EUR"}).format(stats.extra_profit_cents / 100);
  return <p className="my-2 text-sm text-slate-300">
    <strong>Pago anticipado +2 goles</strong> · {stats.verified} promociones verificadas · {stats.hypothetical} simulaciones hipotéticas · {stats.insufficient} sin secuencia suficiente · {stats.converted} fallos deportivos con cobro simulado · {amount} adicionales sobre esos importes
  </p>;
}
