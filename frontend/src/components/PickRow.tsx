import type { ParlayPick, Pick } from "../types";
import { type TrackRow, trackBadge } from "./Tracker";
import { arrow, fmtOdds, hm, SIDE_TXT, sideText, STATUS_TXT, TIER_TXT, tierCls, valueTxt } from "../lib";
import { teamColor } from "../teams";

export function TeamTag({ t, size = "sm" }: { t: string; size?: "sm" | "lg" }) {
  const c = teamColor(t);
  return (
    <span className={`inline-flex items-center rounded-md font-extrabold tracking-wide ${size === "lg" ? "px-2 py-0.5 text-sm" : "px-1.5 py-0.5 text-[11px]"}`}
      style={{ color: c, backgroundColor: `${c}1f`, boxShadow: `inset 0 0 0 1px ${c}40` }}>{t}</span>
  );
}

export function Matchup({ team, opp, home }: { team: string; opp: string; home: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
      <TeamTag t={team} /> <span>{home ? "vs" : "@"}</span> <TeamTag t={opp} />
    </span>
  );
}

/** Tarjeta compacta para Derechas (lenguaje claro, sin jerga técnica). */
export default function PickRow({ p, n, track, oddsMode, onOpen }: {
  p: Pick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: Pick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const real = p.line_source === "mercado";
  const topRisk = p.risks?.[0];
  const price = real ? valueTxt(p.ev) : null;
  return (
    <button onClick={() => onOpen(p)}
      className="group card flex w-full items-stretch overflow-hidden text-left transition hover:border-sky-500/60 hover:bg-navy-850">
      {n != null && <div className="grid w-10 shrink-0 place-items-center border-r border-navy-700 text-sm font-bold text-slate-500 group-hover:text-sky-300">{n}</div>}
      <div className="flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          {p.start_utc && <span className="text-[11px] text-slate-500">{hm(p.start_utc)}</span>}
          {p.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">{STATUS_TXT[p.status] ?? p.status}</span>}
          {p.floor_pick && <span className="rounded bg-sky-400/10 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">🛡 Piso seguro</span>}
          {p.altitude && <span className="text-[10px] text-slate-400" title={`Visita en altura (${p.altitude_venue})`}>⛰ altura</span>}
        </div>
        <div className="truncate text-[15px] font-bold text-white">{p.player}</div>
        <div className={`flex flex-wrap items-baseline gap-1.5 text-sm font-bold ${sideText(p.side)}`}>
          <span>{arrow(p.side)}</span><span>{SIDE_TXT[p.side]}</span>
          <span className="text-lg leading-none">{p.line}</span>
          <span className="truncate font-semibold text-slate-300">{p.market_label}</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
          <span>Prom. últimos 10: <b className="text-slate-200">{p.l10 ?? "—"}</b></span>
          <span>· Cumplió <b className="text-slate-300">{p.hit_l10}</b></span>
          {price ? <span className={`font-semibold ${price.c}`}>· {price.t}</span> : <span className="text-slate-500">· Línea estimada</span>}
          {topRisk && p.risk !== "BAJO" && <span className="max-w-[260px] truncate text-amber-200/80" title={topRisk.label}>· ! {topRisk.label}</span>}
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1 px-4 py-3">
        <div className="text-2xl font-extrabold leading-none text-white">{p.p_model.toFixed(0)}<span className="text-sm text-slate-400">%</span></div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${tierCls(p.tier)}`}>{TIER_TXT[p.tier]}</span>
        <div className="text-right font-mono text-[11px] text-slate-300">
          {real ? fmtOdds(p.odds_dec, oddsMode) : "estimada"}
        </div>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}

/** Tarjeta compacta para Líneas bajas (Parlays desde 1.30 decimal, solo estadísticas ajustables). */
export function ParlayPickRow({ p, n, track, oddsMode, onOpen }: {
  p: ParlayPick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: ParlayPick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const scoreTone = p.parlay_score >= 80 ? "bg-emerald-400/20 text-emerald-200 ring-1 ring-emerald-400/40"
    : p.parlay_score >= 68 ? "bg-sky-400/15 text-sky-200 ring-1 ring-sky-400/30"
    : "bg-navy-800 text-slate-300";
  const goodPay = p.prob_edge_pts >= 0;
  return (
    <button onClick={() => onOpen(p)}
      className="group card flex w-full items-stretch overflow-hidden text-left transition hover:border-emerald-500/60 hover:bg-navy-850">
      {n != null && <div className="grid w-10 shrink-0 place-items-center border-r border-navy-700 text-sm font-bold text-slate-500 group-hover:text-emerald-300">{n}</div>}
      <div className="flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${scoreTone}`}>🛡 Seguridad {p.parlay_score.toFixed(0)}/100</span>
          <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${p.is_real_alt ? "bg-emerald-400/10 text-emerald-300" : "bg-navy-800 text-slate-400"}`}>
            {p.is_real_alt ? "Línea real de casa" : "Línea sugerida"}
          </span>
          {p.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">{STATUS_TXT[p.status] ?? p.status}</span>}
        </div>
        <div className="truncate text-[15px] font-bold text-white">{p.player}</div>
        <div className="flex flex-wrap items-baseline gap-1.5 text-sm font-bold text-emerald-300">
          <span>▲</span><span>Más de</span>
          <span className="text-lg leading-none">{p.line}</span>
          <span className="font-semibold text-slate-300">{p.market_label}</span>
          <span className="text-[11px] font-normal text-slate-500">(línea normal {p.std_line})</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
          <span>Cumplió <b className="text-slate-200">{p.hit_l5}</b> (últimos 5)</span>
          <span>· <b className="text-slate-200">{p.hit_l10}</b> (últimos 10)</span>
          <span>· <b className="text-slate-300">{p.hit_season}</b> (temporada)</span>
        </div>
        {p.top_risk && (
          <div className="truncate text-[11px] text-amber-200/80" title={p.top_risk}>
            ! Riesgo principal: {p.top_risk}
          </div>
        )}
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1 px-4 py-3">
        <div className="text-2xl font-extrabold leading-none text-white">{p.p_model.toFixed(0)}<span className="text-sm text-slate-400">%</span></div>
        <div className="font-mono text-xs font-bold text-emerald-300">{fmtOdds(p.odds_dec, oddsMode)}</div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${goodPay ? "bg-emerald-400/15 text-emerald-200" : "bg-amber-400/15 text-amber-200"}`}>
          {goodPay ? "Compensa el riesgo" : "Paga justo/bajo"}
        </span>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}
