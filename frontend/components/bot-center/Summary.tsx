import {money, rate, tone, roi, growth, STATUS_LABELS, type Bot, type CatalogStatus} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";

export default function Summary({bots, catalogStatus}: {bots: Bot[]; catalogStatus: CatalogStatus | null}) {
  const active = bots.filter(b => b.status === "active");
  const paused = bots.filter(b => b.status === "paused");
  const withLedger = bots.filter(b => b.ledger);
  const totalEquity = withLedger.reduce((sum, b) => sum + (b.ledger?.equity_cents ?? 0), 0);
  const totalInitial = withLedger.reduce((sum, b) => sum + (b.ledger?.initial_capital_cents ?? 0), 0);
  const totalProfit = withLedger.reduce(
    (sum, b) => sum + ((b.ledger?.realized_profit_cents ?? 0) - (b.ledger?.realized_loss_cents ?? 0)), 0,
  );
  const kpis: [string, string, string][] = [
    ["Bots activos", String(active.length), ""], ["Bots pausados", String(paused.length), ""],
    ["Capital virtual total", money(totalEquity), ""],
    ["Beneficio virtual total", money(totalProfit), tone(totalProfit)],
    ["Crecimiento agregado", totalInitial ? rate((totalEquity - totalInitial) / totalInitial) : "—",
      totalInitial ? tone(totalEquity - totalInitial) : ""],
  ];
  return <div className="space-y-4">
    <section className={panel}>
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-5">
        {kpis.map(([label, value, color]) => <div key={label}>
          <dt className="text-xs uppercase text-slate-400">{label}</dt>
          <dd className={`mt-1 text-xl font-semibold ${color}`}>{value}</dd>
        </div>)}
      </dl>
    </section>
    {catalogStatus && <section className={panel}>
      <h2 className="mb-3 text-base font-semibold">Catálogo automático (Fase 3)</h2>
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {([
          ["Combinaciones del catálogo", String(catalogStatus.catalog_size)],
          ["Generados", `${catalogStatus.bots_generated} / ${catalogStatus.catalog_size}`],
          ["Activos", String(catalogStatus.active)],
          ["En borrador (candidatos a activar)", String(catalogStatus.draft)],
        ] as [string, string][]).map(([label, value]) => <div key={label}>
          <dt className="text-xs uppercase text-slate-400">{label}</dt>
          <dd className="mt-1 text-xl font-semibold">{value}</dd>
        </div>)}
      </dl>
      <p className="mt-2 text-xs text-slate-500">
        &ldquo;Élite&rdquo; y el estado del Supervisor llegan en la Fase 4 -- de momento no hay clasificación por
        evidencia estadística, solo el recuento de bots generados/activos de arriba.
      </p>
    </section>}
    {!bots.length ? <section className={panel} role="status">
      Todavía no hay evidencia que mostrar -- crea tu primer bot desde la pestaña &ldquo;Constructor&rdquo;.
    </section> : <section className={panel + " overflow-x-auto"}>
      <h2 className="mb-3 text-base font-semibold">Comparativa de bots</h2>
      <table className="w-full min-w-[640px] text-sm">
        <thead className="text-left text-xs uppercase text-slate-400">
          <tr><th className="pb-2 pr-3">Bot</th><th className="pb-2 pr-3">Estado</th><th className="pb-2 pr-3">Capital</th>
            <th className="pb-2 pr-3">Beneficio</th><th className="pb-2 pr-3">ROI</th><th className="pb-2">Crecimiento</th></tr>
        </thead>
        <tbody>{bots.map(bot => {
          const profit = bot.ledger ? bot.ledger.realized_profit_cents - bot.ledger.realized_loss_cents : null;
          return <tr key={bot.id} className="border-t border-surface-border/60">
            <td className="py-2 pr-3">{bot.config.name}</td>
            <td className="py-2 pr-3">{STATUS_LABELS[bot.status] ?? bot.status}</td>
            <td className="py-2 pr-3">{bot.ledger ? money(bot.ledger.equity_cents) : "—"}</td>
            <td className={`py-2 pr-3 ${tone(profit)}`}>{money(profit)}</td>
            <td className={`py-2 pr-3 ${bot.ledger ? tone(roi(bot.ledger)) : ""}`}>{bot.ledger ? rate(roi(bot.ledger)) : "—"}</td>
            <td className={bot.ledger ? tone(growth(bot.ledger)) : ""}>{bot.ledger ? rate(growth(bot.ledger)) : "—"}</td>
          </tr>;
        })}</tbody>
      </table>
    </section>}
    <section className={panel} role="status">
      <h2 className="text-base font-semibold">Supervisor</h2>
      <p className="mt-1 text-sm text-slate-400">
        El supervisor estadístico (deterioro, calibración, propuestas de evolución) llega en una fase posterior del
        Centro de Bots -- de momento no hay informes que mostrar.
      </p>
    </section>
  </div>;
}
