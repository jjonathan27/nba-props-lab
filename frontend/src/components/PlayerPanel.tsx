import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, Cell, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { DayData, GameLog, Pick } from "../types";
import { MARKET_COL } from "../types";
import {
  arrow, BOOK_TXT, COMBOS, fmtOdds, hm, pct, probAt, RISK_TXT, shortDate, SIDE_TXT, sideText, SLIDER,
  STATUS_TXT, TIER_TXT, tierCls,
} from "../lib";
import { TeamTag } from "./PickRow";
import { type TrackRow, trackBadge } from "./Tracker";

type View = "l5" | "l10" | "rival";

function hits(games: GameLog[], market: string, line: number, over: boolean) {
  const col = MARKET_COL[market];
  const v = games.map((g) => Number(g[col]));
  return { h: v.filter((x) => (over ? x > line : x < line)).length, n: v.length };
}

/** Panel del jugador: gráfica de sus últimos partidos, barra para mover la línea y la recomendación. */
export default function PlayerPanel({ pick, data, oddsMode, track, onClose }: {
  pick: Pick; data: DayData; oddsMode: "am" | "dec"; track?: TrackRow; onClose: () => void;
}) {
  const pl = data.players[String(pick.player_id)];
  const over = pick.side === "OVER";
  const slider = over && !COMBOS.has(pick.market) ? SLIDER[pick.market] : undefined;
  const [line, setLine] = useState(pick.line);
  const [view, setView] = useState<View>("l5");
  useEffect(() => { setLine(pick.line); setView("l5"); }, [pick.id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const games = pl?.games ?? [];
  const rivalGames = pl?.h2h ?? [];
  const shown = view === "l5" ? games.slice(0, 5) : view === "l10" ? games.slice(0, 10) : rivalGames.slice(0, 10);
  const col = MARKET_COL[pick.market];
  const chart = [...shown].reverse().map((g) => ({
    name: `${g.home ? "vs" : "@"} ${g.opp}`, date: shortDate(g.game_date), v: Number(g[col]), min: g.min,
  }));

  // barra: líneas .5 en pasos de 2 (puntos) o 1 (rebotes, asistencias, triples)
  const options = useMemo(() => {
    if (!slider) return [pick.line];
    const out: number[] = [];
    for (let k = -Math.floor(slider.range / slider.step); k <= Math.floor(slider.range / slider.step); k++) {
      const v = pick.line + k * slider.step;
      if (v >= 0.5) out.push(Math.round(v * 2) / 2);
    }
    return out;
  }, [slider, pick.line]);
  const prob = line === pick.line ? pick.p_model / 100 : probAt(pick, line);
  const suggested = useMemo(() => {
    if (!slider) return null;
    const ok = options.filter((l) => (l === pick.line ? pick.p_model / 100 : probAt(pick, l)) >= 0.7);
    return ok.length ? Math.max(...ok) : null;
  }, [options, pick, slider]);
  // si la recomendación es "Menos de", calcula el "Más de" en líneas más bajas (sí se pueden modificar)
  const altOver = useMemo(() => {
    const cfg = SLIDER[pick.market];
    if (over || !cfg) return null;
    const asOver = { ...pick, side: "OVER" as const, p_model: 100 - pick.p_model };
    const out = [];
    for (let k = 1; k <= 3; k++) {
      const l = pick.line - k * cfg.step;
      if (l < 0.5) break;
      const hh = hits(games.slice(0, 10), pick.market, l, true);
      out.push({ line: l, p: probAt(asOver, l), h10: hh.h, n10: hh.n });
    }
    return out.length ? out : null;
  }, [pick, over, games]);
  const h5 = hits(games.slice(0, 5), pick.market, line, over);
  const h10 = hits(games.slice(0, 10), pick.market, line, over);
  const hR = hits(rivalGames, pick.market, line, over);
  const tb = track ? trackBadge(track) : null;
  const real = pick.line_source === "mercado";
  const injOf = (t: string) => data.injuries.filter((i) => i.team === t && ["OUT", "DOUBTFUL", "GTD"].includes(i.status));
  const injTeam = injOf(pick.team), injOpp = injOf(pick.opp);
  const yMax = Math.max(line, ...chart.map((c) => c.v), 1) * 1.15;
  const yTop = yMax > 20 ? Math.ceil(yMax / 5) * 5 : yMax > 6 ? Math.ceil(yMax / 2) * 2 : Math.ceil(yMax);

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-auto bg-black/70 p-4 md:p-8" onClick={onClose}>
      <div className="card w-full max-w-4xl shadow-2xl" onClick={(e) => e.stopPropagation()}>
        {/* encabezado */}
        <div className="flex items-start gap-3 border-b border-navy-700 px-5 py-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
              <TeamTag t={pick.team} size="lg" /><span>{pick.home ? "en casa vs" : "de visita en"}</span><TeamTag t={pick.opp} size="lg" />
              {pick.start_utc && <span>· {hm(pick.start_utc)}</span>}
              {pick.position && <span>· {pick.position}</span>}
              {pick.status !== "ACTIVO" && <span className="rounded bg-amber-400/15 px-1.5 py-0.5 font-semibold text-amber-300" title={pick.status_comment}>{STATUS_TXT[pick.status] ?? pick.status}{pick.status_comment ? ` · ${pick.status_comment}` : ""}</span>}
            </div>
            <div className="mt-1 text-2xl font-extrabold text-white">{pick.player}</div>
            <div className="mt-0.5 text-xs text-slate-400">
              Promedio {pick.season_avg ?? "—"} en la temporada · {pick.l10 ?? "—"} en sus últimos 10 · {pick.min_s ?? "—"} min por partido
            </div>
          </div>
          <button className="btn" onClick={onClose}>✕</button>
        </div>
        {tb && <div className={`px-5 py-1.5 text-xs font-bold ${tb.c}`}>{tb.t}</div>}

        <div className="flex flex-col gap-4 p-5">
          {/* recomendación */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-navy-700 bg-navy-850 px-4 py-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Recomendación</div>
              <div className={`text-xl font-extrabold ${sideText(pick.side)}`}>{arrow(pick.side)} {SIDE_TXT[pick.side]} {pick.line} <span className="text-slate-200">{pick.market_label.toLowerCase()}</span></div>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                <span className={`rounded-full px-2 py-0.5 font-bold ${tierCls(pick.tier)}`}>{TIER_TXT[pick.tier]}</span>
                <span className="text-slate-300">{RISK_TXT[pick.risk]}</span>
                <span className="text-slate-500">·</span>
                <span className="text-slate-300">{real ? `${fmtOdds(pick.odds_dec, oddsMode)} en ${BOOK_TXT(pick.book)}` : "línea estimada por el modelo"}</span>
                {pick.floor_pick && <span className="text-sky-300">🛡 Pick de piso</span>}
                {pick.irregular && <span className="text-amber-300">Jugador irregular</span>}
              </div>
            </div>
            <div className="text-right">
              <div className="text-4xl font-extrabold text-white">{pick.p_model.toFixed(0)}%</div>
              <div className="text-[11px] text-slate-400">probabilidad</div>
            </div>
          </div>

          {pick.casino?.length > 0 && (
            <div className="rounded-xl border border-orange-400/40 bg-orange-500/10 px-4 py-3">
              <div className="text-sm font-extrabold text-orange-300">⚠ RIESGO DE CASINAZO</div>
              <ul className="mt-1 flex flex-col gap-1 text-sm text-orange-100">
                {pick.casino_detail.map((x) => <li key={x.kind}>{x.label.replace(/^RIESGO DE CASINAZO /, "")}</li>)}
              </ul>
              <div className="mt-1 text-[11px] text-orange-200/70">El pick no se oculta: la casa ya ajustó y el valor puede ser menor de lo que parece.</div>
            </div>
          )}
          {/* gráfica */}
          <div>
            <div className="mb-2 flex items-center gap-2">
              <div className="text-sm font-bold text-white">{pick.market_label}</div>
              <div className="ml-auto flex rounded-full border border-navy-700 p-0.5 text-xs font-semibold">
                {([["l5", "Últimos 5"], ["l10", "Últimos 10"], ["rival", `Vs ${pick.opp}`]] as [View, string][]).map(([k, l]) => (
                  <button key={k} onClick={() => setView(k)} className={`rounded-full px-3 py-1 ${view === k ? "bg-sky-400/20 text-sky-200" : "text-slate-400 hover:text-slate-200"}`}>{l}</button>
                ))}
              </div>
            </div>
            {chart.length ? (
              <div className="h-80">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chart} margin={{ top: 18, right: 30, left: -18, bottom: 0 }}>
                    <XAxis dataKey="name" tick={{ fill: "#94a3b8", fontSize: 11 }} axisLine={false} tickLine={false} />
                    <YAxis domain={[0, yTop]} allowDecimals={false} tick={{ fill: "#64748b", fontSize: 10 }} axisLine={false} tickLine={false} />
                    <Tooltip cursor={{ fill: "#ffffff08" }} contentStyle={{ background: "#0b1324", border: "1px solid #1d2d4d", borderRadius: 8, fontSize: 12 }}
                      formatter={(v: number) => [v, pick.market_label]} labelFormatter={(_, pl) => pl?.[0] ? `${pl[0].payload.name} · ${pl[0].payload.date} · ${pl[0].payload.min} min` : ""} />
                    <ReferenceLine y={line} stroke="#e2e8f0" strokeDasharray="5 4" label={{ value: `${line}`, position: "right", fill: "#e2e8f0", fontSize: 11 }} />
                    <Bar dataKey="v" radius={[6, 6, 0, 0]} maxBarSize={46}>
                      {chart.map((c, i) => <Cell key={i} fill={(over ? c.v > line : c.v < line) ? "#22c55e" : "#ef4444"} />)}
                      <LabelList dataKey="v" position="top" fill="#cbd5e1" fontSize={11} />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ) : <div className="rounded-lg bg-navy-850 p-6 text-center text-sm text-slate-400">Sin partidos {view === "rival" ? `contra ${pick.opp} en las últimas dos temporadas` : ""}.</div>}
            <div className="mt-2 grid grid-cols-3 gap-2 text-center">
              {([["Últimos 5", h5], ["Últimos 10", h10], [`Vs ${pick.opp}`, hR]] as [string, { h: number; n: number }][]).map(([l, x]) => (
                <div key={l} className="rounded-lg bg-navy-850 py-2">
                  <div className="text-lg font-extrabold text-white">{x.n ? `${x.h}/${x.n}` : "—"}</div>
                  <div className="text-[11px] text-slate-400">{l}{x.n ? ` · ${pct(x.h, x.n)}%` : ""}</div>
                </div>
              ))}
            </div>
          </div>

          {/* barra para mover la línea (solo "Más de" en puntos, rebotes, asistencias y triples) */}
          {slider ? (
            <div className="rounded-xl border border-navy-700 bg-navy-850 px-4 py-3">
              <div className="flex flex-wrap items-baseline gap-2">
                <div className="text-sm font-bold text-white">Mueve la línea</div>
                <div className="text-[11px] text-slate-400">Línea de la casa: {pick.line}{suggested != null && <> · sugerida (70% o más): <button className="font-semibold text-sky-300 hover:underline" onClick={() => setLine(suggested)}>{suggested}</button></>}</div>
                <div className="ml-auto text-right">
                  <span className={`text-lg font-extrabold ${sideText(pick.side)}`}>{arrow(pick.side)} {line}</span>
                  <span className="ml-2 text-lg font-extrabold text-white">{(100 * prob).toFixed(0)}%</span>
                </div>
              </div>
              <input type="range" className="mt-2 w-full accent-emerald-400" min={0} max={options.length - 1} step={1}
                value={Math.max(0, options.indexOf(line))} onChange={(e) => setLine(options[Number(e.target.value)])} />
              <div className="flex justify-between text-[10px] text-slate-500">{options.map((o) => <span key={o} className={o === pick.line ? "font-bold text-slate-200" : ""}>{o}</span>)}</div>
              {line !== pick.line && <div className="mt-1 text-[11px] text-slate-400">Con otra línea el momio cambia: revísalo en tu casa.</div>}
            </div>
          ) : altOver ? (
            <div className="rounded-xl border border-emerald-400/30 bg-emerald-400/5 px-4 py-3">
              <div className="text-sm font-bold text-white">Alternativa: bajar la línea del “Más de”</div>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
                {altOver.map((a) => (
                  <span key={a.line}><span className="font-bold text-emerald-300">▲ Más de {a.line}</span>{" "}
                    <span className="font-bold text-white">{(100 * a.p).toFixed(0)}%</span>{" "}
                    <span className="text-xs text-slate-400">· cumplió {a.h10}/{a.n10} últimos 10</span></span>
                ))}
              </div>
              <div className="mt-1 text-[11px] text-slate-400">El “Menos de” no se puede modificar en la casa; el “Más de” con línea más baja sí, pero paga menos. Revisa el momio en tu casa.</div>
            </div>
          ) : (
            <div className="rounded-lg bg-navy-850 px-4 py-2 text-[11px] text-slate-400">
              {!over ? "Los “Menos de” no se pueden modificar en la casa: se usa la línea del mercado."
                : "Las estadísticas combinadas no se pueden modificar: se usa la línea del mercado."}
            </div>
          )}

          {/* por qué */}
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <div className="mb-1.5 text-sm font-bold text-white">Por qué</div>
              <ul className="flex flex-col gap-1.5 text-sm text-slate-300">
                {pick.reasons.slice(0, 3).map((r, i) => <li key={i} className="flex gap-2"><span className="text-sky-300">•</span><span>{r}</span></li>)}
              </ul>
            </div>
            <div>
              <div className="mb-1.5 text-sm font-bold text-white">Qué puede salir mal</div>
              {pick.risks.length ? (
                <ul className="flex flex-col gap-1.5 text-sm text-slate-300">
                  {pick.risks.slice(0, 3).map((r, i) => <li key={i} className="flex gap-2"><span className="text-amber-300">!</span><span>{r.label}</span></li>)}
                </ul>
              ) : <div className="text-sm text-slate-400">Nada importante.</div>}
            </div>
          </div>

          {/* bajas y dudas de los dos equipos (reporte de lesionados) */}
          <div>
            <div className="grid gap-2 md:grid-cols-2">
              <Inj team={pick.team} list={injTeam} noReport={!data.summary.injury_source} />
              <Inj team={pick.opp} list={injOpp} noReport={!data.summary.injury_source} />
            </div>
            {data.summary.injury_pdf && (
              <div className="mt-1 text-[11px] text-slate-500">
                Según el reporte oficial NBA de {pdfTime(data.summary.injury_pdf)} ·{" "}
                <a className="text-sky-300 hover:underline" href={data.summary.injury_pdf} target="_blank" rel="noreferrer">ver PDF</a>
              </div>
            )}
          </div>
          <details className="text-xs text-slate-400">
            <summary className="cursor-pointer select-none text-slate-300">Más contexto y todos los datos</summary>
            <div className="mt-2 grid gap-2 md:grid-cols-3">
              <Ctx t={`Forma de ${pick.team}`} v={pick.form ? `${pick.form.w}-${pick.form.l} últimos ${pick.form.w + pick.form.l} · dif. ${pick.form.net > 0 ? "+" : ""}${pick.form.net}` : "—"} />
              <Ctx t={`Forma de ${pick.opp}`} v={pick.opp_form ? `${pick.opp_form.w}-${pick.opp_form.l} últimos ${pick.opp_form.w + pick.opp_form.l} · dif. ${pick.opp_form.net > 0 ? "+" : ""}${pick.opp_form.net}` : "—"} />
              <Ctx t={pick.home ? "Como local" : "Como visitante"} v={pick.venue_n ? `cumplió ${pick.venue_hit}% en ${pick.venue_n} partidos` : `cumplió ${pick.venue_hit}% (temporada)`} />
              <Ctx t="Proyección del modelo" v={`${pick.proj.toFixed(1)} · ${pick.b2b ? "segundo partido seguido" : "con descanso"}`} />
              <Ctx t="Efecto de las bajas" v={pick.vacancy.boost_pct ? `${pick.vacancy.boost_pct > 0 ? "+" : ""}${pick.vacancy.boost_pct}% para él` : "sin efecto"} />
            </div>
            <div className="mt-2 grid gap-x-4 gap-y-1 md:grid-cols-2">
              {pick.details.map(([k, v]) => <div key={k} className="flex gap-2"><span className="shrink-0 text-slate-500">{k}:</span><span className="text-slate-300">{v}</span></div>)}
            </div>
          </details>
        </div>
      </div>
    </div>
  );
}

function Ctx({ t, v }: { t: string; v: string }) {
  return <div className="rounded-lg bg-navy-850 px-3 py-2"><div className="text-slate-500">{t}</div><div className="text-slate-200">{v}</div></div>;
}

const ST: Record<string, [string, string]> = {
  OUT: ["Fuera", "bg-rose-500/15 text-rose-300"], DOUBTFUL: ["Duda fuerte", "bg-orange-400/15 text-orange-300"],
  GTD: ["En duda", "bg-amber-300/15 text-amber-200"],
};

function Inj({ team, list, noReport }: { team: string; list: { player_name: string; status: string; comment?: string }[]; noReport: boolean }) {
  return (
    <div className="rounded-lg bg-navy-850 px-3 py-2 text-xs">
      <div className="mb-1 flex items-center gap-2 text-slate-400"><TeamTag t={team} /> Bajas y dudas</div>
      {noReport ? <div className="text-amber-200">Sin reporte de lesionados hoy: revísalo antes de apostar.</div>
        : list.length ? (
          <div className="flex flex-wrap gap-1.5">
            {list.map((i) => (
              <span key={i.player_name} title={i.comment} className={`rounded-full px-2 py-0.5 font-semibold ${ST[i.status]?.[1] ?? ""}`}>
                {i.player_name} · {ST[i.status]?.[0] ?? i.status}
              </span>
            ))}
          </div>
        ) : <div className="text-slate-300">Nadie fuera ni en duda.</div>}
    </div>
  );
}

/** "Injury-Report_2026-12-08_11_45AM.pdf" -> "las 11:45 AM (hora del Este) del 08/12" */
function pdfTime(url: string) {
  const m = url.match(/(\d{4})-(\d{2})-(\d{2})_(\d{2})_(\d{2})(AM|PM)/);
  return m ? `las ${m[4]}:${m[5]} ${m[6]} (hora del Este) del ${m[3]}/${m[2]}` : "hoy";
}
