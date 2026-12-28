import { useCallback, useEffect, useMemo, useState } from "react";
import type { TrackMode } from "../types";
import { api } from "../lib";

export interface TrackRow {
  pick_id: string; rank: number; player: string; team: string; opp: string; side: "OVER" | "UNDER"; line: number;
  market: string; market_label: string; tier: string; p_model: number; odds_dec: number;
  mode?: TrackMode; parlay_score?: number | null;
  result: string | null; live_result?: string; actual: number | null; state: string; detail: string;
}
export interface TrackDay {
  date: string;
  mode?: string;
  rows: TrackRow[];
  counts: Record<string, number>;
  counts_by_mode?: Record<TrackMode, Record<string, number>>;
}

/** Seguimiento de los picks (principales, otros o todo el modelo). */
export function useTracker(
  date: string,
  refreshKey: unknown,
  mode: "all" | TrackMode = "all",
  scope: "top" | "all" | "other" = "top",
) {
  const [day, setDay] = useState<TrackDay | null>(null);
  const load = useCallback(
    () => api<TrackDay>(`/api/tracker?date=${date}&mode=${mode}&scope=${scope}`).then(setDay).catch(() => {}),
    [date, mode, scope],
  );
  useEffect(() => { load(); }, [load, refreshKey]);
  useEffect(() => {
    if (!day || !(day.counts.en_juego || day.counts.pendientes)) return;
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, [day, load]);
  const byId = useMemo(() => new Map((day?.rows ?? []).map((r) => [r.pick_id, r])), [day]);
  return { day, byId };
}

/** Rojo SOLO para lo perdido. */
export function trackBadge(r: TrackRow) {
  const res = r.result ?? r.live_result;
  const lleva = r.actual != null ? `lleva ${r.actual}` : "";
  if (res === "WIN") return { t: r.result ? `✓ Ganó · ${r.actual}` : `✓ Ya cumplió · ${lleva}`, c: "bg-emerald-400 text-navy-950" };
  if (res === "LOSS") return { t: r.result ? `✗ Perdió · ${r.actual}` : `✗ Ya no se cumple · ${lleva}`, c: "bg-rose-500 text-white" };
  if (res === "PUSH") return { t: "Empate", c: "bg-slate-500 text-white" };
  if (res === "VOID") return { t: "No jugó · anulada", c: "bg-slate-600 text-white" };
  if (r.state === "in") return { t: `● En juego · ${lleva}${r.detail ? ` · ${r.detail}` : ""}`, c: "bg-amber-300 text-navy-950" };
  return null;
}

export function Score({ c, compact }: { c: Record<string, number>; compact?: boolean }) {
  const decided = (c.ganados ?? 0) + (c.perdidos ?? 0);
  return (
    <div className={`flex flex-wrap items-center gap-1.5 font-semibold ${compact ? "text-[11px]" : "text-xs"}`}>
      <span className="rounded-full bg-emerald-400/15 px-2.5 py-1 text-emerald-300">✓ {c.ganados ?? 0}</span>
      <span className="rounded-full bg-rose-500/15 px-2.5 py-1 text-rose-300">✗ {c.perdidos ?? 0}</span>
      {!!c.en_juego && <span className="rounded-full bg-amber-300/15 px-2.5 py-1 text-amber-200">● {c.en_juego} en juego</span>}
      {!!c.pendientes && <span className="rounded-full bg-navy-800 px-2.5 py-1 text-slate-300">{c.pendientes} por jugarse</span>}
      {decided > 0 && <span className="rounded-full bg-sky-400/15 px-2.5 py-1 text-sky-200">{Math.round((100 * (c.ganados ?? 0)) / decided)}%</span>}
    </div>
  );
}
