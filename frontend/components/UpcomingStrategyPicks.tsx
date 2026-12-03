import {ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import type { ShadowReport } from "@/lib/api";
import { formatMatchDateTime } from "@/lib/dates";
import { MARKET_DISPLAY_NAMES } from "@/types";

const reasons: Record<string, string> = {
  no_prediction: "Sin predicción", no_valid_quotes: "Sin cuota verificable",
  no_independent_reference: "Sin referencia independiente", no_eligible_market: "Sin selección elegible",
};

export default function UpcomingStrategyPicks({ upcoming, names }: {
  upcoming: ShadowReport["history"];
  names: Record<string, string>;
}) {
  if (!upcoming.length) return <p className="text-sm text-slate-400">Aún no hay decisiones registradas para próximos partidos.</p>;

  const strategies = Object.entries(names);
  return <div className="overflow-x-auto">
    <ResponsiveTable className="w-full whitespace-nowrap text-left text-sm">
      <thead><tr><th className="pr-3">Partido y corte</th>{strategies.map(([key, name]) =>
        <th className="pr-3" key={key}>{name}</th>)}</tr></thead>
      <tbody>{upcoming.map(row => <tr key={row.match_id} className="border-t border-surface-border">
        <td className="py-2 pr-3">
          <Link className="hover:underline" href={`/matches/${row.match_id}`}>{row.match}</Link>
          {row.kickoff && <div className="text-xs text-slate-400">Inicio {formatMatchDateTime(row.kickoff)}</div>}
          <div className="text-xs text-slate-400">Corte {formatMatchDateTime(row.capture)}</div>
        </td>
        {strategies.map(([key]) => {
          const pick = row.decisions[key];
          const reason = row.decision_reasons[key] ?? "";
          return <td className="pr-3" key={key}>{pick ? <>
            <span>{MARKET_DISPLAY_NAMES[pick.market] ?? pick.market}</span>
            <span className="block text-xs text-slate-400">{pick.price.toFixed(2)} · {pick.bookmaker}</span>
          </> : reasons[reason] ?? "Sin selección"}</td>;
        })}
      </tr>)}</tbody>
    </ResponsiveTable>
  </div>;
}
