import { useEffect, useState } from "react";
import { api, arrow, shortDate, SIDE_TXT, sideText, TIER_TXT } from "../lib";
import { TeamTag } from "./PickRow";
import { Score, trackBadge, useTracker } from "./Tracker";

interface Agg { n: number; wins: number; losses: number; hit: number | null; expected: number | null; profit: number }
interface Hist {
  days: number; overall: Agg | null; by: Record<string, ({ key: string } & Agg)[]>;
  daily: ({ date: string; pending: number } & Agg)[];
}

const BREAKDOWN = ["Nivel", "Estadística", "Tipo", "Posición en la lista", "Pick de piso"];

/** Resultados de los picks recomendados: se califican solos al terminar cada partido. */
export default function Results({ today }: { today: string }) {
  const [hist, setHist] = useState<Hist | null>(null);
  const [days, setDays] = useState(30);
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api<Hist>(`/api/tracker/history?days=${days}`).then((h) => {
      setHist(h);
      // por defecto: el día más reciente con algo decidido; si no hay, hoy
      setSel((cur) => cur ?? (h.daily.find((d) => d.wins + d.losses > 0)?.date ?? today));
    }).catch((e) => setErr((e as Error).message));
  }, [days, today]);

  const o = hist?.overall;
  const dates = [...new Set([today, ...(hist?.daily.map((d) => d.date) ?? [])])];
  return (
    <div className="flex flex-col gap-4">
      <div className="card flex flex-wrap items-center gap-4 px-5 py-4">
        <div>
          <div className="text-sm font-bold text-white">Picks recomendados · últimos {days} días</div>
          <div className="text-xs text-slate-400">Se guardan antes de cada partido y se califican solos cuando termina (la app revisa cada 10 minutos mientras está abierta).</div>
        </div>
        <div className="ml-auto flex items-center gap-5">
          {o ? (
            <>
              <Big v={`${o.wins}-${o.losses}`} l="ganados-perdidos" />
              <Big v={o.hit != null ? `${o.hit}%` : "—"} l={`acierto (esperado ${o.expected ?? "—"}%)`} />
              <Big v={`${o.profit > 0 ? "+" : ""}${o.profit.toFixed(1)}`} l="unidades (1 por pick)" tone={o.profit >= 0 ? "text-emerald-300" : "text-rose-300"} />
            </>
          ) : <span className="text-sm text-slate-400">Aún no hay picks calificados.</span>}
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
        {sel && <DayDetail date={sel} today={today} />}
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

function DayDetail({ date, today }: { date: string; today: string }) {
  const { day } = useTracker(date, date);
  if (!day) return <div className="card p-6 text-sm text-slate-400">Cargando…</div>;
  if (!day.rows.length) return (
    <div className="card p-6 text-sm text-slate-400">
      {date === today ? "Todavía no hay picks guardados hoy. Se guardan solos en cuanto hay líneas reales, antes de que empiece cada partido."
        : "Ese día no se guardaron picks (la app no estuvo abierta antes de los partidos)."}
    </div>
  );
  return (
    <div className="card flex flex-col gap-2 p-4">
      <div className="flex items-center gap-2"><div className="font-bold text-white">{date === today ? "Hoy" : date}</div><div className="ml-auto"><Score c={day.counts} /></div></div>
      {day.rows.map((r) => {
        const b = trackBadge(r);
        return (
          <div key={r.pick_id} className="flex items-center gap-3 rounded-lg bg-navy-850 px-3 py-2 text-sm">
            <span className="w-6 text-right text-xs text-slate-500">{r.rank}</span>
            <TeamTag t={r.team} />
            <span className="min-w-0 flex-1 truncate">
              <span className="font-semibold text-white">{r.player}</span>{" "}
              <span className={`font-semibold ${sideText(r.side)}`}>{arrow(r.side)} {SIDE_TXT[r.side]} {r.line}</span>{" "}
              <span className="text-slate-400">{r.market_label.toLowerCase()}</span>
            </span>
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
