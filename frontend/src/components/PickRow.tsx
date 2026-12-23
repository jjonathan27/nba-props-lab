import type { ParlayPick, Pick } from "../types";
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

export function Matchup({ team, opp, home }: { team: string; opp: string; home: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
      <TeamTag t={team} /> <span>{home ? "vs" : "@"}</span> <TeamTag t={opp} />
    </span>
  );
}

/** Tarjeta compacta para Derechas (alto valor / línea estándar). */
export default function PickRow({ p, n, track, oddsMode, onOpen }: {
  p: Pick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: Pick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const real = p.line_source === "mercado";
  const topRisk = p.risks?.[0];
  return (
    <button onClick={() => onOpen(p)}
      className="group card flex w-full items-stretch overflow-hidden text-left transition hover:border-sky-500/60 hover:bg-navy-850">
      {n != null && <div className="grid w-10 shrink-0 place-items-center border-r border-navy-700 text-sm font-bold text-slate-500 group-hover:text-sky-300">{n}</div>}
      <div className="flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          {p.start_utc && <span className="text-[11px] text-slate-500">{hm(p.start_utc)}</span>}
          {p.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">{STATUS_TXT[p.status] ?? p.status}</span>}
          {p.floor_pick && <span className="rounded bg-sky-400/10 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">🛡 Piso</span>}
          {p.pm_ref && <span className="rounded bg-indigo-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-200">{p.pm_ref.source} {(100 * p.pm_ref.p_over).toFixed(0)}%</span>}
          {p.altitude && <span className="text-[10px] text-slate-400" title={`Visita en altitud (${p.altitude_venue})`}>⛰ altitud</span>}
        </div>
        <div className="truncate text-[15px] font-bold text-white">{p.player}</div>
        <div className={`flex flex-wrap items-baseline gap-1.5 text-sm font-bold ${sideText(p.side)}`}>
          <span>{arrow(p.side)}</span><span>{SIDE_TXT[p.side]}</span>
          <span className="text-lg leading-none">{p.line}</span>
          <span className="truncate font-semibold text-slate-300">{p.market_label}</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
          <span>Proy <b className="text-slate-200">{p.proj.toFixed(1)}</b></span>
          <span>· P20 <b className="text-slate-300">{p.sim_p20.toFixed(1)}</b></span>
          <span>· L10 <b className="text-slate-300">{p.hit_l10}</b></span>
          {real && <span className={p.ev >= 2 ? "text-emerald-300 font-semibold" : p.ev < -2 ? "text-amber-300" : "text-slate-400"}>· {p.ev >= 0 ? "+" : ""}{p.ev.toFixed(1)}% EV</span>}
          {!real && <span className="text-slate-500">· {p.edge >= 0 ? "+" : ""}{p.edge.toFixed(1)} vs línea</span>}
          {topRisk && p.risk !== "BAJO" && <span className="truncate text-amber-200/80 max-w-[260px]" title={topRisk.label}>· ! {topRisk.label}</span>}
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1 px-4 py-3">
        <div className="text-2xl font-extrabold leading-none text-white">{p.p_model.toFixed(0)}<span className="text-sm text-slate-400">%</span></div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${tierCls(p.tier)}`}>{TIER_TXT[p.tier]}</span>
        <div className="text-right text-[11px] leading-tight text-slate-400">
          <div className="font-mono text-slate-200">{real ? fmtOdds(p.odds_dec, oddsMode) : "est. " + fmtOdds(p.odds_dec, oddsMode)}</div>
          <div className="text-[10px] text-slate-500">justo {fmtOdds(p.fair_odds_dec, oddsMode)}</div>
        </div>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}

/** Tarjeta compacta para Líneas bajas (Parlays desde 1.30 decimal). */
export function ParlayPickRow({ p, n, track, oddsMode, onOpen }: {
  p: ParlayPick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: ParlayPick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const scoreTone = p.parlay_score >= 80 ? "bg-emerald-400/20 text-emerald-200 ring-1 ring-emerald-400/40"
    : p.parlay_score >= 68 ? "bg-sky-400/15 text-sky-200 ring-1 ring-sky-400/30"
    : "bg-navy-800 text-slate-300";
  return (
    <button onClick={() => onOpen(p)}
      className="group card flex w-full items-stretch overflow-hidden text-left transition hover:border-emerald-500/60 hover:bg-navy-850">
      {n != null && <div className="grid w-10 shrink-0 place-items-center border-r border-navy-700 text-sm font-bold text-slate-500 group-hover:text-emerald-300">{n}</div>}
      <div className="flex min-w-0 flex-1 flex-col gap-1 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${scoreTone}`}>🛡 Seguridad {p.parlay_score.toFixed(0)}</span>
          <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${p.is_real_alt ? "bg-emerald-400/10 text-emerald-300" : "bg-navy-800 text-slate-400"}`}>
            {p.is_real_alt ? "Alterna real" : "Escalón .5"}
          </span>
          {p.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">{STATUS_TXT[p.status] ?? p.status}</span>}
        </div>
        <div className="truncate text-[15px] font-bold text-white">{p.player}</div>
        <div className="flex flex-wrap items-baseline gap-1.5 text-sm font-bold text-emerald-300">
          <span>▲</span><span>Más de</span>
          <span className="text-lg leading-none">{p.line}</span>
          <span className="font-semibold text-slate-300">{p.market_label}</span>
          <span className="text-[11px] font-normal text-slate-500">(std {p.std_line})</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
          <span>Piso P20 <b className="text-slate-200">{p.sim_p20.toFixed(1)}</b></span>
          <span>· Emp P20 <b className="text-slate-300">{p.emp_p20.toFixed(1)}</b></span>
          <span>· L5 <b className="text-slate-300">{p.hit_l5}</b></span>
          <span>· L10 <b className="text-slate-300">{p.hit_l10}</b></span>
          <span>· Temp <b className="text-slate-300">{p.hit_season}</b></span>
        </div>
        {p.top_risk && (
          <div className="truncate text-[11px] text-amber-200/80" title={p.top_risk}>
            ! Riesgo mayor: {p.top_risk}
          </div>
        )}
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1 px-4 py-3">
        <div className="font-mono text-lg font-extrabold text-emerald-300">{fmtOdds(p.odds_dec, oddsMode)}</div>
        <div className="text-right text-[11px] leading-tight">
          <div className="font-bold text-white">Real {p.p_model.toFixed(0)}% <span className="font-normal text-slate-400">vs {p.implied.toFixed(0)}%</span></div>
          <div className={`text-[10px] font-semibold ${p.prob_edge_pts >= 0 ? "text-emerald-300" : "text-amber-300"}`}>
            {p.prob_edge_pts >= 0 ? "+" : ""}{p.prob_edge_pts.toFixed(1)} pts {p.prob_edge_pts >= 0 ? "a favor" : "vs impl."}
          </div>
        </div>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}
