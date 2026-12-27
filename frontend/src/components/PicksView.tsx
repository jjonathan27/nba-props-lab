import { useMemo, useState } from "react";
import type { DayData, ParlayPick, Pick, SafeParlay, Side } from "../types";
import { arrow, COMBOS, decToAm, fmtAm, fmtOdds, SIDE_TXT, sideText, todayMx } from "../lib";
import PickRow, { ParlayPickRow, TeamTag } from "./PickRow";
import { Score, type TrackRow, useTracker } from "./Tracker";

type ViewMode = "derechas" | "parlay" | "all";

const STATS: [string, string][] = [
  ["PTS", "Puntos"], ["REB", "Rebotes"], ["AST", "Asistencias"], ["3PM", "Triples"], ["COMBO", "Combinadas"],
];

function matchesStats(market: string, selected: string[]) {
  if (selected.length === 0) return true;
  if (selected.includes(market)) return true;
  if (selected.includes("COMBO") && COMBOS.has(market)) return true;
  return false;
}

type SideFilter = "ALL" | Side;

function selectDerechas(data: DayData, q: string, selectedStats: string[], game: string, includeEstimated: boolean, sideFilter: SideFilter) {
  const qq = q.trim().toLowerCase();
  const onlyReal = data.summary.lines_real > 0 && !includeEstimated;
  const rows = data.picks.filter((p) =>
    p.status !== "OUT" && (qq ? true : p.risk !== "ALTO") &&
    (!qq || p.player.toLowerCase().includes(qq) || p.team.toLowerCase().includes(qq) || p.opp.toLowerCase().includes(qq)) &&
    (!onlyReal || p.line_source === "mercado") &&
    matchesStats(p.market, selectedStats) &&
    (sideFilter === "ALL" || p.side === sideFilter) &&
    (game === "ALL" || [p.team, p.opp].sort().join("-") === game));
  const bestByMarket = new Map<string, Pick>();
  const tierBoost = (x: Pick) => (x.tier !== "JUSTO" ? 1 : 0);
  for (const p of rows) {
    const k = `${p.player_id}-${p.market}`;
    const cur = bestByMarket.get(k);
    if (!cur || tierBoost(p) > tierBoost(cur) || (tierBoost(p) === tierBoost(cur) && (p.p_model > cur.p_model || (p.p_model === cur.p_model && p.rank_score > cur.rank_score)))) {
      bestByMarket.set(k, p);
    }
  }
  const deduped = [...bestByMarket.values()];
  const recommended = deduped.filter((p) => p.tier !== "JUSTO");
  const recPlayers = new Set(recommended.map((p) => p.player_id));
  const restRaw = deduped.filter((p) => p.tier === "JUSTO");
  let rest: Pick[];
  if (selectedStats.length > 0) {
    rest = restRaw;
  } else {
    const bestRest = new Map<number, Pick>();
    for (const p of restRaw) {
      if (recPlayers.has(p.player_id)) continue;
      const cur = bestRest.get(p.player_id);
      if (!cur || p.p_model > cur.p_model || (p.p_model === cur.p_model && p.rank_score > cur.rank_score)) {
        bestRest.set(p.player_id, p);
      }
    }
    rest = [...bestRest.values()];
  }
  return [...recommended, ...rest].sort((a, b) => b.p_model - a.p_model || b.rank_score - a.rank_score);
}

function selectAllBoard(data: DayData, q: string, selectedStats: string[], game: string, includeEstimated: boolean, sideFilter: SideFilter) {
  const qq = q.trim().toLowerCase();
  const onlyReal = data.summary.lines_real > 0 && !includeEstimated;
  return data.picks
    .filter((p) =>
      p.status !== "OUT" &&
      (!qq || p.player.toLowerCase().includes(qq) || p.team.toLowerCase().includes(qq) || p.opp.toLowerCase().includes(qq)) &&
      (!onlyReal || p.line_source === "mercado") &&
      matchesStats(p.market, selectedStats) &&
      (sideFilter === "ALL" || p.side === sideFilter) &&
      (game === "ALL" || [p.team, p.opp].sort().join("-") === game))
    .sort((a, b) => b.p_model - a.p_model || b.rank_score - a.rank_score);
}

function selectParlay(
  data: DayData,
  q: string,
  selectedStats: string[],
  game: string,
  includeEstimated: boolean,
  minOdds: number,
  maxOdds: number,
) {
  const qq = q.trim().toLowerCase();
  const onlyReal = data.summary.lines_real > 0 && !includeEstimated;
  const hasRealAlts = (data.parlay_picks ?? []).some((p) => p.is_real_alt);
  const rows = (data.parlay_picks ?? []).filter((p) =>
    p.status !== "OUT" && (qq ? true : p.risk !== "ALTO") &&
    p.odds_dec >= minOdds && p.odds_dec <= maxOdds &&
    (!qq || p.player.toLowerCase().includes(qq) || p.team.toLowerCase().includes(qq) || p.opp.toLowerCase().includes(qq)) &&
    (!onlyReal || (hasRealAlts ? p.is_real_alt : (p.is_real_alt || p.parent_line_source === "mercado"))) &&
    matchesStats(p.market, selectedStats) &&
    (game === "ALL" || [p.team, p.opp].sort().join("-") === game));
  const bestByMarket = new Map<string, ParlayPick>();
  const tierBoost = (x: ParlayPick) => (x.tier !== "JUSTO" ? 1 : 0);
  for (const p of rows) {
    const k = `${p.player_id}-${p.market}`;
    const cur = bestByMarket.get(k);
    if (!cur || tierBoost(p) > tierBoost(cur) || (tierBoost(p) === tierBoost(cur) && (p.p_model > cur.p_model || (p.p_model === cur.p_model && p.parlay_score > cur.parlay_score)))) {
      bestByMarket.set(k, p);
    }
  }
  const deduped = [...bestByMarket.values()];
  const recommended = deduped.filter((p) => p.tier !== "JUSTO");
  const recPlayers = new Set(recommended.map((p) => p.player_id));
  const restRaw = deduped.filter((p) => p.tier === "JUSTO");
  let rest: ParlayPick[];
  if (selectedStats.length > 0) {
    rest = restRaw;
  } else {
    const bestRest = new Map<number, ParlayPick>();
    for (const p of restRaw) {
      if (recPlayers.has(p.player_id)) continue;
      const cur = bestRest.get(p.player_id);
      if (!cur || p.p_model > cur.p_model || (p.p_model === cur.p_model && p.parlay_score > cur.parlay_score)) {
        bestRest.set(p.player_id, p);
      }
    }
    rest = [...bestRest.values()];
  }
  return [...recommended, ...rest].sort((a, b) => b.p_model - a.p_model || b.parlay_score - a.parlay_score);
}

function buildLiveSafeParlay(picks: ParlayPick[], targetLo = 2.0, targetHi = 3.0): SafeParlay | null {
  const eligible = picks.filter((x) => x.tier !== "JUSTO" && x.status === "ACTIVO" && x.risk !== "ALTO" && !x.irregular && x.parlay_score >= 60 && x.p_model >= 68);
  if (eligible.length < 2) return null;
  const legs: ParlayPick[] = [];
  const used = new Set<string>();
  let comb = 1;
  for (const c of eligible) {
    const gk = [c.team, c.opp].sort().join("-");
    if (used.has(gk)) continue;
    const next = comb * c.odds_dec;
    if (legs.length >= 2 && next > targetHi + 0.15) continue;
    legs.push(c); used.add(gk); comb = next;
    if (legs.length >= 2 && comb >= targetLo && (legs.length >= 3 || comb >= 2.35)) break;
    if (legs.length >= 4) break;
  }
  if (legs.length < 2) return null;
  const joint = legs.reduce((a, x) => a * (x.p_model / 100), 1);
  const imp = legs.reduce((a, x) => a * (1 / x.odds_dec), 1);
  return {
    legs: legs.map((lg) => ({
      id: lg.id, player_id: lg.player_id, player: lg.player, team: lg.team, opp: lg.opp, home: lg.home,
      market: lg.market, market_label: lg.market_label, line: lg.line, std_line: lg.std_line,
      odds_dec: lg.odds_dec, odds_am: lg.odds_am, p_model: lg.p_model, implied: lg.implied,
      parlay_score: lg.parlay_score, is_real_alt: lg.is_real_alt, top_risk: lg.top_risk, parent_id: lg.parent_id,
    })),
    combined_dec: Number(comb.toFixed(3)),
    combined_am: decToAm(comb),
    joint_prob: Number((100 * joint).toFixed(1)),
    implied_joint_prob: Number((100 * imp).toFixed(1)),
    ev_pct: Number((100 * (joint * comb - 1)).toFixed(1)),
  };
}

function SafeParlayCard({
  parlay, oddsMode, onOpenLeg,
}: {
  parlay: SafeParlay | null; oddsMode: "am" | "dec"; onOpenLeg: (parentId: string, line: number) => void;
}) {
  if (!parlay || parlay.legs.length < 2) return null;
  return (
    <div className="card border-emerald-500/25 bg-gradient-to-br from-navy-900 to-emerald-950/20 p-5">
      <div className="mb-3 flex flex-wrap items-baseline gap-2">
        <div className="text-[15px] font-bold text-white">🛡 Combinada Segura Sugerida</div>
        <div className="text-xs text-slate-400">
          {parlay.legs.length} patas de partidos distintos
        </div>
        <div className="ml-auto flex items-baseline gap-2">
          <span className="text-xs text-slate-400">Prob. total <b className="text-white">{parlay.joint_prob.toFixed(0)}%</b></span>
          <span className="rounded-lg bg-emerald-400/15 px-2.5 py-1 font-mono text-sm font-extrabold text-emerald-300">
            {oddsMode === "am" ? fmtAm(parlay.combined_am) : `${parlay.combined_dec.toFixed(2)}x`}
          </span>
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        {parlay.legs.map((lg) => (
          <button key={lg.id} onClick={() => onOpenLeg(lg.parent_id, lg.line)}
            title={lg.top_risk ? `Riesgo: ${lg.top_risk}` : undefined}
            className="flex flex-wrap items-center gap-2.5 rounded-xl bg-navy-850/75 px-3.5 py-2.5 text-left text-sm transition hover:bg-navy-800">
            <TeamTag t={lg.team} />
            <span className="font-semibold text-white">{lg.player}</span>
            <span className="font-medium text-emerald-300">▲ Más de {lg.line} {lg.market_label.toLowerCase()}</span>
            <span className="ml-auto font-mono text-xs text-slate-300">
              {lg.p_model.toFixed(0)}% · <b className="text-white">{fmtOdds(lg.odds_dec, oddsMode)}</b>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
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
    <div className="card p-5">
      <div className="mb-3 flex flex-wrap items-baseline gap-2">
        <div className="text-[15px] font-bold text-white">Combinada sugerida del día</div>
        <div className="text-xs text-slate-400">{legs.length} partidos distintos</div>
        <div className="ml-auto flex items-baseline gap-2">
          <span className="text-xs text-slate-400">Prob. total <b className="text-white">{(100 * prob).toFixed(0)}%</b></span>
          <span className="rounded-lg bg-sky-400/15 px-2.5 py-1 font-mono text-sm font-extrabold text-sky-300">
            {oddsMode === "am" ? fmtAm(decToAm(dec)) : `${dec.toFixed(2)}x`}
          </span>
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        {legs.map((p) => (
          <button key={p.id} onClick={() => onOpen(p)} className="flex items-center gap-2.5 rounded-xl bg-navy-850/75 px-3.5 py-2.5 text-left text-sm transition hover:bg-navy-800">
            <TeamTag t={p.team} />
            <span className="font-semibold text-white">{p.player}</span>
            <span className={`${sideText(p.side)} font-medium`}>{arrow(p.side)} {SIDE_TXT[p.side]} {p.line} {p.market_label.toLowerCase()}</span>
            <span className="ml-auto font-mono text-xs text-slate-300">{p.p_model.toFixed(0)}% · <b className="text-white">{fmtOdds(p.odds_dec, oddsMode)}</b></span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default function PicksView({ data, date, oddsMode, onOpen, status, onSearchReal, onOpenLines, onTomorrow }: {
  data: DayData; date: string; oddsMode: "am" | "dec";
  onOpen: (p: Pick, track?: TrackRow, opts?: { initialLine?: number; initialSide?: Side; fromParlay?: boolean }) => void;
  status: { lines_job?: any } | null; onSearchReal: () => void; onOpenLines: () => void; onTomorrow: () => void;
}) {
  const [viewMode, setViewMode] = useState<ViewMode>("derechas");
  const [q, setQ] = useState("");
  const [selectedStats, setSelectedStats] = useState<string[]>([]);
  const [sideFilter, setSideFilter] = useState<SideFilter>("ALL");
  const [game, setGame] = useState("ALL");
  const [includeEstimated, setIncludeEstimated] = useState(false);
  const [more, setMore] = useState(false);
  const [moreParlay, setMoreParlay] = useState(false);
  const [minOdds, setMinOdds] = useState(data.parlay_config?.min_odds ?? 1.30);
  const [maxOdds, setMaxOdds] = useState(data.parlay_config?.max_odds ?? 1.75);

  const { day, byId } = useTracker(date, data.generated_at, "all");
  const isToday = date === todayMx();
  const { day: yday } = useTracker(todayMx(-1), isToday ? data.generated_at : "off", "all");

  const toggleStat = (k: string) => {
    setSelectedStats((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k]));
  };

  const derechasList = useMemo(() => selectDerechas(data, q, selectedStats, game, includeEstimated, sideFilter), [data, q, selectedStats, game, includeEstimated, sideFilter]);
  const allBoardList = useMemo(() => selectAllBoard(data, q, selectedStats, game, includeEstimated, sideFilter), [data, q, selectedStats, game, includeEstimated, sideFilter]);
  const parlayList = useMemo(
    () => selectParlay(data, q, selectedStats, game, includeEstimated, minOdds, maxOdds),
    [data, q, selectedStats, game, includeEstimated, minOdds, maxOdds],
  );
  const safeParlay = useMemo(() => {
    const isDefault = q === "" && selectedStats.length === 0 && game === "ALL" && Math.abs(minOdds - 1.30) < 0.01 && Math.abs(maxOdds - 1.75) < 0.01 && !includeEstimated;
    if (isDefault && data.safe_parlay) return data.safe_parlay;
    return buildLiveSafeParlay(parlayList);
  }, [data.safe_parlay, parlayList, q, selectedStats, game, minOdds, maxOdds, includeEstimated]);

  const top = derechasList.filter((p) => p.tier !== "JUSTO");
  const rest = derechasList.filter((p) => p.tier === "JUSTO");
  const parlayTop = parlayList.filter((p) => p.tier !== "JUSTO");
  const parlayRest = parlayList.filter((p) => p.tier === "JUSTO");
  const noReal = data.summary.lines_real === 0;
  const hasFilters = q.trim() !== "" || selectedStats.length > 0 || sideFilter !== "ALL" || game !== "ALL" || includeEstimated;
  const availableStats = viewMode === "parlay" ? STATS.filter(([k]) => k !== "COMBO") : STATS;

  const open = (p: Pick) => onOpen(p, byId.get(p.id));
  const openParlayLeg = (parentId: string, line: number) => {
    const found = data.picks.find((x) => x.id === parentId);
    if (found) onOpen(found, byId.get(`${parentId}-baja`), { initialLine: line, initialSide: "OVER", fromParlay: true });
  };
  const openParlay = (pp: ParlayPick) => {
    const found = data.picks.find((x) => x.id === pp.parent_id);
    if (found) onOpen(found, byId.get(pp.id) ?? byId.get(`${pp.parent_id}-baja`), { initialLine: pp.line, initialSide: "OVER", fromParlay: true });
  };

  return (
    <div className="flex flex-col gap-5">
      {/* Franja compacta de resumen */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="font-bold text-white">{isToday ? "Hoy" : date}</span>
          <span className="text-slate-400">
            {data.summary.games} partidos
            {day?.rows.length ? ` · ${day.rows.length} guardados` : ""}
          </span>
          {day?.rows.length ? <Score c={day.counts} compact /> : null}
        </div>
        {isToday && yday?.rows.length ? (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <span>Ayer:</span>
            <Score c={yday.counts} compact />
          </div>
        ) : null}
      </div>

      {noReal && !includeEstimated && data.summary.games_pending === 0 ? (
        <div className="card flex flex-col gap-3 p-6">
          <div className="text-lg font-bold text-amber-200">Los partidos de esta fecha ya empezaron</div>
          <div className="text-sm text-slate-300">
            La app solo guarda líneas previas al inicio de cada partido para evitar datos en vivo.
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" onClick={onTomorrow}>Ver la fecha de mañana</button>
            <button className="btn" onClick={() => setIncludeEstimated(true)}>Ver análisis con líneas estimadas</button>
          </div>
        </div>
      ) : noReal && !includeEstimated ? (
        <div className="card flex flex-col gap-3 p-6">
          <div className="text-lg font-bold text-amber-200">{status?.lines_job?.running ? "Buscando líneas reales…" : "Todavía no hay líneas reales de hoy"}</div>
          <div className="text-sm text-slate-300">
            La app las busca sola cada hora. Mientras tanto puedes explorar con líneas estimadas.
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={status?.lines_job?.running} onClick={onSearchReal}>Buscar ahora</button>
            <button className="btn" onClick={onOpenLines}>Agregar llave / capturar mi casa</button>
            <button className="btn" onClick={() => setIncludeEstimated(true)}>Ver con líneas estimadas</button>
          </div>
        </div>
      ) : (
        <>
          {noReal && (
            <div className="rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-2 text-xs text-amber-200">
              Mostrando líneas estimadas (no son de una casa). <button className="underline" onClick={() => setIncludeEstimated(false)}>Ocultar</button>
            </div>
          )}

          {/* Selector principal limpio */}
          <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-white/[0.08] bg-navy-900 p-1.5">
            {([
              ["derechas", "Derechas", `${top.length} recomendadas · ${derechasList.length} en tablero`],
              ["parlay", "Líneas bajas (1.30+)", `${parlayTop.length} recomendadas · ${parlayList.length} en tablero`],
              ["all", "Todo el tablero", `${allBoardList.length} props`],
            ] as [ViewMode, string, string][]).map(([k, title, sub]) => (
              <button key={k} onClick={() => setViewMode(k)}
                className={`flex min-w-[160px] flex-1 flex-col rounded-xl px-4 py-2.5 text-left transition ${
                  viewMode === k
                    ? (k === "parlay"
                      ? "bg-emerald-500/15 text-emerald-100 ring-1 ring-emerald-400/40"
                      : "bg-sky-500/15 text-sky-100 ring-1 ring-sky-400/40")
                    : "text-slate-400 hover:bg-navy-850 hover:text-slate-200"
                }`}>
                <span className="text-sm font-bold">{title}</span>
                <span className="text-[11px] opacity-75">{sub}</span>
              </button>
            ))}
          </div>

          {/* Barra de filtros ordenada (con selección múltiple de estadísticas) */}
          <div className="card flex flex-col gap-3 p-4">
            <div className="flex flex-wrap items-center gap-2.5">
              <input className="input w-full sm:w-64" placeholder="Buscar jugador o equipo…" value={q} onChange={(e) => setQ(e.target.value)} />
              <select className="input text-xs" value={game} onChange={(e) => setGame(e.target.value)}>
                <option value="ALL">Todos los partidos</option>
                {data.games.map((g) => <option key={g.game_id} value={[g.home, g.away].sort().join("-")}>{g.away} @ {g.home}</option>)}
              </select>
              {viewMode !== "parlay" && (
                <div className="flex rounded-xl border border-white/[0.09] bg-navy-850/90 p-0.5 text-xs font-semibold">
                  {([["ALL", "Todos"], ["OVER", "▲ Más de"], ["UNDER", "▼ Menos de"]] as [SideFilter, string][]).map(([k, lbl]) => (
                    <button key={k} onClick={() => setSideFilter(k)}
                      className={`rounded-lg px-2.5 py-1 transition ${
                        sideFilter === k
                          ? (k === "OVER" ? "bg-emerald-500/20 text-emerald-200" : k === "UNDER" ? "bg-violet-500/20 text-violet-200" : "bg-sky-500/20 text-sky-100")
                          : "text-slate-400 hover:text-slate-200"
                      }`}>
                      {lbl}
                    </button>
                  ))}
                </div>
              )}
              {viewMode === "parlay" && (
                <div className="flex items-center gap-1.5 rounded-xl border border-white/[0.09] bg-navy-850/90 px-3 py-1.5 text-xs text-slate-300">
                  <span>Cuota:</span>
                  <input type="number" step="0.05" min="1.20" max="2.50" value={minOdds}
                    onChange={(e) => setMinOdds(Math.max(1.2, Number(e.target.value) || 1.3))}
                    className="w-12 rounded bg-navy-900 px-1 py-0.5 text-center font-mono text-white outline-none" />
                  <span className="text-slate-500">—</span>
                  <input type="number" step="0.05" min="1.30" max="3.00" value={maxOdds}
                    onChange={(e) => setMaxOdds(Math.max(minOdds, Number(e.target.value) || 1.75))}
                    className="w-12 rounded bg-navy-900 px-1 py-0.5 text-center font-mono text-white outline-none" />
                </div>
              )}
              {data.summary.lines_estimated > 0 && data.summary.lines_real > 0 && (
                <button onClick={() => setIncludeEstimated(!includeEstimated)}
                  className={`rounded-xl border px-3 py-2 text-xs font-medium transition ${
                    includeEstimated ? "border-amber-400/40 bg-amber-400/15 text-amber-200" : "border-white/[0.09] text-slate-400 hover:text-slate-200"
                  }`}>
                  {includeEstimated ? "✓ Incluyendo estimadas" : "+ Incluir estimadas"}
                </button>
              )}
              {hasFilters && (
                <button onClick={() => { setQ(""); setSelectedStats([]); setSideFilter("ALL"); setGame("ALL"); setIncludeEstimated(false); }}
                  className="ml-auto text-xs font-medium text-slate-400 hover:text-white">
                  Limpiar filtros
                </button>
              )}
            </div>

            {/* Selección múltiple de estadísticas */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 text-[11px] font-medium text-slate-500">Estadísticas:</span>
              <button onClick={() => setSelectedStats([])}
                className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                  selectedStats.length === 0
                    ? "border-sky-400/60 bg-sky-400/15 text-sky-200"
                    : "border-white/[0.08] text-slate-400 hover:border-white/20 hover:text-slate-200"
                }`}>
                Todas
              </button>
              {availableStats.map(([k, l]) => {
                const active = selectedStats.includes(k);
                return (
                  <button key={k} onClick={() => toggleStat(k)}
                    className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                      active
                        ? "border-sky-400/60 bg-sky-400/20 text-sky-100"
                        : "border-white/[0.08] text-slate-400 hover:border-white/20 hover:text-slate-200"
                    }`}>
                    {active ? "✓ " : ""}{l}
                  </button>
                );
              })}
              {selectedStats.length > 0 && (
                <span className="ml-2 text-[11px] text-slate-500">
                  puedes marcar varias a la vez
                </span>
              )}
            </div>
          </div>

          {/* MODO 1: DERECHAS */}
          {viewMode === "derechas" && (
            <>
              <Combo picks={top} oddsMode={oddsMode} onOpen={open} />
              <div className="flex items-baseline gap-2 px-1">
                <h2 className="text-lg font-bold text-white">Recomendadas</h2>
                <span className="text-xs text-slate-400">{top.length} · de mayor a menor probabilidad</span>
              </div>
              {top.length ? (
                <div className="grid gap-3 xl:grid-cols-2">
                  {top.map((p, i) => <PickRow key={p.id} p={p} n={i + 1} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={open} />)}
                </div>
              ) : (
                <div className="card p-8 text-center text-sm text-slate-400">
                  No hay picks recomendados con estos filtros.
                </div>
              )}

              {rest.length > 0 && (
                <section className="flex flex-col gap-3">
                  <button className="self-start px-1 text-sm font-semibold text-slate-300 transition hover:text-white" onClick={() => setMore(!more)}>
                    {more ? "▾" : "▸"} Resto del tablero ({rest.length})
                  </button>
                  {more && (
                    <div className="grid gap-3 xl:grid-cols-2">
                      {rest.map((p) => <PickRow key={p.id} p={p} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={open} />)}
                    </div>
                  )}
                </section>
              )}
            </>
          )}

          {/* MODO 2: LÍNEAS BAJAS (1.30+) */}
          {viewMode === "parlay" && (
            <>
              <SafeParlayCard parlay={safeParlay} oddsMode={oddsMode} onOpenLeg={openParlayLeg} />
              <div className="flex items-baseline gap-2 px-1">
                <h2 className="text-lg font-bold text-white">Recomendadas para Parlay</h2>
                <span className="text-xs text-slate-400">{parlayTop.length} · de mayor a menor probabilidad</span>
              </div>
              {parlayTop.length ? (
                <div className="grid gap-3 xl:grid-cols-2">
                  {parlayTop.map((p, i) => (
                    <ParlayPickRow key={p.id} p={p} n={i + 1} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={openParlay} />
                  ))}
                </div>
              ) : (
                <div className="card p-8 text-center text-sm text-slate-400">
                  No hay líneas bajas recomendadas en el rango {minOdds.toFixed(2)}–{maxOdds.toFixed(2)} con estos filtros.
                </div>
              )}

              {parlayRest.length > 0 && (
                <section className="flex flex-col gap-3">
                  <button className="self-start px-1 text-sm font-semibold text-slate-300 transition hover:text-white" onClick={() => setMoreParlay(!moreParlay)}>
                    {moreParlay ? "▾" : "▸"} Otras líneas bajas del tablero ({parlayRest.length})
                  </button>
                  {moreParlay && (
                    <div className="grid gap-3 xl:grid-cols-2">
                      {parlayRest.map((p) => (
                        <ParlayPickRow key={p.id} p={p} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={openParlay} />
                      ))}
                    </div>
                  )}
                </section>
              )}
            </>
          )}

          {/* MODO 3: TODO EL TABLERO */}
          {viewMode === "all" && (
            <>
              <div className="flex items-baseline gap-2 px-1">
                <h2 className="text-lg font-bold text-white">Todo el tablero</h2>
                <span className="text-xs text-slate-400">{allBoardList.length} props · de mayor a menor probabilidad</span>
              </div>
              <div className="grid gap-3 xl:grid-cols-2">
                {allBoardList.map((p, i) => <PickRow key={p.id} p={p} n={i + 1} oddsMode={oddsMode} track={byId.get(p.id)} onOpen={open} />)}
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
