import { useEffect, useMemo, useState } from "react";
import type { TrackMode } from "../types";
import { api, arrow, shortDate, SIDE_TXT, sideText, TIER_TXT, tierCls } from "../lib";
import { TeamTag } from "./PickRow";
import { Score, trackBadge, useTracker } from "./Tracker";

type Scope = "all" | "top" | "other";
type StatusFilter = "ALL" | "WIN" | "LOSS" | "PENDING";

interface Agg { n: number; wins: number; losses: number; hit: number | null; expected: number | null; profit: number }
interface Hist {
  days: number;
  mode?: string;
  scope?: Scope;
  overall: Agg | null;
  by_mode?: Record<TrackMode, Agg | null>;
  by_scope?: Record<Scope, Agg | null>;
  pending_by_mode?: Record<TrackMode, number>;
  by: Record<string, ({ key: string } & Agg)[]>;
  daily: ({ date: string; pending: number } & Agg)[];
}

const MODE_TABS: ["all" | TrackMode, string][] = [
  ["all", "Todos"],
  ["derecha", "Derechas"],
  ["parlay_baja", "Líneas bajas (1.30+)"],
];

const SCOPE_TABS: [Scope, string][] = [
  ["all", "Todo el modelo"],
  ["top", "Principales"],
  ["other", "Otros (Regular)"],
];

const BREAKDOWN = ["Modo", "Nivel", "Estadística", "Tipo", "Posición en la lista", "Pick de piso"];

/** Resultados completos: muestra todo lo que arrojó el modelo (principales y otros). */
export default function Results({ today }: { today: string }) {
  const [hist, setHist] = useState<Hist | null>(null);
  const [days, setDays] = useState(30);
  const [mode, setMode] = useState<"all" | TrackMode>("all");
  const [scope, setScope] = useState<Scope>("all");
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api<Hist>(`/api/tracker/history?days=${days}&mode=${mode}&scope=${scope}`).then((h) => {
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
  }, [days, mode, scope, today]);

  const o = hist?.overall;
  const dates = [...new Set([today, ...(hist?.daily.map((d) => d.date) ?? [])])];

  return (
    <div className="flex flex-col gap-4">
      {/* resumen separado por modo */}
      <div className="grid gap-3 md:grid-cols-2">
        <ModeSummaryCard title="Derechas (líneas estándar)" agg={hist?.by_mode?.derecha ?? null} pending={hist?.pending_by_mode?.derecha ?? 0} active={mode === "derecha"} onClick={() => setMode(mode === "derecha" ? "all" : "derecha")} tone="sky" />
        <ModeSummaryCard title="Líneas bajas (1.30+ para Parlays)" agg={hist?.by_mode?.parlay_baja ?? null} pending={hist?.pending_by_mode?.parlay_baja ?? 0} active={mode === "parlay_baja"} onClick={() => setMode(mode === "parlay_baja" ? "all" : "parlay_baja")} tone="emerald" />
      </div>

      {/* comparativa rápida: Principales vs Otros (Regular) vs Todo */}
      <div className="grid gap-2 md:grid-cols-3">
        {([
          ["all", "Todo el modelo", hist?.by_scope?.all ?? null],
          ["top", "Principales (Recomendados)", hist?.by_scope?.top ?? null],
          ["other", "Otros picks (Regular)", hist?.by_scope?.other ?? null],
        ] as [Scope, string, Agg | null][]).map(([sk, lbl, a]) => (
          <button key={sk} onClick={() => setScope(sk)}
            className={`card flex items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs transition ${
              scope === sk ? "border-sky-400/60 bg-sky-500/10 text-white" : "text-slate-300 hover:border-white/20"
            }`}>
            <span className="font-semibold">{lbl}</span>
            {a ? (
              <span className="flex items-center gap-2 font-mono">
                <span>{a.wins}-{a.losses}</span>
                <b className="text-white">{a.hit ?? "—"}%</b>
                <span className={a.profit >= 0 ? "text-emerald-300" : "text-rose-300"}>
                  {a.profit > 0 ? "+" : ""}{a.profit.toFixed(1)}u
                </span>
              </span>
            ) : <span className="text-slate-500">—</span>}
          </button>
        ))}
      </div>

      {mode === "parlay_baja" && (
        <div className="rounded-xl border border-emerald-400/20 bg-emerald-500/5 px-4 py-2 text-xs text-slate-300">
          El seguimiento de <b className="text-emerald-200">Líneas bajas (1.30+)</b> comenzó el 23 dic (principales) y desde hoy guarda <b className="text-emerald-200">todas las líneas bajas reales</b> en Resultados.
        </div>
      )}

      <div className="card flex flex-wrap items-center gap-4 px-5 py-4">
        <div className="flex flex-col gap-1.5">
          <div className="text-sm font-bold text-white">
            {mode === "all" ? "Todos los modos" : mode === "derecha" ? "Solo Derechas" : "Solo Líneas bajas (1.30+)"} · {SCOPE_TABS.find((x) => x[0] === scope)?.[1]} · {days} días
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-full border border-navy-700 p-0.5 text-xs font-semibold w-fit">
              {MODE_TABS.map(([k, lbl]) => (
                <button key={k} onClick={() => setMode(k)}
                  className={`rounded-full px-3 py-1 transition ${mode === k ? "bg-sky-400 text-navy-950" : "text-slate-300 hover:text-white"}`}>{lbl}</button>
              ))}
            </div>
            <div className="flex rounded-full border border-navy-700 p-0.5 text-xs font-semibold w-fit">
              {SCOPE_TABS.map(([k, lbl]) => (
                <button key={k} onClick={() => setScope(k)}
                  className={`rounded-full px-3 py-1 transition ${scope === k ? "bg-indigo-400 text-navy-950" : "text-slate-300 hover:text-white"}`}>{lbl}</button>
              ))}
            </div>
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
        {sel && <DayDetail date={sel} today={today} mode={mode} scope={scope} />}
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

function DayDetail({ date, today, mode, scope }: { date: string; today: string; mode: "all" | TrackMode; scope: Scope }) {
  const { day } = useTracker(date, `${date}-${mode}-${scope}`, mode, scope);
  const [q, setQ] = useState("");
  const [st, setSt] = useState<StatusFilter>("ALL");
  const [limit, setLimit] = useState(60);

  useEffect(() => { setLimit(60); }, [date, mode, scope, q, st]);

  const rows = useMemo(() => {
    const qq = q.trim().toLowerCase();
    return (day?.rows ?? []).filter((r) => {
      if (qq && !r.player.toLowerCase().includes(qq) && !r.team.toLowerCase().includes(qq) && !r.opp.toLowerCase().includes(qq) && !r.market_label.toLowerCase().includes(qq)) {
        return false;
      }
      const res = r.result ?? r.live_result;
      if (st === "WIN" && res !== "WIN") return false;
      if (st === "LOSS" && res !== "LOSS") return false;
      if (st === "PENDING" && res != null) return false;
      return true;
    });
  }, [day, q, st]);

  if (!day) return <div className="card p-6 text-sm text-slate-400">Cargando…</div>;
  if (!day.rows.length) return (
    <div className="card p-6 text-sm text-slate-400">
      {date === today ? "Todavía no hay picks guardados en este filtro hoy."
        : "Ese día no se guardaron picks en este filtro."}
    </div>
  );
  const shown = rows.slice(0, limit);
  return (
    <div className="card flex flex-col gap-2.5 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="font-bold text-white">{date === today ? "Hoy" : date}</div>
        <span className="text-xs text-slate-400">{day.rows.length} picks</span>
        <div className="ml-auto"><Score c={day.counts} /></div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input w-full sm:w-56 py-1.5 text-xs" placeholder="Buscar jugador, equipo o stat…" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="flex rounded-full border border-navy-700 p-0.5 text-[11px] font-semibold">
          {([["ALL", "Todos"], ["WIN", "Ganados"], ["LOSS", "Perdidos"], ["PENDING", "Pend."]] as [StatusFilter, string][]).map(([k, lbl]) => (
            <button key={k} onClick={() => setSt(k)}
              className={`rounded-full px-2.5 py-0.5 transition ${st === k ? "bg-sky-400/20 text-sky-200" : "text-slate-400 hover:text-white"}`}>{lbl}</button>
          ))}
        </div>
        <span className="ml-auto text-[11px] text-slate-500">Mostrando {shown.length} de {rows.length}</span>
      </div>
      {shown.map((r) => {
        const b = trackBadge(r);
        return (
          <div key={`${r.mode ?? "d"}-${r.pick_id}`} className="flex flex-wrap items-center gap-2 rounded-lg bg-navy-850 px-3 py-2 text-sm">
            <span className="w-7 text-right text-xs text-slate-500">{r.rank}</span>
            <TeamTag t={r.team} />
            {mode === "all" && (
              <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${r.mode === "parlay_baja" ? "bg-emerald-400/15 text-emerald-300" : "bg-sky-400/15 text-sky-300"}`}>
                {r.mode === "parlay_baja" ? "1.30+" : "Derecha"}
              </span>
            )}
            <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${tierCls(r.tier)}`}>
              {r.tier === "ÉLITE" ? "Muy rec." : r.tier === "SÓLIDO" ? "Rec." : "Regular"}
            </span>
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
      {rows.length > shown.length && (
        <button className="btn self-center text-xs" onClick={() => setLimit((n) => n + 100)}>
          Mostrar más ({rows.length - shown.length} restantes)
        </button>
      )}
    </div>
  );
}

function Big({ v, l, tone = "text-white" }: { v: string; l: string; tone?: string }) {
  return <div className="text-right"><div className={`text-2xl font-extrabold ${tone}`}>{v}</div><div className="text-[11px] text-slate-400">{l}</div></div>;
}
