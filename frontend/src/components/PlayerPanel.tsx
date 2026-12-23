import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, Cell, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { DayData, GameLog, Pick, Side } from "../types";
import { MARKET_COL } from "../types";
import {
  arrow, BOOK_TXT, fairOddsFromProb, fmtAm, fmtOdds, hm, pct, probAt, RISK_TXT, shortDate,
  SIDE_TXT, sideText, STATUS_TXT, TIER_TXT, tierCls,
} from "../lib";
import { TeamTag } from "./PickRow";
import { type TrackRow, trackBadge } from "./Tracker";

type View = "l5" | "l10" | "rival";

function hits(games: GameLog[], market: string, line: number, over: boolean) {
  const col = MARKET_COL[market];
  const v = games.map((g) => Number(g[col]));
  return { h: v.filter((x) => (over ? x > line : x < line)).length, n: v.length };
}

/** Panel del jugador: simulador Monte Carlo, barra interactiva "Mueve la línea" y desglose técnico completo. */
export default function PlayerPanel({ pick, data, oddsMode, track, onClose }: {
  pick: Pick; data: DayData; oddsMode: "am" | "dec"; track?: TrackRow; onClose: () => void;
}) {
  const pl = data.players[String(pick.player_id)];
  const [sliderSide, setSliderSide] = useState<Side>(pick.side);
  const [line, setLine] = useState(pick.line);
  const [view, setView] = useState<View>("l5");

  useEffect(() => {
    setLine(pick.line);
    setSliderSide(pick.side);
    setView("l5");
  }, [pick.id, pick.line, pick.side]);

  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const over = sliderSide === "OVER";
  const games = pl?.games ?? [];
  const rivalGames = pl?.h2h ?? [];
  const shown = view === "l5" ? games.slice(0, 5) : view === "l10" ? games.slice(0, 10) : rivalGames.slice(0, 10);
  const col = MARKET_COL[pick.market];
  const chart = [...shown].reverse().map((g) => ({
    name: `${g.home ? "vs" : "@"} ${g.opp}`, date: shortDate(g.game_date), v: Number(g[col]), min: g.min,
  }));

  const compactCurve = pl?.sim_curves?.[pick.market];

  // Líneas .5 disponibles desde la simulación Monte Carlo (incluye línea derecha y parlay baja si existe)
  const options = useMemo(() => {
    const set = new Set<number>();
    if (compactCurve && compactCurve.length) {
      for (const pt of compactCurve) set.add(pt[0]);
    } else if (pick.sim_curve && pick.sim_curve.length) {
      for (const pt of pick.sim_curve) set.add(pt.line);
    } else {
      const span = pick.market === "PTS" || pick.market === "PRA" || pick.market === "PR" || pick.market === "PA" ? 8 : 4;
      for (let d = -span; d <= span; d++) {
        const v = Math.round((pick.line + d) * 2) / 2;
        if (v >= 0.5) set.add(v);
      }
    }
    set.add(pick.line);
    if (pick.parlay_alt) set.add(pick.parlay_alt.line);
    return [...set].sort((a, b) => a - b);
  }, [compactCurve, pick.sim_curve, pick.line, pick.parlay_alt, pick.market]);

  const prob = line === pick.line && sliderSide === pick.side ? pick.p_model / 100 : probAt(pick, line, sliderSide, compactCurve);
  const fair = fairOddsFromProb(prob);

  const h5 = hits(games.slice(0, 5), pick.market, line, over);
  const h10 = hits(games.slice(0, 10), pick.market, line, over);
  const hS = hits(games, pick.market, line, over);
  const hR = hits(rivalGames, pick.market, line, over);

  const tb = track ? trackBadge(track) : null;
  const real = pick.line_source === "mercado";
  const injOf = (t: string) => data.injuries.filter((i) => i.team === t && ["OUT", "DOUBTFUL", "GTD"].includes(i.status));
  const injTeam = injOf(pick.team), injOpp = injOf(pick.opp);
  const yMax = Math.max(line, ...chart.map((c) => c.v), 1) * 1.15;
  const yTop = yMax > 20 ? Math.ceil(yMax / 5) * 5 : yMax > 6 ? Math.ceil(yMax / 2) * 2 : Math.ceil(yMax);

  const vol = pl?.tech?.shooting_volume ?? pick.tech_breakdown?.shooting_volume;
  const rebAll = pl?.tech?.rebounds_allowed ?? pick.tech_breakdown?.rebounds_allowed;
  const paceInfo = pl?.tech?.pace ?? pick.tech_breakdown?.pace;
  const teamH2h = pl?.team_h2h ?? pick.team_h2h;
  const vForm = pl?.venue_form ?? pick.venue_form;
  const oppVForm = pl?.opp_venue_form ?? pick.opp_venue_form;
  const myVenue = pick.home ? vForm?.home_season : vForm?.away_season;
  const oppVenue = pick.home ? oppVForm?.away_season : oppVForm?.home_season;
  const referees = pl?.referees ?? pick.referees;
  const standings = pl?.standings ?? pick.standings;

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
              L5: {pick.l5 ?? "—"} · L10: {pick.l10 ?? "—"} · Temp: {pick.season_avg ?? "—"} · {pick.min_s ?? "—"} min/juego
            </div>
          </div>
          <button className="btn" onClick={onClose}>✕</button>
        </div>
        {tb && <div className={`px-5 py-1.5 text-xs font-bold ${tb.c}`}>{tb.t}</div>}

        <div className="flex flex-col gap-4 p-5">
          {/* recomendación principal + percentiles Monte Carlo */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-navy-700 bg-navy-850 px-4 py-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Recomendación</div>
              <div className={`text-xl font-extrabold ${sideText(pick.side)}`}>{arrow(pick.side)} {SIDE_TXT[pick.side]} {pick.line} <span className="text-slate-200">{pick.market_label.toLowerCase()}</span></div>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                <span className={`rounded-full px-2 py-0.5 font-bold ${tierCls(pick.tier)}`}>{TIER_TXT[pick.tier]}</span>
                <span className="text-slate-300">{RISK_TXT[pick.risk]}</span>
                <span className="text-slate-500">·</span>
                <span className="text-slate-300">{real ? `${fmtOdds(pick.odds_dec, oddsMode)} en ${BOOK_TXT(pick.book)}` : "línea estimada"}</span>
                <span className="text-slate-500">·</span>
                <span className="text-slate-400">justo <b className="text-slate-200">{pick.fair_odds_dec.toFixed(2)} ({fmtAm(pick.fair_odds_am)})</b></span>
                {pick.floor_pick && <span className="text-sky-300">🛡 Piso</span>}
              </div>
            </div>
            <div className="text-right">
              <div className="text-4xl font-extrabold text-white">{pick.p_model.toFixed(0)}%</div>
              <div className="text-[11px] text-slate-400">probabilidad real</div>
            </div>
          </div>

          {/* Percentiles Monte Carlo + Consenso limpio / PM */}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <PctBox l="Piso P15" v={pick.sim_p15.toFixed(1)} />
            <PctBox l="Piso P20" v={pick.sim_p20.toFixed(1)} />
            <PctBox l="Mediana P50" v={pick.sim_p50.toFixed(1)} highlight />
            <PctBox l="Techo P80" v={pick.sim_p80.toFixed(1)} />
            <PctBox l="Proy. media" v={pick.proj.toFixed(1)} sub={`${pick.sim_n ?? 5000} sims`} />
          </div>

          {(pick.p_market != null || pick.pm_ref) && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-indigo-400/25 bg-indigo-500/10 px-3 py-2 text-xs text-indigo-100">
              <span className="font-bold">Consenso limpio (sin vig):</span>
              {pick.p_market != null && <span>Mercado: <b>{pick.p_market.toFixed(1)}%</b></span>}
              {pick.implied_novig != null && <span>No-vig casa: <b>{pick.implied_novig.toFixed(1)}%</b></span>}
              {pick.pm_ref && (
                <span>{pick.pm_ref.source} ({pick.pm_ref.line}): <b>{(100 * pick.pm_ref.p_over).toFixed(1)}% Over</b> · justo {pick.pm_ref.fair_over_dec.toFixed(2)}</span>
              )}
              <span className="ml-auto text-indigo-200/80">Modelo puro: {pick.p_stats.toFixed(1)}%</span>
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
              <div className="h-72">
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
            <div className="mt-2 grid grid-cols-4 gap-2 text-center">
              {([["Últimos 5", h5], ["Últimos 10", h10], ["Temporada", hS], [`Vs ${pick.opp}`, hR]] as [string, { h: number; n: number }][]).map(([l, x]) => (
                <div key={l} className="rounded-lg bg-navy-850 py-2">
                  <div className="text-base font-extrabold text-white">{x.n ? `${x.h}/${x.n}` : "—"}</div>
                  <div className="text-[11px] text-slate-400">{l}{x.n ? ` · ${pct(x.h, x.n)}%` : ""}</div>
                </div>
              ))}
            </div>
          </div>

          {/* BARRA MEJORADA "MUEVE LA LÍNEA" (simulación Monte Carlo + hits reales) */}
          <div className="rounded-xl border border-navy-700 bg-navy-850 px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="text-sm font-bold text-white">Mueve la línea</div>
              <div className="flex rounded-full border border-navy-700 p-0.5 text-[11px] font-semibold">
                <button onClick={() => setSliderSide("OVER")}
                  className={`rounded-full px-2.5 py-0.5 ${over ? "bg-emerald-400/20 text-emerald-200" : "text-slate-400 hover:text-white"}`}>
                  Más de
                </button>
                <button onClick={() => setSliderSide("UNDER")}
                  className={`rounded-full px-2.5 py-0.5 ${!over ? "bg-violet-400/20 text-violet-200" : "text-slate-400 hover:text-white"}`}>
                  Menos de
                </button>
              </div>
              <button onClick={() => { setSliderSide(pick.side); setLine(pick.line); }}
                className="rounded-full border border-sky-400/40 bg-sky-400/10 px-2.5 py-0.5 text-[11px] font-semibold text-sky-200 hover:bg-sky-400/20">
                Línea sugerida Derecha ({pick.line})
              </button>
              {pick.parlay_alt && (
                <button onClick={() => { setSliderSide("OVER"); setLine(pick.parlay_alt!.line); }}
                  className="rounded-full border border-emerald-400/40 bg-emerald-400/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-400/20">
                  Línea segura Parlay ({pick.parlay_alt.line} · {fmtOdds(pick.parlay_alt.odds_dec, oddsMode)})
                </button>
              )}
              <div className="ml-auto text-right">
                <span className={`text-lg font-extrabold ${sideText(sliderSide)}`}>{arrow(sliderSide)} {line}</span>
                <span className="ml-2 text-lg font-extrabold text-white">{(100 * prob).toFixed(1)}%</span>
                <span className="ml-2 font-mono text-xs text-slate-300">justo {fair.text}</span>
              </div>
            </div>
            <input type="range" className="mt-2 w-full accent-emerald-400" min={0} max={options.length - 1} step={1}
              value={Math.max(0, options.indexOf(line))} onChange={(e) => setLine(options[Number(e.target.value)])} />
            <div className="flex justify-between text-[10px] text-slate-500">
              {options.filter((_, idx) => options.length <= 14 || idx % 2 === 0 || idx === options.length - 1).map((o) => (
                <span key={o} className={o === pick.line ? "font-bold text-sky-300" : pick.parlay_alt?.line === o ? "font-bold text-emerald-300" : ""}>{o}</span>
              ))}
            </div>
            {!over && (
              <div className="mt-2 rounded bg-amber-400/10 px-2.5 py-1 text-[11px] text-amber-200">
                Aviso: algunas casas limitan o no ofrecen líneas alternas de “Menos de”. Verifica disponibilidad y momio en tu casa.
              </div>
            )}
          </div>

          {/* Por qué y Riesgos ordenados */}
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <div className="mb-1.5 text-sm font-bold text-white">Por qué (sentido común)</div>
              <ul className="flex flex-col gap-1.5 text-sm text-slate-300">
                {pick.reasons.map((r, i) => <li key={i} className="flex gap-2"><span className="text-sky-300">•</span><span>{r}</span></li>)}
              </ul>
            </div>
            <div>
              <div className="mb-1.5 text-sm font-bold text-white">Riesgos más altos (ordenados)</div>
              {pick.risks.length ? (
                <ul className="flex flex-col gap-1.5 text-sm text-slate-300">
                  {pick.risks.slice(0, 5).map((r, i) => (
                    <li key={i} className="flex gap-2">
                      <span className={r.sev === "alta" ? "text-amber-400 font-bold" : "text-slate-400"}>!</span>
                      <span>{r.label}</span>
                    </li>
                  ))}
                </ul>
              ) : <div className="text-sm text-slate-400">Sin riesgos relevantes.</div>}
            </div>
          </div>

          {/* DESGLOSE TÉCNICO SIEMPRE VISIBLE */}
          <div className="rounded-xl border border-navy-700 bg-navy-900 p-4">
            <div className="mb-2.5 text-sm font-bold text-white">Desglose técnico del partido y del jugador</div>
            <div className="grid gap-2 text-xs md:grid-cols-3">
              <Ctx t="Volumen de tiros (L5 / Temp)" v={vol ? `FGA ${vol.fga_l5}/${vol.fga_s} · 3PA ${vol.fg3a_l5}/${vol.fg3a_s} · FTA ${vol.fta_l5}/${vol.fta_s}` : "—"} />
              <Ctx t="Estabilidad de minutos" v={vol ? `${vol.min_l5} L5 · ${vol.min_l10} L10 · ${vol.min_s} temp (CV ${(vol.min_cv * 100).toFixed(0)}%)` : "—"} />
              <Ctx t="Ritmo del rival" v={paceInfo ? `${paceInfo.opp_pace} pos. (#${paceInfo.opp_pace_rank}/30) · L10 ${paceInfo.opp_pace_l10}` : "—"} />
              <Ctx t="Rebotes permitidos (1-30)" v={rebAll ? `Tot ${rebAll.reb} (#${rebAll.reb_rank}) · Of ${rebAll.oreb} (#${rebAll.oreb_rank}) · Def ${rebAll.dreb} (#${rebAll.dreb_rank})` : "—"} />
              <Ctx t={`Forma ${pick.team} (${pick.home ? "en casa" : "de visita"})`} v={myVenue ? `${myVenue.w}-${myVenue.l} (dif. ${myVenue.net > 0 ? "+" : ""}${myVenue.net}) · ${pick.form ? `L10 ${pick.form.w}-${pick.form.l}` : ""}` : "—"} />
              <Ctx t={`Forma ${pick.opp} (${pick.home ? "de visita" : "en casa"})`} v={oppVenue ? `${oppVenue.w}-${oppVenue.l} (dif. ${oppVenue.net > 0 ? "+" : ""}${oppVenue.net}) · ${pick.opp_form ? `L10 ${pick.opp_form.w}-${pick.opp_form.l}` : ""}` : "—"} />
              <Ctx t="H2H equipo vs rival" v={teamH2h?.n ? `${teamH2h.wins}-${teamH2h.losses} (${teamH2h.n} j.) · dif. ${teamH2h.avg_diff! > 0 ? "+" : ""}${teamH2h.avg_diff} · total ${teamH2h.avg_total}` : "Sin datos suficientes"} />
              <Ctx t="Árbitros asignados" v={referees ? `${referees.officials.join(", ")} · ${referees.label}` : "Aún sin publicación oficial"} />
              <Ctx t="Tabla / Fatiga / Viaje" v={[
                standings ? `#${standings.conf_rank} ${standings.conf} (${standings.wins}-${standings.losses})` : null,
                pick.b2b ? "B2B" : pick.three_in_four ? "3 en 4" : "descansado",
                pick.long_road_trip ? `gira #${pick.road_trip_len}` : null,
                pick.altitude ? `altitud (${pick.altitude_venue})` : null,
              ].filter(Boolean).join(" · ") || "—"} />
            </div>
            {(pick.blowout_pct > 0 || pick.foul_trouble_pct > 0) && (
              <div className="mt-2 text-[11px] text-slate-400">
                Riesgos simulados: paliza <b>{pick.blowout_pct.toFixed(0)}%</b> · problema de faltas (5+ PF) <b>{pick.foul_trouble_pct.toFixed(0)}%</b>
              </div>
            )}
          </div>

          {/* bajas y dudas */}
          <div>
            <div className="grid gap-2 md:grid-cols-2">
              <Inj team={pick.team} list={injTeam} noReport={!data.summary.injury_source} />
              <Inj team={pick.opp} list={injOpp} noReport={!data.summary.injury_source} />
            </div>
            {data.summary.injury_pdf && (
              <div className="mt-1 text-[11px] text-slate-500">
                Reporte oficial NBA de {pdfTime(data.summary.injury_pdf)} ·{" "}
                <a className="text-sky-300 hover:underline" href={data.summary.injury_pdf} target="_blank" rel="noreferrer">ver PDF</a>
              </div>
            )}
          </div>

          <details className="text-xs text-slate-400">
            <summary className="cursor-pointer select-none text-slate-300">Ver tabla detallada de factores</summary>
            <div className="mt-2 grid gap-x-4 gap-y-1 md:grid-cols-2">
              {pick.details.map(([k, v]) => <div key={k} className="flex gap-2"><span className="shrink-0 text-slate-500">{k}:</span><span className="text-slate-300">{v}</span></div>)}
            </div>
          </details>
        </div>
      </div>
    </div>
  );
}

function PctBox({ l, v, sub, highlight }: { l: string; v: string; sub?: string; highlight?: boolean }) {
  return (
    <div className={`rounded-lg px-3 py-2 text-center ${highlight ? "bg-sky-500/15 ring-1 ring-sky-400/40" : "bg-navy-850"}`}>
      <div className="text-[10px] uppercase tracking-wider text-slate-400">{l}</div>
      <div className="text-lg font-extrabold text-white">{v}</div>
      {sub && <div className="text-[10px] text-slate-500">{sub}</div>}
    </div>
  );
}

function Ctx({ t, v }: { t: string; v: string }) {
  return <div className="rounded-lg bg-navy-850 px-3 py-2"><div className="text-[10px] uppercase tracking-wider text-slate-500">{t}</div><div className="mt-0.5 text-slate-200">{v}</div></div>;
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

function pdfTime(url: string) {
  const m = url.match(/(\d{4})-(\d{2})-(\d{2})_(\d{2})_(\d{2})(AM|PM)/);
  return m ? `las ${m[4]}:${m[5]} ${m[6]} (hora del Este) del ${m[3]}/${m[2]}` : "hoy";
}
