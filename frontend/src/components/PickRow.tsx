import type { ParlayPick, Pick } from "../types";
import { type TrackRow, trackBadge } from "./Tracker";
import { arrow, fmtOdds, hm, SIDE_TXT, sideText, STATUS_TXT, TIER_TXT, tierCls, valueTxt } from "../lib";
import { teamColor } from "../teams";

export function TeamTag({ t, size = "sm" }: { t: string; size?: "sm" | "lg" }) {
  const c = teamColor(t);
  return (
    <span className={`inline-flex items-center rounded-md font-extrabold tracking-wide ${size === "lg" ? "px-2 py-0.5 text-sm" : "px-1.5 py-0.5 text-[10px]"}`}
      style={{ color: c, backgroundColor: `${c}1c`, boxShadow: `inset 0 0 0 1px ${c}38` }}>{t}</span>
  );
}

export function Matchup({ team, opp, home }: { team: string; opp: string; home: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
      <TeamTag t={team} /> <span className="text-slate-600">{home ? "vs" : "@"}</span> <TeamTag t={opp} />
    </span>
  );
}

/** Tarjeta limpia y espaciosa para Derechas (sin alertas ruidosas abajo). */
export default function PickRow({ p, n, track, oddsMode, onOpen }: {
  p: Pick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: Pick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const real = p.line_source === "mercado";
  const topRisk = p.risks?.[0];
  const price = real ? valueTxt(p.ev) : null;
  return (
    <button onClick={() => onOpen(p)}
      title={topRisk && p.risk !== "BAJO" ? `Riesgo: ${topRisk.label}` : undefined}
      className="group card flex w-full items-stretch overflow-hidden text-left transition duration-150 hover:border-sky-400/40 hover:bg-navy-850/90">
      {n != null && (
        <div className="grid w-11 shrink-0 place-items-center border-r border-white/[0.06] text-xs font-semibold text-slate-500 transition group-hover:text-sky-300">
          {n}
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col justify-center gap-1.5 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          {p.start_utc && <span className="text-[11px] text-slate-500">{hm(p.start_utc)}</span>}
          {p.status !== "ACTIVO" && (
            <span className="rounded-md bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
              {STATUS_TXT[p.status] ?? p.status}
            </span>
          )}
          {p.floor_pick && (
            <span className="rounded-md bg-sky-400/10 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
              Piso seguro
            </span>
          )}
          {topRisk && p.risk !== "BAJO" && (
            <span
              className={`h-2 w-2 rounded-full ${p.risk === "ALTO" ? "bg-rose-400" : "bg-amber-400/80"}`}
              title={`Riesgo ${p.risk.toLowerCase()}: ${topRisk.label}`}
            />
          )}
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
          <span className="truncate text-[16px] font-bold text-white">{p.player}</span>
          <span className={`inline-flex items-baseline gap-1 text-sm font-semibold ${sideText(p.side)}`}>
            <span className="text-xs">{arrow(p.side)}</span>
            <span>{SIDE_TXT[p.side]}</span>
            <span className="text-[16px] font-extrabold leading-none">{p.line}</span>
            <span className="font-medium text-slate-300">{p.market_label}</span>
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-xs text-slate-400">
          <span>Prom. L10: <b className="font-medium text-slate-200">{p.l10 ?? "—"}</b></span>
          <span className="text-slate-600">·</span>
          <span>Cumplió <b className="font-medium text-slate-200">{p.hit_l10}</b> (L10)</span>
          <span className="text-slate-600">·</span>
          <span><b className="font-medium text-slate-200">{p.hit_season}</b> (temp.)</span>
          <span className="text-slate-600">·</span>
          {price ? <span className={`font-medium ${price.c}`}>{price.t}</span> : <span className="text-slate-500">Línea estimada</span>}
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1.5 px-5 py-4">
        <div className="text-[26px] font-extrabold leading-none tracking-tight text-white">
          {p.p_model.toFixed(0)}<span className="text-sm font-semibold text-slate-400">%</span>
        </div>
        <div className="font-mono text-xs text-slate-300">
          {real ? fmtOdds(p.odds_dec, oddsMode) : "est."}
        </div>
        <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${tierCls(p.tier)}`}>
          {TIER_TXT[p.tier]}
        </span>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}

/** Tarjeta limpia y espaciosa para Líneas bajas (Parlays 1.30+, sin alertas ruidosas abajo). */
export function ParlayPickRow({ p, n, track, oddsMode, onOpen }: {
  p: ParlayPick; n?: number; track?: TrackRow; oddsMode: "am" | "dec"; onOpen: (p: ParlayPick) => void;
}) {
  const tb = track ? trackBadge(track) : null;
  const goodPay = p.prob_edge_pts >= 0;
  return (
    <button onClick={() => onOpen(p)}
      title={p.top_risk ? `Riesgo: ${p.top_risk}` : undefined}
      className="group card flex w-full items-stretch overflow-hidden text-left transition duration-150 hover:border-emerald-400/40 hover:bg-navy-850/90">
      {n != null && (
        <div className="grid w-11 shrink-0 place-items-center border-r border-white/[0.06] text-xs font-semibold text-slate-500 transition group-hover:text-emerald-300">
          {n}
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col justify-center gap-1.5 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <Matchup team={p.team} opp={p.opp} home={p.home} />
          <span className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${p.is_real_alt ? "bg-emerald-400/10 text-emerald-300" : "bg-white/[0.05] text-slate-400"}`}>
            {p.is_real_alt ? "Línea real" : "Sugerida"}
          </span>
          {p.status !== "ACTIVO" && (
            <span className="rounded-md bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
              {STATUS_TXT[p.status] ?? p.status}
            </span>
          )}
          {p.top_risk && p.risk !== "BAJO" && (
            <span
              className={`h-2 w-2 rounded-full ${p.risk === "ALTO" ? "bg-rose-400" : "bg-amber-400/80"}`}
              title={`Riesgo: ${p.top_risk}`}
            />
          )}
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
          <span className="truncate text-[16px] font-bold text-white">{p.player}</span>
          <span className="inline-flex items-baseline gap-1 text-sm font-semibold text-emerald-300">
            <span className="text-xs">▲</span>
            <span>Más de</span>
            <span className="text-[16px] font-extrabold leading-none">{p.line}</span>
            <span className="font-medium text-slate-300">{p.market_label}</span>
          </span>
          <span className="text-[11px] text-slate-500">(normal {p.std_line})</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-xs text-slate-400">
          <span>Cumplió <b className="font-medium text-slate-200">{p.hit_l10}</b> (L10)</span>
          <span className="text-slate-600">·</span>
          <span><b className="font-medium text-slate-200">{p.hit_season}</b> (temp.)</span>
          <span className="text-slate-600">·</span>
          <span>Seguridad <b className="font-medium text-slate-200">{p.parlay_score.toFixed(0)}/100</b></span>
          <span className="text-slate-600">·</span>
          <span className={`font-medium ${goodPay ? "text-emerald-300" : "text-slate-400"}`}>
            {goodPay ? "Precio compensa" : "Precio ajustado"}
          </span>
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end justify-center gap-1.5 px-5 py-4">
        <div className="text-[26px] font-extrabold leading-none tracking-tight text-white">
          {p.p_model.toFixed(0)}<span className="text-sm font-semibold text-slate-400">%</span>
        </div>
        <div className="font-mono text-xs font-semibold text-emerald-300">{fmtOdds(p.odds_dec, oddsMode)}</div>
        <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${tierCls(p.tier)}`}>
          {TIER_TXT[p.tier]}
        </span>
      </div>
      {tb && <div className={`flex w-28 shrink-0 items-center justify-center px-2 text-center text-[11px] font-bold ${tb.c}`}>{tb.t}</div>}
    </button>
  );
}
