import Link from "next/link";
import { getCompetitions, getShadowOperations, getShadowReport } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import { MARKET_DISPLAY_NAMES } from "@/types";
import Operations from "./Operations";

const pct = new Intl.NumberFormat("es-ES", { style: "percent", maximumFractionDigits: 1 });
const euros = new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR" });
const labels: Record<string, string> = {
  original: "Modelo original", corregida: "Calibración corregida", mercado: "Mercado independiente",
  mixta_80_20: "Mezcla 80/20", mixta_65_35: "Mezcla 65/35", mixta_50_50: "Mezcla 50/50",
  mixta_35_65: "Mezcla 35/65", mixta_20_80: "Mezcla 20/80",
};
const outcomes: Record<string, string> = {
  won: "Acierto", lost: "Fallo", void: "Anulada", pending: "Pendiente", unverified: "Sin verificar",
};
const passes: Record<string, string> = { no_prediction: "Sin pronóstico", no_valid_quotes: "Sin cuota verificable",
  no_independent_reference: "Sin referencia independiente", no_eligible_market: "Ningún mercado cumple los filtros" };
const SHORT: Record<string, string> = {
  original: "Original", corregida: "Corregida", mixta_80_20: "80/20", mixta_65_35: "65/35", mixta_50_50: "50/50",
  mixta_35_65: "35/65", mixta_20_80: "20/80", mercado: "Mercado",
};
const ORDER = ["original", "corregida", "mixta_80_20", "mixta_65_35", "mixta_50_50", "mixta_35_65", "mixta_20_80", "mercado"];
const OUTCOME_CLASS: Record<string, string> = {
  won: "text-emerald-400", lost: "text-red-400", void: "text-slate-400", pending: "text-slate-300", unverified: "text-amber-300",
};
const OUTCOME_MARK: Record<string, string> = { won: "✓", lost: "✗", void: "∅", pending: "…", unverified: "?" };
const rate = (n: number | null) => n === null ? "—" : pct.format(n);
const num = (n: number | null) => n === null ? "—" : n.toFixed(3);
const money = (n: number) => euros.format(n / 100);
const gap = (n: number | null | undefined) => n == null ? "—" : `${n > 0 ? "+" : ""}${(n * 100).toFixed(1)} pp`;

export default async function StrategiesPage({ searchParams }: { searchParams: { band?: string; competition?: string; cohort?: string; scope?: string; market?: string; strategy?: string; date_from?: string; date_to?: string } }) {
  const [report, operations, competitions, experimentalOperations] = await Promise.all([
    getShadowReport(searchParams.band, searchParams.competition, {
      scope: searchParams.scope, market: searchParams.market, strategy: searchParams.strategy, cohort: searchParams.cohort,
      date_from: searchParams.date_from, date_to: searchParams.date_to,
    }).catch(() => null),
    getShadowOperations(searchParams.scope === "experimental" ? "experimental" : "primary").catch(() => null),
    getCompetitions().catch(() => []),
    searchParams.scope === "all" ? getShadowOperations("experimental").catch(() => null) : null,
  ]);
  const filtersForBand = (band: string) => new URLSearchParams(
    Object.entries({ ...searchParams, band }).filter((entry): entry is [string, string] => Boolean(entry[1])),
  ).toString();
  return (
    <main className="space-y-5">
      <Link href="/model" className="text-sm text-accent">Volver a Rendimiento del modelo</Link>
      <h1 className="text-2xl font-bold">Laboratorio de estrategias</h1>
      <div className="text-sm text-slate-400">
        <p>Simulación prospectiva · En evaluación · 10 € virtuales por selección.</p>
        <p>La estrategia activa de la app funciona por separado.</p>
        <p><Link className="text-accent underline" href="/model#acierto">Ver la jornada anterior y la simulación retrospectiva de 10 €</Link></p>
      </div>
      {operations ? <Operations report={operations} title={searchParams.scope === "experimental" ? "Experimentales" : "Principales"} /> : <p className="text-sm text-slate-400">Estado operativo temporalmente no disponible.</p>}
      {experimentalOperations && <Operations report={experimentalOperations} title="Experimentales" />}
      {!report ? <p>No se pudo consultar la comparación.</p> : (
        <>
          <form action="/opportunity-performance/strategies" className="flex flex-wrap items-center gap-2 text-sm">
            <input type="hidden" name="band" value={report.band} />
            <label>Ámbito <select name="scope" defaultValue={searchParams.scope ?? "primary"} className="rounded border border-surface-border bg-card p-1">
              <option value="primary">Principales</option>
              <option value="experimental">Experimentales</option>
              <option value="all">Todas</option>
            </select></label>
            <label>Evaluación <select name="cohort" defaultValue={searchParams.cohort ?? "all"} className="rounded border border-surface-border bg-card p-1">
              <option value="all">Todo el histórico</option>
              <option value="baseline">Referencia hasta el 29 de noviembre</option>
              <option value="prospective">Prospectiva desde el 30 de noviembre</option>
            </select></label>
            <label htmlFor="competition">Competición</label>
            <select id="competition" name="competition" defaultValue={searchParams.competition ?? ""} className="rounded border border-surface-border bg-card p-1">
              <option value="">Todas</option>
              <option value="continental_champions">Champions UEFA y AFC Elite</option>
              {competitions.filter(c => c.competition_scope === "primary" || c.competition_scope === "experimental")
                .map(c => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
            <label>Mercado <select name="market" defaultValue={searchParams.market ?? ""} className="rounded border border-surface-border bg-card p-1">
              <option value="">Todos</option>
              {Object.entries(MARKET_DISPLAY_NAMES).filter(([key]) => !key.startsWith("cards_"))
                .map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select></label>
            <label>Estrategia <select name="strategy" defaultValue={searchParams.strategy ?? ""} className="rounded border border-surface-border bg-card p-1">
              <option value="">Todas</option>
              {Object.entries(labels).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select></label>
            <label>Desde <input type="date" name="date_from" defaultValue={searchParams.date_from} className="bg-card" /></label>
            <label>Hasta <input type="date" name="date_to" defaultValue={searchParams.date_to} className="bg-card" /></label>
            <button type="submit" className="rounded border border-surface-border px-2 py-1">Aplicar</button>
          </form>
          {searchParams.cohort === "baseline" && <p className="text-sm text-slate-400">
            Cortes anteriores al 30 de noviembre a las 00:00, hora de Madrid. Las liquidaciones tardías se incorporan a esta misma cohorte.
          </p>}
          {searchParams.cohort === "prospective" && <p className="text-sm text-slate-400">
            Cortes desde el 30 de noviembre a las 00:00, hora de Madrid.
          </p>}
          <nav aria-label="Rango de cuotas experimental" className="flex flex-wrap gap-2">
            {Object.keys(report.bands).map(band => (
              <Link key={band} href={`?${filtersForBand(band)}`}
                aria-current={report.band === band ? "page" : undefined}
                className={`rounded border px-3 py-1 text-sm ${report.band === band ? "border-accent text-accent" : "border-surface-border text-slate-300"}`}>
                {band === "principal" ? "Principal · 1,35–1,90" : band.replaceAll(".", ",").replace("-", "–")}
              </Link>
            ))}
          </nav>
          <p className="text-sm text-slate-400">
            {report.fixtures ? `${report.fixtures} partidos con corte prepartido registrado.` : "El primer corte aparecerá en la hora previa al inicio de un partido cubierto."}
          </p>
          <section className="overflow-x-auto rounded-lg border border-surface-border bg-card p-4">
            <h2 className="font-semibold">Resultados a cuota ejecutable</h2>
            <table className="mt-2 w-full whitespace-nowrap text-left text-sm">
              <thead><tr>{["Estrategia", "Selecciones", "Liquidadas", "A/F", "Acierto", "Neto", "ROI", "Caída máx.", "Cuota media", "Prob. media", "EV medio"].map(x => <th className="pr-3 py-2" key={x}>{x}</th>)}</tr></thead>
              <tbody>{Object.entries(report.strategies).map(([name, row]) => (
                <tr key={name} className="border-t border-surface-border">
                  {[labels[name], row.selections, row.settled, `${row.wins}/${row.losses}`, rate(row.accuracy), row.settled ? money(row.profit_cents) : "—",
                    rate(row.roi), row.settled ? money(row.drawdown_cents) : "—", num(row.mean_odds), rate(row.mean_probability), rate(row.mean_ev)]
                    .map((value, i) => <td className="pr-3 py-2" key={i}>{value}</td>)}
                </tr>
              ))}</tbody>
            </table>
          </section>
          <section className="rounded-lg border border-surface-border bg-card p-4">
            <h2 className="font-semibold">Calidad probabilística en mercados comunes</h2>
            <p className="text-sm text-slate-400">Mismas observaciones para las ocho estrategias. Este universo es independiente del rango experimental seleccionado.</p>
            <table className="mt-2 w-full text-left text-sm">
              <thead><tr><th>Estrategia</th><th>Mercados</th><th>Brier</th><th>Log Loss</th></tr></thead>
              <tbody>{Object.entries(report.strategies).map(([name, { common_quality: q }]) => (
                <tr key={name} className="border-t border-surface-border">
                  <td className="py-2">{labels[name]}</td><td>{q.n}</td><td>{num(q.brier)}{q.brier_interval && ` [${q.brier_interval.map(num).join("–")}]`}</td><td>{num(q.log_loss)}</td>
                </tr>
              ))}</tbody>
            </table>
          </section>
          {Object.entries(report.strategies).map(([name, row]) => (row.selections > 0 || Object.keys(row.by_league).length > 0) && (
            <details key={name} className="rounded-lg border border-surface-border p-3">
              <summary className="cursor-pointer">{labels[name]} · Evolución y desgloses</summary>
              <p className="mt-2 text-sm">Cobertura · {rate(row.coverage ?? null)} · Probabilidad estimada menos acierto observado · {gap(row.calibration_gap)}</p>
              {searchParams.scope === "all" && row.by_scope && <ul className="mt-2 text-sm">
                {Object.entries(row.by_scope).map(([group, summary]) => <li key={group}>
                  {group === "primary" ? "Principales" : "Experimentales"} · {summary.selections} selecciones · {rate(summary.roi)} ROI
                </li>)}
              </ul>}
              {row.roi_interval && <p className="mt-2 text-sm">Intervalo descriptivo de ROI por bloques de fecha · {row.roi_interval.map(rate).join(" a ")}</p>}
              <div className="mt-3 overflow-x-auto">
                <h3 className="text-sm font-semibold">Sus selecciones</h3>
                <table className="mt-1 w-full whitespace-nowrap text-left text-sm">
                  <thead className="text-xs text-slate-400"><tr>
                    {["Partido", "Corte", "Mercado", "Prob.", "Cuota", "Casa", "Resultado"].map(h => <th key={h} className="py-1 pr-3">{h}</th>)}
                  </tr></thead>
                  <tbody>
                    {report.history.filter(f => f.decisions[name]).map(f => {
                      const pick = f.decisions[name]!;
                      return (
                        <tr key={f.match_id} className="border-t border-surface-border">
                          <td className="py-1 pr-3"><Link href={`/matches/${f.match_id}`} className="hover:underline">{f.match}</Link></td>
                          <td className="py-1 pr-3 text-slate-400">{formatMatchDateTime(f.capture)}</td>
                          <td className="py-1 pr-3">{MARKET_DISPLAY_NAMES[pick.market] ?? pick.market}</td>
                          <td className="py-1 pr-3">{rate(pick.probability)}</td>
                          <td className="py-1 pr-3">{pick.price.toFixed(2)}</td>
                          <td className="py-1 pr-3 text-slate-400">{pick.bookmaker}</td>
                          <td className={`py-1 pr-3 ${OUTCOME_CLASS[pick.outcome] ?? ""}`}>{outcomes[pick.outcome] ?? pick.outcome}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 grid gap-4 md:grid-cols-2">
                <div>
                  <h3 className="text-sm font-semibold">Beneficio acumulado</h3>
                  <ol className="max-h-56 overflow-auto text-sm text-slate-300">
                    {row.curve.map((point) => <li key={point.at}>{formatMatchDateTime(point.at)} · {money(point.profit_cents)}</li>)}
                  </ol>
                </div>
                <div className="md:col-span-2 overflow-x-auto">
                  <h3 className="text-sm font-semibold">Por competición</h3>
                  <table className="w-full whitespace-nowrap text-left text-xs">
                    <thead><tr>{["Liga", "Partidos", "Selecciones", "A/F", "Cuota", "Beneficio", "ROI", "Caída máx.", "Brier", "Log Loss", "Cobertura", "Prob. − acierto"].map(title =>
                      <th className="pr-2 py-1" key={title}>{title}</th>)}</tr></thead>
                    <tbody>{Object.entries(row.by_league).map(([code, stats]) => <tr key={code}>
                      <td>{competitions.find(c => c.code === code)?.name ?? code}</td>
                      <td>{stats.fixtures ?? "—"}</td><td>{stats.selections}</td><td>{stats.wins}/{stats.losses}</td>
                      <td>{num(stats.mean_odds)}</td><td>{money(stats.profit_cents)}</td><td>{rate(stats.roi)}</td>
                      <td>{stats.settled ? money(stats.drawdown_cents) : "—"}</td>
                      <td>{num(stats.common_quality?.brier ?? null)}</td><td>{num(stats.common_quality?.log_loss ?? null)}</td>
                      <td>{rate(stats.coverage ?? null)}</td><td>{gap(stats.calibration_gap)}</td>
                    </tr>)}</tbody>
                  </table>
                </div>
                {([["Por mercado", row.by_market], ["Por cuota", row.by_odds]] as const).map(([title, groups]) => (
                  <div key={title}>
                    <h3 className="text-sm font-semibold">{title}</h3>
                    <ul className="text-sm text-slate-300">
                      {Object.entries(groups).map(([key, stats]) => (
                        <li key={key}>{MARKET_DISPLAY_NAMES[key] ?? key} · {stats.settled} liquidadas · {money(stats.profit_cents)} · ROI {rate(stats.roi)} · Prob. − acierto {gap(stats.calibration_gap)}</li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </details>
          ))}
          <section className="overflow-x-auto rounded-lg border border-surface-border bg-card p-4">
            <h2 className="font-semibold">Qué eligió cada estrategia, partido a partido</h2>
            <p className="text-sm text-slate-400">
              Cada celda es la selección de esa estrategia en el corte prepartido: mercado, cuota y resultado
              (✓ acierto · ✗ fallo · … pendiente · ? sin verificar). Pasa el ratón para ver probabilidad y casa;
              «—» significa que no eligió nada (el motivo aparece al pasar el ratón).
            </p>
            <table className="mt-2 w-full whitespace-nowrap text-left text-xs">
              <thead className="text-slate-400"><tr>
                <th className="sticky left-0 bg-card py-2 pr-3">Partido</th>
                {ORDER.filter(k => k in (report.history[0]?.decisions ?? labels)).map(k => <th key={k} className="py-2 pr-3">{SHORT[k] ?? labels[k]}</th>)}
              </tr></thead>
              <tbody>
                {report.history.map(fixture => (
                  <tr key={fixture.match_id} className="border-t border-surface-border align-top">
                    <td className="sticky left-0 bg-card py-1.5 pr-3">
                      <Link href={`/matches/${fixture.match_id}`} className="text-sm text-slate-200 hover:underline">{fixture.match}</Link>
                      <div className="text-slate-500">{formatMatchDateTime(fixture.capture)}</div>
                    </td>
                    {ORDER.filter(k => k in fixture.decisions).map(k => {
                      const pick = fixture.decisions[k];
                      if (!pick) {
                        const reason = fixture.decision_reasons?.[k];
                        return <td key={k} className="py-1.5 pr-3 text-slate-600" title={reason ? passes[reason] ?? reason : "Sin selección"}>—</td>;
                      }
                      return (
                        <td key={k} className="py-1.5 pr-3" title={`${labels[k]} · ${rate(pick.probability)} · ${pick.bookmaker} · ${outcomes[pick.outcome] ?? pick.outcome}`}>
                          <span className="text-slate-200">{MARKET_DISPLAY_NAMES[pick.market] ?? pick.market}</span>
                          <span className="block text-slate-400">{pick.price.toFixed(2)} <span className={OUTCOME_CLASS[pick.outcome] ?? ""}>{OUTCOME_MARK[pick.outcome] ?? ""}</span></span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </main>
  );
}
