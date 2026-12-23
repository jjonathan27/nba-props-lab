import { useMemo, useState } from "react";
import type { DayData, Pick } from "../types";
import { arrow, COMBOS, decToAm, fmtAm, fmtOdds, SIDE_TXT, sideText, todayMx } from "../lib";
import PickRow, { TeamTag } from "./PickRow";
import { Score, type TrackRow, useTracker } from "./Tracker";

const STATS: [string, string][] = [
  ["ALL", "Todas"], ["PTS", "Puntos"], ["REB", "Rebotes"], ["AST", "Asistencias"], ["3PM", "Triples"], ["COMBO", "Combinadas"],
];

/** Un pick por jugador (o por jugador y estadística si filtras una), ordenados por probabilidad de cobrar. */
function select(data: DayData, q: string, stat: string, game: string, estimated: boolean, casino: string) {
  const qq = q.trim().toLowerCase();
  const onlyReal = data.summary.lines_real > 0 && !estimated;
  const rows = data.picks.filter((p) =>
    p.status !== "OUT" && (qq ? true : p.risk !== "ALTO") &&
    (!qq || p.player.toLowerCase().includes(qq) || p.team.toLowerCase().includes(qq) || p.opp.toLowerCase().includes(qq)) &&
    (!onlyReal || p.line_source === "mercado") &&
    (stat === "ALL" || p.market === stat || (stat === "COMBO" && COMBOS.has(p.market))) &&
    (game === "ALL" || [p.team, p.opp].sort().join("-") === game) &&
    (casino === "ALL" || (casino === "ONLY" ? p.casino?.length > 0 : !p.casino?.length)));
  const best = new Map<string, Pick>();
  for (const p of rows) {
    const k = stat === "ALL" ? String(p.player_id) : `${p.player_id}-${p.market}`;
    const cur = best.get(k);
    // igual que el seguimiento: primero lo recomendado, luego el de mayor probabilidad de cobrar
    const score = (x: Pick) => (x.tier !== "JUSTO" ? 1000 : 0) + x.rank_score;
    if (!cur || score(p) > score(cur)) best.set(k, p);
  }
  return [...best.values()].sort((a, b) => b.rank_score - a.rank_score);
}

function Combo({ picks, oddsMode, onOpen }: { picks: Pick[]; oddsMode: "am" | "dec"; onOpen: (p: Pick) => void }) {
  const legs: Pick[] = [];
  const games = new Set<string>();
  for (const p of picks) {
    if (p.tier === "JUSTO" || p.irregular) continue;
    const g = [p.team, p.opp].sort().join("-");
    if (games.has(g)) continue;
    games.add(g); legs.push(p);
    if (legs.length === 3) break;
  }
  if (legs.length < 2) return null;
  const prob = legs.reduce((a, p) => a * (p.p_model / 100), 1);
  const dec = legs.reduce((a, p) => a * p.odds_dec, 1);
  return (
    <div className="card p-4">
      <div className="mb-2 flex items-baseline gap-2">
        <div className="font-bold text-white">🎯 Combinada del día</div>
        <div className="text-xs text-slate-400">los {legs.length} mejores de partidos distintos</div>
      </div>
      <div className="flex flex-col gap-1">
        {legs.map((p) => (
          <button key={p.id} onClick={() => onOpen(p)} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-navy-850">
            <TeamTag t={p.team} />
            <span className="font-semibold text-white">{p.player}</span>
            <span className={`${sideText(p.side)} font-semibold`}>{arrow(p.side)} {SIDE_TXT[p.side]} {p.line} {p.market_label.toLowerCase()}</span>
            <span className="ml-auto font-mono text-xs text-slate-400">{p.p_model.toFixed(0)}% · {fmtOdds(p.odds_dec, oddsMode)}</span>
          </button>
        ))}
      </div>
      <div className="mt-2 flex items-center justify-between rounded-lg bg-navy-850 px-3 py-2 text-sm">
        <span className="text-slate-300">Probabilidad de que salgan todos</span>
        <span className="font-bold text-white">{(100 * prob).toFixed(0)}% <span className="font-normal text-slate-400">· paga ≈ {oddsMode === "am" ? fmtAm(decToAm(dec)) : `${dec.toFixed(2)}x`}</span></span>
      </div>
      <div className="mt-1 text-[11px] text-slate-500">Cada pick que agregas baja mucho la probabilidad: 10 picks de 60% salen juntos menos de 1 vez en 100.</div>
    </div>
  );
}

export default function PicksView({ data, date, oddsMode, onOpen, status, onSearchReal, onOpenLines, onTomorrow }: {
  data: DayData; date: string; oddsMode: "am" | "dec"; onOpen: (p: Pick, track?: TrackRow) => void;
  status: { lines_job?: any } | null; onSearchReal: () => void; onOpenLines: () => void; onTomorrow: () => void;
}) {
  const [q, setQ] = useState("");
  const [stat, setStat] = useState("ALL");
  const [game, setGame] = useState("ALL");
  const [estimated, setEstimated] = useState(false);
  const [more, setMore] = useState(false);
  const [casino, setCasino] = useState("ALL"); // filtro opcional: por defecto se ven todos
  const { day, byId } = useTracker(date, data.generated_at);
  const isToday = date === todayMx();
  const { day: yday } = useTracker(todayMx(-1), isToday ? data.generated_at : "off");
  const list = useMemo(() => select(data, q, stat, game, estimated, casino), [data, q, stat, game, estimated, casino]);
  const top = list.filter((p) => p.tier !== "JUSTO");
  const rest = list.filter((p) => p.tier === "JUSTO");
  const noReal = data.summary.lines_real === 0;
  const open = (p: Pick) => onOpen(p, byId.get(p.id));

  return (
    <div className="flex flex-col gap-4">
      {/* marcador: hoy y ayer */}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="card flex flex-wrap items-center gap-2 px-4 py-3">
          <div className="font-bold text-white">{isToday ? "Hoy" : date}</div>
          <div className="text-xs text-slate-400">{!day ? "cargando…" : day.rows.length ? `${day.rows.length} picks recomendados guardados antes de cada partido` : "aún sin picks guardados"}</div>
          {day?.rows.length ? <div className="ml-auto"><Score c={day.counts} compact /></div> : null}
        </div>
        {isToday && yday?.rows.length ? (
          <div className="card flex flex-wrap items-center gap-2 px-4 py-3">
            <div className="font-bold text-white">Ayer</div>
            <div className="text-xs text-slate-400">{yday.rows.length} picks</div>
            <div className="ml-auto"><Score c={yday.counts} compact /></div>
          </div>
        ) : null}
      </div>

      {noReal && !estimated && data.summary.games_pending === 0 ? (
        <div className="card flex flex-col gap-3 p-5">
          <div className="text-lg font-bold text-amber-200">Los partidos de esta fecha ya empezaron</div>
          <div className="text-sm text-slate-300">
            La app no guarda líneas en vivo (darían picks falsos), así que solo registra las líneas que encuentra <b>antes</b> de cada partido.
            Esta vez se abrió cuando los partidos ya habían empezado. Para los picks de mañana, deja la app abierta desde la mañana: busca las líneas y guarda los picks sola.
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" onClick={onTomorrow}>Ver la fecha de mañana</button>
            <button className="btn" onClick={() => setEstimated(true)}>Ver análisis con líneas estimadas</button>
          </div>
        </div>
      ) : noReal && !estimated ? (
        <div className="card flex flex-col gap-3 p-5">
          <div className="text-lg font-bold text-amber-200">{status?.lines_job?.running ? "Buscando líneas reales…" : "Todavía no hay líneas reales de hoy"}</div>
          <div className="text-sm text-slate-300">
            No tienes que hacer nada: la app las busca sola (cada hora en ESPN y cada 2 horas en SportsGameOdds; si aún no hay, reintenta a los 45 minutos).
            Las casas suelen publicarlas por la mañana el mismo día del partido.
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={status?.lines_job?.running} onClick={onSearchReal}>Buscar ahora</button>
            <button className="btn" onClick={onOpenLines}>Agregar llave / capturar mi casa</button>
            <button className="btn" onClick={() => setEstimated(true)}>Ver con líneas estimadas</button>
          </div>
        </div>
      ) : (
        <>
          {noReal && (
            <div className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
              Líneas estimadas por el modelo (no son de una casa). <button className="underline" onClick={() => setEstimated(false)}>Ocultar</button>
            </div>
          )}
          {!data.summary.injury_source && data.summary.games_pending > 0 && (
            <div className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs text-amber-200">
              No se pudo descargar el reporte de lesionados de hoy: ningún pick sale como “Muy recomendable” y conviene revisar las bajas en tu casa antes de apostar. La app lo reintenta cada 30 minutos.
            </div>
          )}
          <Combo picks={top} oddsMode={oddsMode} onOpen={open} />

          {/* filtros mínimos */}
          <div className="flex flex-wrap items-center gap-2">
            <input className="input w-56" placeholder="🔍 Jugador o equipo" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="flex flex-wrap gap-1">
              {STATS.map(([k, l]) => (
                <button key={k} onClick={() => setStat(k)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition ${stat === k ? "border-sky-400 bg-sky-400/15 text-sky-200" : "border-navy-700 text-slate-300 hover:border-slate-500"}`}>{l}</button>
              ))}
            </div>
            <select className="input text-xs" value={game} onChange={(e) => setGame(e.target.value)}>
              <option value="ALL">Todos los partidos</option>
              {data.games.map((g) => <option key={g.game_id} value={[g.home, g.away].sort().join("-")}>{g.away} @ {g.home}</option>)}
            </select>
            <select className="input text-xs" value={casino} onChange={(e) => setCasino(e.target.value)} title="Filtro opcional">
              <option value="ALL">Casinazo: mostrar todos</option>
              <option value="ONLY">Solo con riesgo de casinazo</option>
              <option value="NONE">Sin riesgo de casinazo</option>
            </select>
          </div>

          <div className="flex items-baseline gap-2">
            <h2 className="text-lg font-bold text-white">Picks recomendados</h2>
            <span className="text-xs text-slate-400">{top.length} · ordenados de mayor a menor probabilidad de cobrar</span>
          </div>
          {top.length ? (
            <div className="grid gap-2 xl:grid-cols-2">
              {top.map((p, i) => <PickRow key={p.id} p={p} n={i + 1} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={open} />)}
            </div>
          ) : <div className="card p-6 text-center text-sm text-slate-400">Ningún pick recomendado {q || stat !== "ALL" || game !== "ALL" ? "con estos filtros" : "por ahora"}.</div>}

          {rest.length > 0 && (
            <section className="flex flex-col gap-2">
              <button className="self-start text-sm font-semibold text-slate-300 hover:text-white" onClick={() => setMore(!more)}>
                {more ? "▾" : "▸"} Otras opciones ({rest.length}) <span className="font-normal text-slate-500">· menor seguridad o jugadores irregulares</span>
              </button>
              {more && (
                <div className="grid gap-2 xl:grid-cols-2">
                  {rest.slice(0, 40).map((p) => <PickRow key={p.id} p={p} oddsMode={oddsMode} onOpen={open} />)}
                </div>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
