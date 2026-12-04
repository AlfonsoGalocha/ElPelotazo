import {ResponsiveRow, ResponsiveTable} from "@/components/ResponsiveTable";
import Link from "next/link";
import {BotSelection} from "./Favorites";
import BotActions from "./BotActions";
import {
  FAMILY_LABELS, STATUS_LABELS, STRATEGY_LABELS, BAND_LABELS, METHOD_LABELS, money, rate, tone, roi, growth,
  botUrl, capitalLabel, type Bot, type Catalog,
} from "../../app/bot-center/dashboard";

const panel = "min-w-0 rounded-xl border border-surface-border bg-card p-4 sm:p-5";
const STATUS_TONE: Record<string, string> = {
  draft: "text-slate-400", active: "text-emerald-400", paused: "text-amber-300", archived: "text-slate-500",
};

export default function ActiveBots({bots,catalog}: {bots: Bot[]; catalog:Catalog}) {
  if (!bots.length) return <section className={panel} role="status">
    Todavía no hay ningún bot creado. Empieza por la pestaña &ldquo;Constructor&rdquo;.
  </section>;
  return <section className={panel + " overflow-x-auto"}>
    <ResponsiveTable mode="cards" primary="0,2,3,4,7" className="w-full min-w-[840px] text-sm">
      <thead className="text-left text-xs uppercase text-slate-400">
        <tr>
          <th className="pb-2 pr-3">Bot</th><th className="pb-2 pr-3">Familia</th><th className="pb-2 pr-3">Estrategia</th>
          <th className="pb-2 pr-3">Capital</th><th className="pb-2 pr-3">Estado</th><th className="pb-2 pr-3">ROI</th>
          <th className="pb-2 pr-3">Crecimiento</th><th className="pb-2">Acciones</th>
        </tr>
      </thead>
      <tbody>
        {bots.map(bot => <ResponsiveRow key={bot.id} className="border-t border-surface-border/60">
          <td className="py-2 pr-3">
            <BotSelection id={bot.id}/><Link className="font-medium text-purple-200 hover:underline" href={botUrl(bot.id)}>{bot.config.name}</Link>
            <div className="text-xs text-slate-400">v{bot.config.version}{bot.config.experimental_group ? ` · ${bot.config.experimental_group}` : ""}</div>
          </td>
          <td className="py-2 pr-3">{FAMILY_LABELS[bot.config.family] ?? bot.config.family}</td>
          <td className="py-2 pr-3">{STRATEGY_LABELS[bot.config.strategy] ?? bot.config.strategy}
            <div className="text-xs text-slate-400">{BAND_LABELS[bot.config.band] ?? bot.config.band} · {capitalLabel(bot.config.capital_method,bot.config.capital_method_params,catalog)}</div>
          </td>
          <td className="py-2 pr-3">{bot.ledger ? money(bot.ledger.equity_cents) : "—"}
            <div className="text-xs text-slate-400">de {money(bot.config.initial_capital_cents)}</div>
          </td>
          <td className={`py-2 pr-3 font-medium ${STATUS_TONE[bot.status] ?? ""}`}>{STATUS_LABELS[bot.status] ?? bot.status}</td>
          <td className={`py-2 pr-3 ${bot.ledger ? tone(roi(bot.ledger)) : ""}`}>{bot.ledger ? rate(roi(bot.ledger)) : "—"}</td>
          <td className={`py-2 pr-3 ${bot.ledger ? tone(growth(bot.ledger)) : ""}`}>{bot.ledger ? rate(growth(bot.ledger)) : "—"}</td>
          <td className="py-2"><BotActions botId={bot.id} status={bot.status}/></td>
        </ResponsiveRow>)}
      </tbody>
    </ResponsiveTable>
  </section>;
}
