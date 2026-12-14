import {CONTINENTAL_CUP_CODES} from "@/lib/clubCompetitions";
import PrematchStatus from "@/components/PrematchStatus";
import PrematchRefresh from "@/components/PrematchRefresh";
import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import type {ShadowOperations, ShadowReport} from "@/lib/api";
import {formatMatchDateTime} from "@/lib/dates";
import {MARKET_DISPLAY_NAMES} from "@/types";
import {chip, idle, labels, money, number, panel, rate, short, url, type Search} from "./dashboard";

const reasons: Record<string, string> = {
  no_prediction: "Sin predicción en el corte", no_valid_quotes: "Sin cuota verificable en el corte",
  no_independent_reference: "Sin referencia independiente", no_eligible_market: "Sin selección elegible",
  selected: "Selección excluida por el filtro",
};
const sources: Record<string, string> = {
  original: "Usa la probabilidad del modelo original.",
  corregida: "Usa la probabilidad corregida disponible en ese corte.",
  mercado: "Usa la referencia independiente de mercado, sin margen.",
};

export default function NextMatches({operations, captured, names, search, recentPeriod}: {
  operations: (ShadowOperations | null)[]; captured: ShadowReport["history"];
  names: Record<string, string>; search: Search; recentPeriod: boolean;
}) {
  const now = Date.now();
  const belongs = (league: string) => !search.competition || (search.competition === "continental_champions"
    ? CONTINENTAL_CUP_CODES.includes(league) : search.competition === league);
  const scopeRows = operations.flatMap(report => report?.upcoming ?? []).filter(row =>
    belongs(row.league) && Date.parse(row.kickoff) > now &&
    (!search.date_from || row.kickoff.slice(0, 10) >= search.date_from) &&
    (!search.date_to || row.kickoff.slice(0, 10) <= search.date_to));
  type Row = {id: number; match: string; kickoff: string; league: string; opens?: string; cut?: ShadowReport["history"][number]};
  const rows = new Map<number, Row>(scopeRows.map(row => [row.match_id, {
    id: row.match_id, match: row.match, kickoff: row.kickoff, league: row.league, opens: row.window_opens,
  }]));
  for (const row of captured) {
    if (!row.kickoff || Date.parse(row.kickoff) <= now) continue;
    rows.set(row.match_id, {id: row.match_id, match: row.match, kickoff: row.kickoff, league: row.league ?? "",
      opens: rows.get(row.match_id)?.opens, cut: row});
  }
  const matches = [...rows.values()].sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff) || a.id - b.id);
  // Boton "Ver proximos partidos de esta estrategia" (box de una
  // estrategia en Resultados): pide real del usuario que esa vista salga
  // filtrada a UNA sola estrategia, no a la comparativa de las 8 -- esa
  // comparativa sigue intacta cuando se llega aqui por la pestaña
  // superior "Proximos partidos" o los accesos rapidos, que nunca mandan
  // `strategy_only`.
  const single = search.strategy_only === "1" && !!search.focus && Object.hasOwn(labels, search.focus);
  const columns = single ? [search.focus!] : Object.keys(labels);
  const size = 10;
  const pages = Math.max(1, Math.ceil(matches.length / size));
  const page = Math.min(pages, Math.max(1, Number.parseInt(search.upcoming_page ?? "1", 10) || 1));
  return <section className={panel} aria-labelledby="next-lab-matches">
    {matches.some(row => !row.cut || row.cut.provisional) && <PrematchRefresh/>}
    <h3 id="next-lab-matches" className="font-semibold">
      {single ? `Próximos partidos · ${labels[columns[0]]}` : "Decisiones prepartido por estrategia"}
    </h3>
    <p className="my-2 text-sm text-slate-400">Las selecciones provisionales se actualizan hasta su confirmación. Horas de Madrid.</p>
    {matches.length ? <>
      <div className="max-h-[520px] overflow-auto rounded-lg border border-surface-border" tabIndex={0} role="region" aria-label="Calendario de decisiones">
        <ResponsiveTable className={`w-full text-left text-xs ${single ? "min-w-[520px]" : "min-w-[1100px]"}`}>
          <thead className="sticky top-0 z-10 bg-surface-raised"><tr>
            <th scope="col" className="min-w-[220px] px-3 py-2">Partido y ventana</th>
            {columns.map(key => <th scope="col" key={key} title={labels[key]} className="min-w-24 px-2 py-2">{single ? labels[key] : short[Object.keys(labels).indexOf(key)]}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-surface-border">{matches.slice((page - 1) * size, page * size).map(row => <tr key={row.id} className="align-top">
            <th scope="row" className="px-3 py-2 font-normal">
              <Link href={`/matches/${row.id}`} prefetch={false} className="font-medium hover:text-accent">{row.match}</Link>
              <div className="text-slate-400">{names[row.league] ?? row.league}</div>
              <div>Inicio {formatMatchDateTime(row.kickoff)}</div>{row.opens && <div>Abre {formatMatchDateTime(row.opens)}</div>}
              {row.cut && <div className="text-slate-400">{row.cut.provisional ? "Evaluación" : "Corte"} {formatMatchDateTime(row.cut.capture)}</div>}
            </th>
            {row.cut ? columns.map(key => {
              const pick = row.cut?.decisions[key];
              if (!pick) return <td key={key} className="px-2 py-2 text-slate-400">{reasons[row.cut?.decision_reasons[key] ?? ""] ?? "Sin selección"}</td>;
              const mix = key.split("_").slice(1);
              return <td key={key} className="px-2 py-2">
                <details>
                  <summary className="cursor-pointer font-medium">
                    {MARKET_DISPLAY_NAMES[pick.market] ?? pick.market} · {number(pick.price, 2)} <PrematchStatus provisional={!!row.cut?.provisional}/>
                  </summary>
                  <div className="mt-2 space-y-1 text-slate-300">
                    <p>{pick.bookmaker} · Prob. {rate(pick.probability)} · EV {rate(pick.ev)}</p>
                    {pick.capital_stake_cents != null && <p>{(pick.capital_stake_estimated ?? row.cut?.provisional) ? "Importe estimado" : "Importe asignado"} {money(pick.capital_stake_cents)}</p>}
                    <p>{sources[key] ?? `Mezcla ${mix[0]} % modelo original y ${mix[1]} % referencia de mercado.`}</p>
                    <p>Cumplió la probabilidad mínima y el rango de cuota, con EV positivo. Obtuvo la mejor puntuación entre las opciones elegibles.</p>
                    {pick.score != null && <p>Puntuación registrada {number(pick.score)}</p>}
                  </div>
                </details>
              </td>;
            }) : <td colSpan={columns.length} className="px-2 py-2 text-amber-300">{row.opens && Date.parse(row.opens) <= now ? "Ventana abierta · en evaluación" : "Ventana por abrir"}</td>}
          </tr>)}</tbody>
        </ResponsiveTable>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
        <p>Mostrando {(page - 1) * size + 1}–{Math.min(page * size, matches.length)} de {matches.length} partidos.</p>
        <nav className="flex items-center gap-2" aria-label="Paginación de próximos partidos">
          {page > 1 && <Link className={`${chip} ${idle}`} href={url({...search, upcoming_page: String(page - 1)})} prefetch={false}>Anterior</Link>}
          <span>Página {page} de {pages}</span>
          {page < pages && <Link className={`${chip} ${idle}`} href={url({...search, upcoming_page: String(page + 1)})} prefetch={false}>Siguiente</Link>}
        </nav>
      </div>
    </> : <p className="text-sm text-slate-400">{recentPeriod ? "El periodo seleccionado no contiene próximos partidos con corte. Usa Toda la temporada para ver el calendario de próximas ventanas." :
      operations.some(Boolean) ? "No hay próximos partidos disponibles para este filtro." : "El calendario de capturas no está disponible en este momento."}</p>}
  </section>;
}
