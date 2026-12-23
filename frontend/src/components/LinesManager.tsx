import { useEffect, useState } from "react";
import type { DayData, Status } from "../types";
import { api } from "../lib";

const SOURCES = [
  { k: "sgo", label: "SportsGameOdds", desc: "Principal · gratis (2,500 objetos/mes)" },
  { k: "espn", label: "ESPN / DraftKings", desc: "Respaldo · gratis, sin llave (experimental)" },
  { k: "oddsapi", label: "The Odds API", desc: "Créditos · solo bajo demanda" },
  { k: "manual", label: "Captura manual", desc: "Tu casa (Caliente, Codere…) · $0" },
] as const;

interface Plan { ok: boolean; message?: string; games?: number; cost?: number; unit?: string; note?: string; remaining?: string | null }

export default function LinesManager({ date, data, status, onClose, onChanged }: {
  date: string; data: DayData; status: Status; onClose: () => void; onChanged: () => void;
}) {
  const [source, setSource] = useState<(typeof SOURCES)[number]["k"]>("sgo");
  const [markets, setMarkets] = useState<string[]>(Object.keys(data.markets));
  const [games, setGames] = useState<string[]>(data.games.map((g) => `${g.away}@${g.home}`));
  const [plan, setPlan] = useState<Plan | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stored, setStored] = useState<{ count: number; summary: { source: string; market: string; n: number }[] } | null>(null);
  const [manual, setManual] = useState("");
  const [fmt, setFmt] = useState<"american" | "decimal">("american");
  const [book, setBook] = useState("Caliente");
  const [sgoKey, setSgoKey] = useState("");
  const [oddsKey, setOddsKey] = useState("");
  const [keys, setKeys] = useState(status.keys);
  const saveKeys = async () => {
    try {
      const r = await api<{ sgo: boolean; oddsapi: boolean }>("/api/settings/keys", { method: "POST", body: JSON.stringify({ SGO_API_KEY: sgoKey, ODDS_API_KEY: oddsKey }) });
      setKeys({ ...keys, ...r }); setSgoKey(""); setOddsKey("");
      setMsg("✔ Llaves guardadas en .env. Si agregaste la de SportsGameOdds, la app ya puede bajar líneas reales gratis.");
      if (r.sgo) { await api(`/api/lines/auto?date=${date}`, { method: "POST" }); onChanged(); }
    } catch (e) { setMsg(`✖ ${(e as Error).message}`); }
  };

  const loadStored = () => api<typeof stored>(`/api/lines?date=${date}`).then(setStored).catch(() => {});
  useEffect(() => { loadStored(); }, [date]); // eslint-disable-line

  // costo estimado: nunca descarga nada, solo calcula
  useEffect(() => {
    setPlan(null);
    if (source === "manual") return;
    const allGames = games.length === data.games.length;
    api<Plan>(`/api/lines/plan?date=${date}&source=${source}&markets=${markets.join(",")}&games=${allGames ? "" : games.join(",")}`)
      .then(setPlan).catch((e) => setPlan({ ok: false, message: e.message }));
  }, [source, markets, games, date, data.games.length, keys.sgo, keys.oddsapi]);

  const toggle = (arr: string[], v: string, set: (x: string[]) => void) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  const fetchLines = async () => {
    setBusy(true); setMsg(null);
    try {
      const res = await api<{ saved: number; remaining?: string }>("/api/lines/fetch", {
        method: "POST",
        body: JSON.stringify({ date, source, markets, games: games.map((g) => { const [a, h] = g.split("@"); return [h, a]; }) }),
      });
      setMsg(`✔ ${res.saved} líneas guardadas y combinadas con lo ya descargado hoy.${res.remaining ? ` Créditos restantes: ${res.remaining}` : ""}`);
      loadStored(); onChanged();
    } catch (e) { setMsg(`✖ ${(e as Error).message}`); }
    setBusy(false);
  };

  const saveManual = async () => {
    // formato por renglón: Jugador, Mercado, Línea, Momio Over, Momio Under
    const rows = manual.split("\n").map((l) => l.split(/[,;\t]/).map((x) => x.trim())).filter((r) => r.length >= 3 && r[0])
      .map(([player, market, line, over, under]) => ({ player, market: market.toUpperCase(), line: parseFloat(line), over, under, book }));
    if (!rows.length) { setMsg("✖ No se detectaron renglones válidos."); return; }
    setBusy(true);
    try {
      const res = await api<{ saved: number }>("/api/lines/manual", { method: "POST", body: JSON.stringify({ date, format: fmt, rows }) });
      setMsg(`✔ ${res.saved} líneas manuales guardadas (tienen prioridad sobre las de API).`); setManual(""); loadStored(); onChanged();
    } catch (e) { setMsg(`✖ ${(e as Error).message}`); }
    setBusy(false);
  };

  const clear = async (src?: string) => {
    await api(`/api/lines?date=${date}${src ? `&source=${src}` : ""}`, { method: "DELETE" });
    loadStored(); onChanged();
  };

  const keyMissing = (source === "sgo" && !keys.sgo) || (source === "oddsapi" && !keys.oddsapi);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4" onClick={onClose}>
      <div className="card max-h-[90vh] w-full max-w-3xl overflow-auto p-5" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center">
          <div>
            <div className="text-lg font-bold">Líneas de mercado · {date}</div>
            <div className="text-xs text-slate-400">Las líneas gratis (ESPN y SportsGameOdds) se descargan solas. Aquí puedes forzar una descarga, usar The Odds API (con costo a la vista) o capturar tu casa.</div>
          </div>
          <button className="btn ml-auto" onClick={onClose}>Cerrar</button>
        </div>

        <div className="mb-4 rounded-lg border border-navy-700 bg-navy-850 p-3">
          <div className="label mb-2">Llaves (se guardan en tu .env local)</div>
          <div className="grid gap-2 md:grid-cols-[1fr_1fr_auto]">
            <input className="input" placeholder={keys.sgo ? "SportsGameOdds ✔ configurada" : "Llave SportsGameOdds (gratis)"} value={sgoKey} onChange={(e) => setSgoKey(e.target.value)} />
            <input className="input" placeholder={keys.oddsapi ? "The Odds API ✔ configurada" : "Llave The Odds API (opcional)"} value={oddsKey} onChange={(e) => setOddsKey(e.target.value)} />
            <button className="btn-primary" disabled={!sgoKey && !oddsKey} onClick={saveKeys}>Guardar</button>
          </div>
          <div className="mt-1.5 text-[11px] text-slate-400">Crea tu llave gratuita en sportsgameodds.com (plan Amateur, sin tarjeta). Con ella la app baja líneas reales sola cada 2 horas (o a los 45 min si aún no había).</div>
        </div>

        <div className="mb-4 grid grid-cols-2 gap-2 md:grid-cols-4">
          {SOURCES.map((s) => (
            <button key={s.k} onClick={() => setSource(s.k)}
              className={`rounded-lg border p-2.5 text-left ${source === s.k ? "border-sky-500 bg-sky-500/10" : "border-navy-700 bg-navy-850"}`}>
              <div className="text-sm font-semibold">{s.label}</div><div className="text-[11px] text-slate-400">{s.desc}</div>
            </button>
          ))}
        </div>

        {source !== "manual" ? (
          <>
            <div className="mb-3">
              <div className="label mb-1.5">Mercados</div>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(data.markets).map(([k, v]) => (
                  <button key={k} onClick={() => toggle(markets, k, setMarkets)} className={`btn text-xs ${markets.includes(k) ? "border-sky-500 text-sky-300" : "opacity-60"}`}>{k} · {v}</button>
                ))}
              </div>
            </div>
            <div className="mb-4">
              <div className="label mb-1.5">Partidos</div>
              <div className="flex flex-wrap gap-1.5">
                {data.games.map((g) => { const k = `${g.away}@${g.home}`; return (
                  <button key={k} onClick={() => toggle(games, k, setGames)} className={`btn text-xs ${games.includes(k) ? "border-sky-500 text-sky-300" : "opacity-60"}`}>{g.away} @ {g.home}</button>
                ); })}
              </div>
            </div>
            <div className="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
              {keyMissing ? <span className="text-amber-200">Falta la llave de esta fuente en el archivo <code>.env</code> (ver README).</span>
                : !plan ? "Calculando costo…"
                : !plan.ok ? <span className="text-rose-200">{plan.message}</span>
                : <>
                  <div className="font-semibold text-amber-200">Costo estimado: {plan.cost} {plan.unit} · {plan.games} partido(s) × {markets.length} mercado(s)</div>
                  <div className="text-xs text-amber-100/80">{plan.note}{plan.remaining ? ` · Restantes: ${plan.remaining}` : ""}</div>
                </>}
            </div>
            <button className="btn-primary" disabled={busy || keyMissing || !plan?.ok || !markets.length || !games.length} onClick={fetchLines}>
              {busy ? "Descargando…" : "Confirmar y descargar"}
            </button>
          </>
        ) : (
          <div className="flex flex-col gap-2">
            <div className="text-xs text-slate-400">Un renglón por línea: <code>Jugador, Mercado, Línea, Momio Over, Momio Under</code> · Mercados: PTS REB AST 3PM PRA PR PA RA</div>
            <textarea className="input h-40 font-mono text-xs" value={manual} onChange={(e) => setManual(e.target.value)}
              placeholder={"Shai Gilgeous-Alexander, PTS, 31.5, -115, -105\nJalen Brunson, PA, 33.5, -110, -110"} />
            <div className="flex flex-wrap items-center gap-2">
              <input className="input w-40" value={book} onChange={(e) => setBook(e.target.value)} placeholder="Casa" />
              <select className="input" value={fmt} onChange={(e) => setFmt(e.target.value as "american" | "decimal")}>
                <option value="american">Momios americanos</option><option value="decimal">Momios decimales</option>
              </select>
              <button className="btn-primary" disabled={busy} onClick={saveManual}>Guardar líneas</button>
            </div>
          </div>
        )}

        {msg && <div className="mt-3 text-sm">{msg}</div>}

        <div className="mt-5 border-t border-navy-700 pt-3">
          <div className="mb-1.5 flex items-center"><span className="label">Guardado para esta fecha ({stored?.count ?? 0})</span>
            {!!stored?.count && <button className="btn ml-auto text-xs" onClick={() => clear()}>Borrar todas</button>}</div>
          <div className="flex flex-wrap gap-1.5 text-xs">
            {stored?.summary.map((s) => <span key={s.source + s.market} className="chip bg-navy-800 text-slate-300">{s.source} · {s.market}: {s.n}</span>)}
            {!stored?.count && <span className="text-slate-500">Nada todavía: el modelo usa líneas estimadas.</span>}
          </div>
          <div className="mt-3 flex items-center gap-2 text-xs text-slate-400">
            <button className="btn text-xs" disabled={busy} onClick={async () => {
              setBusy(true);
              try {
                const r = await api<Record<string, { n: number; mae_calibrado?: number }>>("/api/calibrate", { method: "POST" });
                const ok = Object.entries(r).filter(([, v]) => v.n >= 30).map(([k, v]) => `${k} (n=${v.n}, error ${v.mae_calibrado})`);
                setMsg(ok.length ? `✔ Estimador calibrado: ${ok.join(" · ")}` : "Aún no hay 30 líneas reales por mercado para calibrar.");
                onChanged();
              } catch (e) { setMsg(`✖ ${(e as Error).message}`); }
              setBusy(false);
            }}>Recalibrar estimador de líneas</button>
            <span>Usa todas las líneas reales guardadas (mín. 30 por mercado).</span>
          </div>
        </div>
      </div>
    </div>
  );
}
