import Link from "next/link";
import FixedStrategyEquity from "@/components/FixedStrategyEquity";
import BotTabs from "@/components/BotTabs";
import UpcomingStrategyPicks from "@/components/UpcomingStrategyPicks";
import { getFixedStrategyBots, type ShadowReport } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import { MARKET_DISPLAY_NAMES } from "@/types";

const names: Record<string, string> = { original: "Modelo original", corregida: "Calibración corregida" };
const money = (cents: number) => new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR" }).format(cents / 100);
const outcomes: Record<string, string> = {
  won: "Acierto", lost: "Fallo", pending: "Pendiente", unverified: "Pendiente de verificar", void: "Anulada",
};
const outcomeColors: Record<string, string> = { won: "text-emerald-400", lost: "text-red-400" };

function DecisionHistory({ history }: { history: ShadowReport["history"] }) {
  const columns = ["original", "corregida"] as const;
  const selections = history.filter(row => columns.some(key => row.decisions[key]));
  if (!selections.length) return <p className="mt-2 text-sm text-slate-400">Todavía no hay selecciones registradas.</p>;

  return <table className="mt-3 w-full table-fixed text-left text-sm">
    <thead>
      <tr>{columns.map(key => <th key={key} scope="col" className="px-2 pb-2 font-semibold">{names[key]}</th>)}</tr>
    </thead>
    {selections.map(row => <tbody key={row.match_id} className="border-t border-surface-border">
      <tr>{columns.map(key => {
        const pick = row.decisions[key];
        return <td key={key} className="px-2 py-3 align-top">
          <Link className="block font-medium hover:underline" href={`/matches/${row.match_id}`}>{row.match}</Link>
          <time dateTime={row.capture} className="mb-1 block text-xs text-slate-400">{formatMatchDateTime(row.capture)}</time>
          {pick ? <>
            <div>{MARKET_DISPLAY_NAMES[pick.market] ?? pick.market}</div>
            <div className="text-slate-400">
              {pick.price.toFixed(2)} · <span className={outcomeColors[pick.outcome]}>{outcomes[pick.outcome] ?? pick.outcome}</span>
            </div>
          </> : <span className="text-slate-400">Sin selección</span>}
        </td>;
      })}</tr>
    </tbody>)}
  </table>;
}

export default async function BotBankrollPage() {
  const report = await getFixedStrategyBots().catch(() => null);
  return <main className="space-y-5">
    <h1 className="text-2xl font-bold">Banca del bot</h1>
    <p className="rounded-md border border-surface-border bg-surface-raised px-3 py-2 text-sm text-slate-300">
      Este sistema queda como histórico. Las nuevas configuraciones, la banca virtual independiente por bot y la
      comparación competitiva viven ahora en el{" "}
      <Link className="text-accent hover:underline" href="/bot-center">Centro de Bots</Link>.
    </p>
    <BotTabs />
    <p className="text-sm text-slate-400">Ligas principales y experimentales · Captura entre 5 horas y 15 minutos antes del inicio · Cuota 1,35–1,50 · 100 € ficticios por selección. Cada estrategia lleva su propio saldo de resultados desde 0 €.</p>
    {report ? <>
      <div className="grid gap-3 sm:grid-cols-2">{Object.entries(report.strategies).map(([key, row]) =>
        <article key={key} className="rounded-lg border border-surface-border bg-card p-4">
          <h2 className="font-semibold">{names[key]}</h2>
          <div className="my-2 text-2xl">{money(row.profit_cents)}</div>
          <p className="text-sm text-slate-400">{row.wins} aciertos · {row.losses} fallos · {row.selections - row.settled - row.void} pendientes</p>
          <p className="text-sm text-slate-400">ROI {row.roi === null ? "—" : `${(row.roi * 100).toFixed(1)} %`} · Caída máxima {money(row.drawdown_cents)}</p>
        </article>
      )}</div>
      <section className="space-y-2 rounded-lg border border-surface-border bg-card p-4">
        <h2 className="font-semibold">Evolución de los nuevos bots</h2>
        <FixedStrategyEquity original={report.strategies.original?.curve} corrected={report.strategies.corregida?.curve} />
      </section>
      {report.baseline && <details open className="space-y-3 rounded-lg border border-surface-border bg-card p-4">
        <summary className="cursor-pointer font-semibold">Histórico de las dos estrategias · hasta el 29 de noviembre</summary>
        <p className="text-sm text-slate-400">{report.baseline.fixtures} cortes del Laboratorio en principales y experimentales. Recalculados a 100 € ficticios por selección, con los pronósticos y las cuotas archivadas dentro de la última hora. Esta curva va por separado de los nuevos bots.</p>
        <FixedStrategyEquity original={report.baseline.strategies.original?.curve} corrected={report.baseline.strategies.corregida?.curve} />
        <div className="grid gap-2 sm:grid-cols-2">{Object.entries(report.baseline.strategies).map(([key, row]) =>
          <p key={key} className="text-sm">{names[key]} · {row.settled} liquidadas · {money(row.profit_cents)} · ROI {row.roi === null ? "—" : `${(row.roi * 100).toFixed(1)} %`}</p>
        )}</div>
        <details>
          <summary className="cursor-pointer text-sm">Ver selecciones históricas archivadas</summary>
          <DecisionHistory history={report.baseline.history} />
        </details>
      </details>}
      <section className="space-y-3 rounded-lg border border-surface-border bg-card p-4">
        <h2 className="font-semibold">Próximas decisiones registradas</h2>
        <UpcomingStrategyPicks upcoming={report.upcoming ?? []} names={names} />
        <details open>
          <summary className="cursor-pointer text-sm">Próximas ventanas de decisión</summary>
          <ul className="mt-2 space-y-1 text-sm text-slate-400">{report.next_windows.map(row =>
            <li key={row.match_id}><Link className="hover:underline" href={`/matches/${row.match_id}`}>{row.match}</Link>
              {" · "}{row.deadline_passed ? "Plazo cerrado sin corte" : `Ventana desde ${formatMatchDateTime(row.opens)}`}
            </li>)}</ul>
        </details>
      </section>
      <details className="rounded-lg border border-surface-border bg-card p-4">
        <summary className="cursor-pointer font-semibold">Historial de los dos bots</summary>
        <DecisionHistory history={report.history} />
      </details>
    </> : <p className="text-sm text-slate-400">El informe de los dos bots no está disponible en este momento.</p>}
  </main>;
}
