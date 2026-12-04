import {money, rate, tone, type BotTotals, type CatalogStatus} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";

export default function Summary({totals, catalogStatus, eliteTotal}: {
  totals: BotTotals | null; catalogStatus: CatalogStatus | null; eliteTotal: number | null;
}) {
  const {active, paused, equity:totalEquity, initial:totalInitial, profit:totalProfit} =
    totals ?? {active:0,paused:0,equity:0,initial:0,profit:0};
  const kpis: [string, string, string][] = [
    ["Bots activos", String(active), ""], ["Bots pausados", String(paused), ""],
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
          ["Élite / candidato a élite", eliteTotal == null ? "—" : String(eliteTotal)],
        ] as [string, string][]).map(([label, value]) => <div key={label}>
          <dt className="text-xs uppercase text-slate-400">{label}</dt>
          <dd className="mt-1 text-xl font-semibold">{value}</dd>
        </div>)}
      </dl>
    </section>}
  </div>;
}
