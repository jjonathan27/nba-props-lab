import { useCallback, useEffect, useState } from "react";
import type { DayData, Pick, Status } from "./types";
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
  const [panel, setPanel] = useState<{ p: Pick; t?: TrackRow } | null>(null);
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

      <main className="mx-auto flex max-w-[1200px] flex-col gap-4 px-5 py-5">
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
            onOpen={(p, t) => setPanel({ p, t })} onOpenLines={() => setShowLines(true)}
            onSearchReal={() => run(() => api(`/api/lines/auto?date=${date}`, { method: "POST" }))}
            onTomorrow={() => { const t = new Date(`${date}T12:00:00Z`); t.setUTCDate(t.getUTCDate() + 1); setDate(t.toISOString().slice(0, 10)); }} />
        )}
      </main>

      {panel && data && <PlayerPanel pick={panel.p} track={panel.t} data={data} oddsMode={oddsMode} onClose={() => setPanel(null)} />}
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
    ["▲ Más de 24.5 puntos", "Gana si hace 25 o más. ▼ Menos de 24.5 gana si hace 24 o menos. Verde = “Más de”, morado = “Menos de”."],
    ["El orden de la lista", "Arriba van los picks con más probabilidad de cobrar: probabilidad del modelo, consistencia del jugador, cómo le va de local o de visita y la forma de los dos equipos. Los jugadores irregulares bajan a “Otras opciones”."],
    ["El porcentaje", "Probabilidad de que gane, mezclando nuestra estadística con lo que opinan las casas."],
    ["Muy recomendable / Recomendable", "Probabilidad y puntaje altos con riesgo controlado. “Muy recomendable” además exige riesgo bajo y jugador consistente."],
    ["Clic en un pick", "Abre su gráfica (últimos 5, últimos 10 o contra ese rival) y, en “Más de” de puntos, rebotes, asistencias o triples, una barra para mover la línea y ver al instante la nueva probabilidad."],
    ["🛡 Pick de piso", "Cumple aunque tenga un mal día: aun su 20% de peores partidos supera la línea."],
    ["Combinadas (puntos + rebotes…)", "Si un componente viene muy por encima de su rol (p. ej. rebotes de un anotador), la app lo marca: lo normal es que regrese a su nivel."],
    ["🎯 Combinada del día", "Los 3 mejores picks de partidos distintos y la probabilidad real de que salgan todos."],
    ["Resultados", "Los picks recomendados se guardan antes de cada partido con la línea de ese momento y se califican solos al terminar. Rojo solo significa “perdido”."],
    ["Automático", "Mientras la app esté abierta (aunque no veas la página) cada 10 minutos actualiza historial, lesionados, líneas reales, picks y resultados."],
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
