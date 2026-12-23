import type { Pick } from "../types";
import { type TrackRow, trackBadge } from "./Tracker";
import { arrow, fmtOdds, hm, SIDE_TXT, sideText, STATUS_TXT, TIER_TXT, tierCls } from "../lib";
import { teamColor } from "../teams";

export function TeamTag({ t, size = "sm" }: { t: string; size?: "sm" | "lg" }) {
  const c = teamColor(t);
  return (
    <span className={`inline-flex items-center rounded-md font-extrabold tracking-wide ${size === "lg" ? "px-2 py-0.5 text-sm" : "px-1.5 py-0.5 text-[11px]"}`}
      style={{ color: c, backgroundColor: `${c}1f`, boxShadow: `inset 0 0 0 1px ${c}40` }}>{t}</span>
  );
}

export function Matchup({ p }: { p: Pick }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
      <TeamTag t={p.team} /> <span>{p.home ? "vs" : "@"}</span> <TeamTag t={p.opp} />
    </span>
  );
}

/** Tarjeta compacta del pick (clic = panel con gráfica y barra). */
export default function PickRow({ p, n, track, oddsMode, onOpen }: {
  p: Pick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: Pick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const real = p.line_source === "mercado";
  return (
    <button onClick={() => onOpen(p)}
      className="group card flex w-full items-stretch overflow-hidden text-left transition hover:border-sky-500/60 hover:bg-navy-850">
      {n != null && <div className="grid w-10 shrink-0 place-items-center border-r border-navy-700 text-sm font-bold text-slate-500 group-hover:text-sky-300">{n}</div>}
      <div className="flex min-w-0 flex-1 flex-col gap-1.5 px-4 py-3">
        <div className="flex items-center gap-2">
          <Matchup p={p} />
          {p.start_utc && <span className="text-[11px] text-slate-500">{hm(p.start_utc)}</span>}
          {p.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">{STATUS_TXT[p.status] ?? p.status}</span>}
          {p.floor_pick && <span className="text-[11px] text-sky-300" title="Cumple aunque tenga un mal día">🛡 piso</span>}
          {p.casino?.length > 0 && <CasinoBadge p={p} />}
        </div>
        <div className="truncate text-[15px] font-bold text-white">{p.player}</div>
        <div className={`flex items-baseline gap-1.5 text-sm font-bold ${sideText(p.side)}`}>
          <span>{arrow(p.side)}</span><span>{SIDE_TXT[p.side]}</span>
          <span className="text-lg leading-none">{p.line}</span>
          <span className="truncate font-semibold text-slate-300">{p.market_label}</span>
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1 px-4 py-3">
        <div className="text-2xl font-extrabold leading-none text-white">{p.p_model.toFixed(0)}<span className="text-sm text-slate-400">%</span></div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${tierCls(p.tier)}`}>{TIER_TXT[p.tier]}</span>
        <span className="text-[11px] text-slate-500">{real ? fmtOdds(p.odds_dec, oddsMode) : "línea estimada"}</span>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}

export function CasinoBadge({ p }: { p: Pick }) {
  return (
    <span title={p.casino_detail.map((x) => x.label).join("\n")}
      className="rounded bg-orange-500/15 px-1.5 py-0.5 text-[10px] font-extrabold tracking-wide text-orange-300 ring-1 ring-orange-400/40">
      ⚠ RIESGO DE CASINAZO{p.casino.length > 1 ? " ×2" : ""}
    </span>
  );
}
