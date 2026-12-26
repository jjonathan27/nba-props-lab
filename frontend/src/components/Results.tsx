import { useEffect, useState } from "react";
import type { TrackMode } from "../types";
import { api, arrow, shortDate, SIDE_TXT, sideText, TIER_TXT } from "../lib";
import { TeamTag } from "./PickRow";
import { Score, trackBadge, useTracker } from "./Tracker";

interface Agg { n: number; wins: number; losses: number; hit: number | null; expected: number | null; profit: number }
interface Hist {
  days: number;
  mode?: string;
  overall: Agg | null;
  by_mode?: Record<TrackMode, Agg | null>;
  pending_by_mode?: Record<TrackMode, number>;
  by: Record<string, ({ key: string } & Agg)[]>;
  daily: ({ date: string; pending: number } & Agg)[];
}

const MODE_TABS: ["all" | TrackMode, string][] = [
  ["all", "Todos"],
  ["derecha", "Derechas"],
  ["parlay_baja", "Líneas bajas (1.30+)"],
];

const BREAKDOWN = ["Modo", "Nivel", "Estadística", "Tipo", "Posición en la lista", "Pick de piso"];

/** Resultados independientes para Derechas y Líneas bajas (1.30+). */
export default function Results({ today }: { today: string }) {
  const [hist, setHist] = useState<Hist | null>(null);
  const [days, setDays] = useState(30);
  const [mode, setMode] = useState<"all" | TrackMode>("all");
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api<Hist>(`/api/tracker/history?days=${days}&mode=${mode}`).then((h) => {
      setHist(h);
      setSel((cur) => {
        const hasRows = cur != null && h.daily.some((d) => d.date === cur && (d.wins + d.losses + d.pending) > 0);
        if (hasRows) return cur;
        return (
          h.daily.find((d) => d.wins + d.losses > 0)?.date
          ?? h.daily.find((d) => d.pending > 0)?.date
          ?? today
        );
      });
    }).catch((e) => setErr((e as Error).message));
  }, [days, mode, today]);

  const o = hist?.overall;
  const dates = [...new Set([today, ...(hist?.daily.map((d) => d.date) ?? [])])];

  return (
    <div className="flex flex-col gap-4">
      {/* resumen separado por modo */}
      <div className="grid gap-3 md:grid-cols-2">
        <ModeSummaryCard title="Derechas (líneas estándar)" agg={hist?.by_mode?.derecha ?? null} pending={hist?.pending_by_mode?.derecha ?? 0} active={mode === "derecha"} onClick={() => setMode(mode === "derecha" ? "all" : "derecha")} tone="sky" />
        <ModeSummaryCard title="Líneas bajas (1.30+ para Parlays)" agg={hist?.by_mode?.parlay_baja ?? null} pending={hist?.pending_by_mode?.parlay_baja ?? 0} active={mode === "parlay_baja"} onClick={() => setMode(mode === "parlay_baja" ? "all" : "parlay_baja")} tone="emerald" />
      </div>
      {mode === "parlay_baja" && (
        <div className="rounded-xl border border-emerald-400/20 bg-emerald-500/5 px-4 py-2 text-xs text-slate-300">
          El seguimiento independiente de <b className="text-emerald-200">Líneas bajas (1.30+)</b> comenzó el 23 dic; las fechas anteriores solo guardaban Derechas.
        </div>
      )}

      <div className="card flex flex-wrap items-center gap-4 px-5 py-4">
        <div>
          <div className="text-sm font-bold text-white">
            {mode === "all" ? "Todos los picks" : mode === "derecha" ? "Solo Derechas" : "Solo Líneas bajas (1.30+)"} · últimos {days} días
          </div>
          <div className="mt-1 flex rounded-full border border-navy-700 p-0.5 text-xs font-semibold w-fit">
            {MODE_TABS.map(([k, lbl]) => (
              <button key={k} onClick={() => setMode(k)}
                className={`rounded-full px-3 py-1 transition ${mode === k ? "bg-sky-400 text-navy-950" : "text-slate-300 hover:text-white"}`}>{lbl}</button>
            ))}
          </div>
        </div>
        <div className="ml-auto flex items-center gap-5">
          {o ? (
            <>
              <Big v={`${o.wins}-${o.losses}`} l="ganados-perdidos" />
              <Big v={o.hit != null ? `${o.hit}%` : "—"} l={`acierto (esperado ${o.expected ?? "—"}%)`} />
              <Big v={`${o.profit > 0 ? "+" : ""}${o.profit.toFixed(1)}`} l="unidades (1 por pick)" tone={o.profit >= 0 ? "text-emerald-300" : "text-rose-300"} />
            </>
          ) : <span className="text-sm text-slate-400">Aún no hay picks calificados en este filtro.</span>}
          <select className="input text-xs" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 14, 30, 60, 120].map((d) => <option key={d} value={d}>{d} días</option>)}
          </select>
        </div>
      </div>
      {err && <div className="text-sm text-rose-300">⚠ {err}</div>}

      <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
        <div className="card flex max-h-[70vh] flex-col overflow-auto p-2">
          {dates.map((d) => {
            const x = hist?.daily.find((y) => y.date === d);
            return (
              <button key={d} onClick={() => setSel(d)}
                className={`flex items-center gap-2 rounded-lg px-3 py-2 text-left text-sm ${sel === d ? "bg-sky-400/15 text-white" : "text-slate-300 hover:bg-navy-850"}`}>
                <span className="font-semibold">{d === today ? "Hoy" : shortDate(d)}</span>
                {x ? (
                  <span className="ml-auto text-xs">
                    <span className="text-emerald-300">{x.wins}</span>-<span className="text-rose-300">{x.losses}</span>
                    {x.pending ? <span className="text-slate-500"> · {x.pending} pend.</span> : null}
                  </span>
                ) : <span className="ml-auto text-xs text-slate-500">—</span>}
              </button>
            );
          })}
        </div>
        {sel && <DayDetail date={sel} today={today} mode={mode} />}
      </div>

      {hist?.overall && (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {BREAKDOWN.filter((k) => hist.by[k]?.length).map((k) => (
            <div key={k} className="card p-4">
              <div className="mb-2 text-sm font-bold text-white">Por {k.toLowerCase()}</div>
              {hist.by[k].map((r) => (
                <div key={r.key} className="flex items-center gap-2 py-1 text-sm">
                  <span className="text-slate-300">{TIER_TXT[r.key] ?? r.key}</span>
                  <span className="ml-auto text-xs text-slate-400">{r.wins}-{r.losses}</span>
                  <span className={`w-12 text-right font-semibold ${r.hit != null && r.hit >= 55 ? "text-emerald-300" : "text-slate-200"}`}>{r.hit ?? "—"}%</span>
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ModeSummaryCard({
  title, agg, pending = 0, active, onClick, tone,
}: {
  title: string; agg: Agg | null; pending?: number; active: boolean; onClick: () => void; tone: "sky" | "emerald";
}) {
  const ring = active ? (tone === "emerald" ? "border-emerald-400 bg-emerald-500/10" : "border-sky-400 bg-sky-500/10") : "";
  return (
    <button onClick={onClick} className={`card flex flex-wrap items-center gap-3 px-4 py-3 text-left transition hover:border-sky-500/50 ${ring}`}>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-bold text-white">{title}</div>
        <div className="text-[11px] text-slate-400">
          {agg ? `Esperado ${agg.expected ?? "—"}%${pending > 0 ? ` · ${pending} por jugarse` : ""} · clic para filtrar`
            : pending > 0 ? `${pending} por jugarse · clic para filtrar` : "Sin picks calificados aún"}
        </div>
      </div>
      {agg ? (
        <div className="flex items-center gap-3 text-right">
          <div><div className="text-base font-extrabold text-white">{agg.wins}-{agg.losses}</div><div className="text-[10px] text-slate-400">G-P</div></div>
          <div><div className="text-base font-extrabold text-white">{agg.hit ?? "—"}%</div><div className="text-[10px] text-slate-400">acierto</div></div>
          <div><div className={`text-base font-extrabold ${agg.profit >= 0 ? "text-emerald-300" : "text-rose-300"}`}>{agg.profit > 0 ? "+" : ""}{agg.profit.toFixed(1)}</div><div className="text-[10px] text-slate-400">unid.</div></div>
        </div>
      ) : null}
    </button>
  );
}

function DayDetail({ date, today, mode }: { date: string; today: string; mode: "all" | TrackMode }) {
  const { day } = useTracker(date, `${date}-${mode}`, mode);
  if (!day) return <div className="card p-6 text-sm text-slate-400">Cargando…</div>;
  if (!day.rows.length) return (
    <div className="card p-6 text-sm text-slate-400">
      {date === today ? "Todavía no hay picks guardados en este filtro hoy."
        : "Ese día no se guardaron picks en este filtro."}
    </div>
  );
  return (
    <div className="card flex flex-col gap-2 p-4">
      <div className="flex items-center gap-2">
        <div className="font-bold text-white">{date === today ? "Hoy" : date}</div>
        <div className="ml-auto"><Score c={day.counts} /></div>
      </div>
      {day.rows.map((r) => {
        const b = trackBadge(r);
        return (
          <div key={r.pick_id} className="flex flex-wrap items-center gap-2 rounded-lg bg-navy-850 px-3 py-2 text-sm">
            <span className="w-6 text-right text-xs text-slate-500">{r.rank}</span>
            <TeamTag t={r.team} />
            {mode === "all" && (
              <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${r.mode === "parlay_baja" ? "bg-emerald-400/15 text-emerald-300" : "bg-sky-400/15 text-sky-300"}`}>
                {r.mode === "parlay_baja" ? "1.30+" : "Derecha"}
              </span>
            )}
            <span className="min-w-0 flex-1 truncate">
              <span className="font-semibold text-white">{r.player}</span>{" "}
              <span className={`font-semibold ${sideText(r.side)}`}>{arrow(r.side)} {SIDE_TXT[r.side]} {r.line}</span>{" "}
              <span className="text-slate-400">{r.market_label.toLowerCase()}</span>
            </span>
            <span className="font-mono text-xs text-slate-400">{r.odds_dec.toFixed(2)}</span>
            <span className="text-xs text-slate-500">{Math.round(r.p_model)}%</span>
            {b ? <span className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${b.c}`}>{b.t}</span>
              : <span className="rounded-full bg-navy-800 px-2.5 py-1 text-[11px] text-slate-400">Por jugarse</span>}
          </div>
        );
      })}
    </div>
  );
}

function Big({ v, l, tone = "text-white" }: { v: string; l: string; tone?: string }) {
  return <div className="text-right"><div className={`text-2xl font-extrabold ${tone}`}>{v}</div><div className="text-[11px] text-slate-400">{l}</div></div>;
}
