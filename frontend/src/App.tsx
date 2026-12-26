import { useCallback, useEffect, useState } from "react";
import type { DayData, Pick, Side, Status } from "./types";
import { api, hm, todayMx } from "./lib";
import PicksView from "./components/PicksView";
import PlayerPanel from "./components/PlayerPanel";
import LinesManager from "./components/LinesManager";
import Results from "./components/Results";
import type { TrackRow } from "./components/Tracker";

const TABS = [["picks", "Picks"], ["results", "Resultados"]] as const;

export default function App() {
  const [date, setDate] = useState(todayMx());
  const [data, setData] = useState<DayData | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("picks");
  const [oddsMode, setOddsMode] = useState<"am" | "dec">(() => (localStorage.getItem("odds") as "am" | "dec") || "am");
  const [showLines, setShowLines] = useState(false);
  const [panel, setPanel] = useState<{ p: Pick; t?: TrackRow; initialLine?: number; initialSide?: Side; fromParlay?: boolean } | null>(null);
  const [menu, setMenu] = useState(false);
  const [help, setHelp] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const [d, s] = await Promise.all([api<DayData>(`/api/day?date=${date}`), api<Status>("/api/status")]);
      setData(d); setStatus(s);
    } catch (e) { setError((e as Error).message); }
    setLoading(false);
  }, [date]);

  useEffect(() => { load(); }, [load]);
  // al abrir: si hoy ya no queda ningún partido por jugarse, muestra la jornada de mañana
  const [autoNext, setAutoNext] = useState(true);
  useEffect(() => {
    if (!autoNext || !data || date !== todayMx()) return;
    setAutoNext(false);
    if (data.summary.games_pending === 0) setDate(todayMx(1));
  }, [data, date, autoNext]);
  // la app trabaja sola en segundo plano; la página solo se refresca para mostrar lo nuevo
  useEffect(() => { const t = setInterval(load, 10 * 60 * 1000); return () => clearInterval(t); }, [load]);
  useEffect(() => { try { localStorage.setItem("odds", oddsMode); } catch { /* sin almacenamiento */ } }, [oddsMode]);

  const bgRunning = !!(status?.history_job?.running || status?.lines_job?.running);
  useEffect(() => {
    if (!bgRunning) return;
    const t = setInterval(async () => {
      try {
        const s = await api<Status>("/api/status");
        setStatus(s);
        if (!s.history_job?.running && !s.lines_job?.running) { clearInterval(t); load(); }
      } catch { /* servidor ocupado */ }
    }, 4000);
    return () => clearInterval(t);
  }, [bgRunning, load]);

  const run = async (fn: () => Promise<unknown>) => {
    try { await fn(); setStatus(await api<Status>("/api/status")); } catch (e) { setError((e as Error).message); }
  };
  const s = data?.summary;
  const hist = status?.history_job;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-navy-700 bg-navy-950/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-3 px-5 py-3">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-xl bg-sky-500/15 text-lg ring-1 ring-sky-400/30">🏀</div>
            <div className="font-extrabold tracking-tight text-white">NBA Props Lab</div>
          </div>
          <nav className="ml-2 flex rounded-full border border-navy-700 p-0.5">
            {TABS.map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)}
                className={`rounded-full px-4 py-1.5 text-sm font-semibold transition ${tab === k ? "bg-sky-400 text-navy-950" : "text-slate-300 hover:text-white"}`}>{label}</button>
            ))}
          </nav>
          {tab === "picks" && <input type="date" className="input" value={date} onChange={(e) => setDate(e.target.value)} />}
          <AutoPill status={status} />
          <div className="ml-auto flex items-center gap-2">
            <button className="btn" onClick={() => setHelp(true)}>?</button>
            <div className="relative">
              <button className="btn" onClick={() => setMenu(!menu)}>⚙</button>
              {menu && (
                <div className="card absolute right-0 mt-2 flex w-72 flex-col gap-1 p-2 text-sm shadow-2xl" onMouseLeave={() => setMenu(false)}>
                  <MenuItem title="Líneas de las casas" sub="Llaves, descargas y captura manual" onClick={() => { setShowLines(true); setMenu(false); }} />
                  <MenuItem title="Buscar líneas ahora" sub={`${status?.lines_today ?? 0} líneas reales guardadas hoy`}
                    onClick={() => { run(() => api(`/api/lines/auto?date=${date}`, { method: "POST" })); setMenu(false); }} />
                  <MenuItem title="Actualizar lesionados y Vegas" sub={s?.injury_source ? `${s.injury_source} · ${hm(s.injury_updated)}` : "Sin reporte aún"}
                    onClick={() => { run(async () => { await api(`/api/day/refresh?date=${date}`, { method: "POST" }); await load(); }); setMenu(false); }} />
                  <MenuItem title="Actualizar historial y resultados" sub={`${s?.history_games ?? 0} partidos guardados`} disabled={!!hist?.running}
                    onClick={() => { run(() => api("/api/history/update", { method: "POST" })); setMenu(false); }} />
                  <MenuItem title={`Momios: ${oddsMode === "am" ? "americanos (-110)" : "decimales (1.91)"}`} sub="Clic para cambiar"
                    onClick={() => setOddsMode(oddsMode === "am" ? "dec" : "am")} />
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto flex max-w-[1200px] flex-col gap-5 px-5 py-6">
        {error && <div className="rounded-lg border border-amber-400/50 bg-amber-400/10 px-4 py-2 text-sm text-amber-100">⚠ {error}</div>}
        {status && !status.demo && status.history_last && status.history_last < todayMx(-1) && !hist?.running && (
          <div className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-4 py-2 text-sm text-amber-100">
            Las estadísticas llegan hasta el {status.history_last}: faltan los partidos más recientes porque ESPN no está respondiendo.
            La app lo reintenta sola cada hora; en cuanto responda se ponen al día los promedios y las gráficas.
          </div>
        )}
        {hist?.running && <div className="rounded-lg border border-sky-400/30 bg-sky-400/10 px-4 py-2 text-sm text-sky-100">⏳ Actualizando historial: {hist.progress || "descargando partidos…"}</div>}
        {tab === "results" && <Results today={todayMx()} />}
        {tab === "picks" && loading && !data && <div className="py-20 text-center text-slate-400">Calculando los picks del día…</div>}
        {tab === "picks" && data && data.summary.games === 0 && (
          <div className="card p-8 text-center text-slate-300">
            {hist?.running ? "Descargando datos… la primera vez tarda unos minutos."
              : data.summary.history_games === 0 ? <>Aún no hay datos. Se descargan solos al abrir la app; si no empieza, usa <b>⚙ → Actualizar historial</b>.</>
                : <>No hay partidos de NBA el {date}. Elige otra fecha.</>}
          </div>
        )}
        {tab === "picks" && data && data.summary.games > 0 && (
          <PicksView data={data} date={date} oddsMode={oddsMode} status={status}
            onOpen={(p, t, opts) => setPanel({ p, t, ...opts })} onOpenLines={() => setShowLines(true)}
            onSearchReal={() => run(() => api(`/api/lines/auto?date=${date}`, { method: "POST" }))}
            onTomorrow={() => { const t = new Date(`${date}T12:00:00Z`); t.setUTCDate(t.getUTCDate() + 1); setDate(t.toISOString().slice(0, 10)); }} />
        )}
      </main>

      {panel && data && (
        <PlayerPanel
          pick={panel.p}
          track={panel.t}
          data={data}
          oddsMode={oddsMode}
          initialLine={panel.initialLine}
          initialSide={panel.initialSide}
          fromParlay={panel.fromParlay}
          onClose={() => setPanel(null)}
        />
      )}
      {showLines && data && status && <LinesManager date={date} data={data} status={status} onClose={() => setShowLines(false)} onChanged={load} />}
      {help && <Help onClose={() => setHelp(false)} />}
    </div>
  );
}

function AutoPill({ status }: { status: Status | null }) {
  if (!status) return null;
  if (status.demo) return <span className="rounded-full bg-amber-400/15 px-3 py-1 text-xs text-amber-200">Modo demo</span>;
  const ap = status.autopilot;
  const busy = status.lines_job?.running ? "buscando líneas…" : status.history_job?.running ? "actualizando historial…" : null;
  return (
    <span className="hidden items-center gap-2 rounded-full border border-navy-700 px-3 py-1 text-xs text-slate-300 md:flex"
      title="La app se actualiza sola cada 10 minutos mientras esté abierta: historial, lesionados, líneas reales y resultados.">
      <span className={`h-2 w-2 rounded-full ${ap?.error ? "bg-amber-400" : "bg-emerald-400"}`} />
      {busy ?? (ap?.at ? `Automático · revisado ${hm(ap.at)}` : "Automático · arrancando…")}
      <span className="text-slate-500">· {status.lines_today} líneas hoy</span>
    </span>
  );
}

function MenuItem({ title, sub, onClick, disabled }: { title: string; sub?: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button disabled={disabled} onClick={onClick} className="rounded-lg px-3 py-2 text-left hover:bg-navy-800">
      <div className="font-semibold text-slate-100">{title}</div>{sub && <div className="text-[11px] text-slate-400">{sub}</div>}
    </button>
  );
}

function Help({ onClose }: { onClose: () => void }) {
  const items: [string, string][] = [
    ["Simulador Monte Carlo (5,000 iteraciones)", "Simula ritmo, minutos (con riesgo de paliza y faltas), volumen de tiros y producción coherente para simples y combinadas (PRA, PR, PA, RA), exponiendo percentiles reales (P15, P20, P50, P80) y momio justo."],
    ["Derechas (Alto Valor)", "Evalúa líneas estándar priorizando ventaja real (+EV vs. consenso sin vig y Prediction Markets como Polymarket/Kalshi), estabilidad de minutos y volumen de tiros."],
    ["Líneas bajas para Parlays (1.30+)", "Busca escalones seguros desde momio decimal 1.30 hasta 1.75 (configurable), calificados por Puntaje de Seguridad: piso real P15/P20, cumplimiento L5/L10/Temporada, estabilidad y bajo riesgo."],
    ["🛡 Combinada Segura Sugerida", "Arma 2 a 4 patas de partidos distintos con cuota combinada objetivo (~2.00–3.00), mostrando probabilidad conjunta real y el riesgo más alto de cada pata."],
    ["Barra “Mueve la línea”", "Ajusta cualquier línea en pasos de .5 en tiempo real con la curva simulada, aciertos históricos (L5, L10, Temporada, Rival), momio justo decimal/americano y botones rápidos para Derecha y Parlay (1.30+)."],
    ["Contexto NBA ampliado", "Incluye forma local en casa / visitante fuera, H2H de equipo, tabla de posiciones/importancia, terna arbitral oficial (faltas/TL), gira larga de visita, altitud (DEN/UTA) y rebotes ofensivos/defensivos permitidos."],
    ["Resultados por modo", "El seguimiento antes de cada partido y la calificación automática ahora muestran métricas separadas para Derechas y Líneas bajas (1.30+)."],
    ["Automático", "Mientras la app esté abierta (aunque no veas la página) actualiza historial, lesionados, árbitros, líneas reales, picks y resultados cada 10 minutos."],
  ];
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4" onClick={onClose}>
      <div className="card max-h-[88vh] w-full max-w-2xl overflow-auto p-6" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center"><div className="text-xl font-bold">¿Cómo leer esto?</div><button className="btn ml-auto" onClick={onClose}>Cerrar</button></div>
        <div className="flex flex-col gap-3">
          {items.map(([k, v]) => <div key={k}><div className="font-semibold text-sky-300">{k}</div><div className="text-sm text-slate-300">{v}</div></div>)}
        </div>
        <div className="mt-5 rounded-lg border border-amber-400/40 bg-amber-400/10 p-3 text-xs text-amber-100">
          Es una herramienta de análisis: ninguna apuesta es segura. Apuesta solo lo que estés dispuesto a perder.
        </div>
      </div>
    </div>
  );
}
