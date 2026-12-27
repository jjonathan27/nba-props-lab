import type { CompactSimCurvePoint, GameLog, Side } from "./types";
import { MARKET_COL } from "./types";

// ------------------------------------------------------------------ API
export async function api<T>(path: string, opts?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail ?? msg; } catch { /* nada */ }
    throw new Error(msg);
  }
  return r.json();
}

// ------------------------------------------------------------------ momios (todo local, sin llamadas)
export const decToAm = (d: number) => (d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1)));
export const amToDec = (a: number) => (a > 0 ? 1 + a / 100 : 1 + 100 / Math.abs(a));
export const fmtAm = (a: number) => (a > 0 ? `+${a}` : `${a}`);
export const fmtOdds = (dec: number, mode: "am" | "dec") => (mode === "am" ? fmtAm(decToAm(dec)) : dec.toFixed(2));
export const fairOddsFromProb = (p: number) => {
  const c = clamp(p, 0.02, 0.98);
  const dec = 1 / c;
  return { dec, am: decToAm(dec), text: `${dec.toFixed(2)} (${fmtAm(decToAm(dec))})` };
};

// ------------------------------------------------------------------ distribuciones (espejo del backend)
function erf(x: number) {
  const s = Math.sign(x); x = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * x);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return s * y;
}
const ncdf = (z: number) => 0.5 * (1 + erf(z / Math.SQRT2));

function lgamma(z: number): number {
  const g = 7, c = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
    -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
  if (z < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * z)) - lgamma(1 - z);
  z -= 1; let x = c[0];
  for (let i = 1; i < g + 2; i++) x += c[i] / (z + i);
  const t = z + g + 0.5;
  return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(x);
}

function countPmf(mu: number, sd: number) {
  const v = Math.max(sd * sd, mu * 1.08);
  if (v <= mu * 1.0001) return (k: number) => Math.exp(k * Math.log(mu) - mu - lgamma(k + 1));
  const p = mu / v, n = (mu * mu) / (v - mu);
  return (k: number) => Math.exp(lgamma(k + n) - lgamma(n) - lgamma(k + 1) + n * Math.log(p) + k * Math.log(1 - p));
}

/** P(over), P(under), P(push) de la línea con la proyección y desviación del modelo. */
export function probs(mu: number, sd: number, line: number, discrete: boolean): [number, number, number] {
  mu = Math.max(mu, 0.05);
  const isInt = Math.abs(line - Math.round(line)) < 1e-9;
  if (discrete) {
    const pmf = countPmf(mu, sd);
    const cdf = (k: number) => { let s = 0; for (let i = 0; i <= k; i++) s += pmf(i); return Math.min(1, s); };
    if (isInt) { const L = Math.round(line); return [1 - cdf(L), cdf(L - 1), pmf(L)]; }
    const k = Math.floor(line); return [1 - cdf(k), cdf(k), 0];
  }
  sd = Math.max(sd, 0.5);
  if (isInt) {
    const L = Math.round(line);
    const o = 1 - ncdf((L + 0.5 - mu) / sd), u = ncdf((L - 0.5 - mu) / sd);
    return [o, u, Math.max(0, 1 - o - u)];
  }
  const k = Math.floor(line); const o = 1 - ncdf((k + 0.5 - mu) / sd); return [o, 1 - o, 0];
}

// ------------------------------------------------------------------ aciertos
export function hitStats(games: GameLog[], market: string, line: number, side: Side) {
  const col = MARKET_COL[market];
  const vals = games.map((g) => Number(g[col]));
  const hit = (v: number) => (side === "OVER" ? v > line : v < line);
  const rate = (arr: number[]) => ({ h: arr.filter(hit).length, n: arr.length });
  return { l5: rate(vals.slice(0, 5)), l10: rate(vals.slice(0, 10)), season: rate(vals) };
}

export const pct = (h: number, n: number) => (n ? Math.round((100 * h) / n) : 0);

// ------------------------------------------------------------------ selección
// ------------------------------------------------------------------ colores (rojo SOLO para perdidas)
export const SIDE_HEX = { OVER: "#34d399", UNDER: "#a78bfa" } as const;
export const sideText = (s: Side) => (s === "OVER" ? "text-emerald-300" : "text-violet-300");
export const sideBg = (s: Side) => (s === "OVER" ? "bg-emerald-400/10 text-emerald-300 ring-1 ring-emerald-400/30" : "bg-violet-400/10 text-violet-300 ring-1 ring-violet-400/30");
export const arrow = (s: Side) => (s === "OVER" ? "▲" : "▼");
export const tierCls = (t: string) =>
  t === "ÉLITE" ? "bg-sky-400 text-navy-950" : t === "SÓLIDO" ? "bg-sky-400/15 text-sky-200 ring-1 ring-sky-400/30" : "bg-navy-800 text-slate-300";

// ------------------------------------------------------------------ lenguaje claro
export const SIDE_TXT = { OVER: "Más de", UNDER: "Menos de" } as const;
export const TIER_TXT: Record<string, string> = { "ÉLITE": "Muy recomendable", "SÓLIDO": "Recomendable", JUSTO: "Regular" };
export const RISK_TXT: Record<string, string> = { BAJO: "Riesgo bajo", MEDIO: "Riesgo medio", ALTO: "Riesgo alto" };
export const STATUS_TXT: Record<string, string> = { OUT: "No juega", DOUBTFUL: "Duda seria", GTD: "En duda", PROBABLE: "Probable", ACTIVO: "Disponible" };
export const BOOK_TXT = (b: string | null) => !b ? "" : b === "estimado" ? "estimado" :
  ({ draftkings: "DraftKings", fanduel: "FanDuel", betmgm: "BetMGM", caesars: "Caesars", espnbet: "ESPN Bet",
     bovada: "Bovada", pinnacle: "Pinnacle", bet365: "bet365", fanatics: "Fanatics", prizepicks: "PrizePicks",
     unibet: "Unibet", betrivers: "BetRivers" } as Record<string, string>)[b.toLowerCase()] ?? b;
export const valueTxt = (ev: number) => (ev >= 3 ? { t: "Buen precio", c: "text-emerald-300" } : ev > -3 ? { t: "Precio justo", c: "text-slate-300" } : { t: "Precio caro", c: "text-amber-300" });
export const pickTitle = (p: { side: "OVER" | "UNDER"; line: number; market_label: string }) =>
  `${SIDE_TXT[p.side]} ${p.line} ${p.market_label.toLowerCase()}`;

export const COMBOS = new Set(["PRA", "PR", "PA", "RA"]);
/** Mercados con barra para mover la línea (solo "Más de"): paso y rango. */
export const SLIDER: Record<string, { step: number; range: number }> = {
  PTS: { step: 2, range: 10 }, REB: { step: 1, range: 4 }, AST: { step: 1, range: 4 }, "3PM": { step: 1, range: 4 },
};
export const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));

/** Probabilidad del pick en otra línea: usa la curva Monte Carlo compacta [line, p_over] si existe, con respaldo analítico. */
export function probAt(
  p: { proj: number; sd: number; discrete: boolean; line: number; side: Side; p_model: number; sim_curve?: { line: number; p_over: number; p_under: number }[] },
  line: number,
  sideOverride?: Side,
  compactCurve?: CompactSimCurvePoint[],
) {
  const s = sideOverride ?? p.side;
  if (compactCurve && compactCurve.length) {
    const exact = compactCurve.find((pt) => Math.abs(pt[0] - line) < 1e-6);
    if (exact) {
      const po = exact[1] / 100;
      return clamp(s === "OVER" ? po : 1 - po, 0.02, 0.98);
    }
    if (line <= compactCurve[0][0]) {
      const po = compactCurve[0][1] / 100;
      return clamp(s === "OVER" ? po : 1 - po, 0.02, 0.98);
    }
    const last = compactCurve[compactCurve.length - 1];
    if (line >= last[0]) {
      const po = last[1] / 100;
      return clamp(s === "OVER" ? po : 1 - po, 0.02, 0.98);
    }
    for (let i = 0; i < compactCurve.length - 1; i++) {
      const [la, pa] = compactCurve[i];
      const [lb, pb] = compactCurve[i + 1];
      if (line >= la && line <= lb) {
        const t = (line - la) / Math.max(1e-9, lb - la);
        const po = (pa + t * (pb - pa)) / 100;
        return clamp(s === "OVER" ? po : 1 - po, 0.02, 0.98);
      }
    }
  }
  if (p.sim_curve && p.sim_curve.length) {
    const exact = p.sim_curve.find((pt) => Math.abs(pt.line - line) < 1e-6);
    if (exact) return clamp((s === "OVER" ? exact.p_over : exact.p_under) / 100, 0.02, 0.98);
    // interpolación lineal entre los dos puntos más cercanos de la curva Monte Carlo
    const sorted = [...p.sim_curve].sort((a, b) => a.line - b.line);
    if (line <= sorted[0].line) return clamp((s === "OVER" ? sorted[0].p_over : sorted[0].p_under) / 100, 0.02, 0.98);
    if (line >= sorted[sorted.length - 1].line) {
      const last = sorted[sorted.length - 1];
      return clamp((s === "OVER" ? last.p_over : last.p_under) / 100, 0.02, 0.98);
    }
    for (let i = 0; i < sorted.length - 1; i++) {
      const a = sorted[i], b = sorted[i + 1];
      if (line >= a.line && line <= b.line) {
        const t = (line - a.line) / Math.max(1e-9, b.line - a.line);
        const pa = s === "OVER" ? a.p_over : a.p_under;
        const pb = s === "OVER" ? b.p_over : b.p_under;
        return clamp((pa + t * (pb - pa)) / 100, 0.02, 0.98);
      }
    }
  }
  const idx = s === "OVER" ? 0 : 1;
  const base = probs(p.proj, p.sd, p.line, p.discrete);
  const off = s === p.side ? p.p_model / 100 - base[idx] / Math.max(1e-9, 1 - base[2]) : 0;
  const now = probs(p.proj, p.sd, line, p.discrete);
  return clamp(now[idx] / Math.max(1e-9, 1 - now[2]) + off, 0.02, 0.98);
}

export const hm = (iso: string | null | undefined) => {
  if (!iso) return "";
  try { return new Intl.DateTimeFormat("es-MX", { hour: "numeric", minute: "2-digit", timeZone: "America/Mexico_City" }).format(new Date(iso)); }
  catch { return ""; }
};
export const shortDate = (d: string) => { const [, m, dd] = d.split("-"); return `${Number(dd)}/${Number(m)}`; };
export function todayMx(offsetDays = 0) {
  const t = new Date(Date.now() + offsetDays * 86400000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Mexico_City" }).format(t);
}
