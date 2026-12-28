"""Simulador Monte Carlo vectorizado con NumPy (mínimo 5,000 iteraciones, reproducible).

Simula por jugador y partido:
  1) Entorno (ritmo combinado + Vegas + tendencia arbitral)
  2) Minutos reales (media/varianza + recorte por paliza + problema de faltas + bajas)
  3) Volumen de tiros (FGA, 3PA, FTA) y producción base (PTS, REB, AST, 3PM)
  4) Combinadas coherentes (PRA, PR, PA, RA) sumando las simulaciones base.
"""
from __future__ import annotations

import hashlib
import math

import numpy as np
import pandas as pd

from .dist import SD_PRIOR_K, decimal_to_american

BASE_STATS = ("pts", "reb", "ast", "fg3m")


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _gamma_poisson(rng: np.random.Generator, mu: np.ndarray, overdisp: float) -> np.ndarray:
    """Distribución binomial negativa (Gamma-Poisson) vectorizada con varianza controlada."""
    mu = np.maximum(mu, 0.0)
    if overdisp <= 1.02:
        return rng.poisson(mu).astype(float)
    # Var = mu * overdisp -> Var = mu + mu^2 / r => r = mu / (overdisp - 1)
    r = np.maximum(mu / (overdisp - 1.0), 0.25)
    scale = overdisp - 1.0
    lam = rng.gamma(shape=r, scale=scale)
    return rng.poisson(np.maximum(lam, 0.0)).astype(float)


def _beta_rate(rng: np.random.Generator, mean_p: float, strength: float, n: int) -> np.ndarray:
    p = _clip(mean_p, 0.02, 0.96)
    a = max(0.5, p * strength)
    b = max(0.5, (1.0 - p) * strength)
    return rng.beta(a, b, size=n)


def _cond_overdispersion(vals: np.ndarray, min_arr: np.ndarray, market: str) -> float:
    """Razón varianza/media condicional (descuenta la varianza ya aportada por minutos y ritmo)."""
    prior_map = {"PTS": 1.25, "REB": 1.15, "AST": 1.20, "3PM": 1.10}
    prior = prior_map.get(market, 1.18)
    n = len(vals)
    if n < 3:
        return prior
    m = float(np.nanmean(vals))
    if m <= 0.3:
        return prior
    v = float(np.nanvar(vals, ddof=1))
    min_cv_src = (
        float(np.nanstd(min_arr, ddof=1) / max(float(np.nanmean(min_arr)), 1.0))
        if len(min_arr) >= 3 else 0.12
    )
    var_cond = max(m * 1.02, v - (m ** 2) * (min_cv_src ** 2 + 0.045 ** 2))
    emp = _clip(var_cond / m, 1.02, 2.4)
    w = n / (n + 10.0)
    return w * emp + (1.0 - w) * prior


def _seed_for(date_iso: str, player_id: int) -> int:
    digest = hashlib.sha256(f"{date_iso}:{int(player_id)}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def simulate_player(
    *,
    date_iso: str,
    player_id: int,
    cur: pd.DataFrame,
    prev: pd.DataFrame | None,
    proj_by_stat: dict[str, float],
    min_s: float,
    min_l5: float,
    min_l10: float,
    min_sd: float,
    f_vac_min: float = 1.0,
    pace_factor: float = 1.0,
    vegas_pts_factor: float = 1.0,
    ref_foul_factor: float = 1.0,
    ref_total_factor: float = 1.0,
    spread_abs: float | None = None,
    opp_outs_min: float = 0.0,
    net_gap: float | None = None,
    pf_s: float = 2.2,
    opp_fta_rank: int = 15,
    f_fat: float = 1.0,
    n_sims: int = 5000,
) -> dict:
    """Ejecuta N simulaciones coherentes para todos los mercados del jugador."""
    N = max(5000, int(n_sims))
    rng = np.random.default_rng(_seed_for(date_iso, player_id))

    src = cur if len(cur) >= 6 or prev is None or prev.empty else pd.concat([cur, prev.head(12 - len(cur))])
    min_arr = np.maximum(src["min"].to_numpy(dtype=float), 1.0)
    tot_min = max(float(min_arr.sum()), 1.0)

    def rate(col: str, fallback: float) -> float:
        if col not in src.columns:
            return fallback
        return max(0.0, float(src[col].sum()) / tot_min)

    # 1) Entorno del partido (ritmo + total/Vegas + tendencia arbitral)
    env_pace = np.clip(rng.normal(pace_factor * ref_total_factor, 0.045, N), 0.82, 1.20)
    env_score = np.clip(rng.normal(vegas_pts_factor, 0.055, N), 0.80, 1.22)

    # 2) Minutos con varianza real + recorte por paliza + recorte por faltas
    m_base = 0.28 * min_l5 + 0.30 * min_l10 + 0.42 * min_s
    min_mu = _clip(m_base * _clip(f_vac_min, 0.94, 1.12), 6.0, 40.0)
    prior_min_sd = max(2.2, 0.14 * min_mu)
    if not math.isnan(min_sd) and len(cur) >= 3:
        w_m = len(cur) / (len(cur) + 6.0)
        min_sd_eff = _clip(w_m * min_sd + (1.0 - w_m) * prior_min_sd, 2.0, 7.5)
    else:
        min_sd_eff = prior_min_sd

    sim_min = np.clip(rng.normal(min_mu, min_sd_eff, N), 4.0, 45.0)

    # Probabilidad de paliza graduada (spread alto y/o rival con demasiadas bajas)
    p_blow = 0.0
    if min_mu >= 23.0:
        eff_spread = spread_abs
        if eff_spread is None and opp_outs_min >= 75.0:
            eff_spread = 9.0 + min(8.0, (opp_outs_min - 65.0) * 0.09)
        elif eff_spread is not None and opp_outs_min >= 90.0:
            eff_spread = max(eff_spread, 12.5)
        if eff_spread is not None and eff_spread > 13.5:
            p_blow = _clip(0.22 + (eff_spread - 13.5) * 0.075, 0.22, 0.58)
            cut_lo, cut_hi = 0.16, 0.34
        elif eff_spread is not None and eff_spread > 9.5:
            p_blow = _clip((eff_spread - 9.5) * 0.055, 0.0, 0.22)
            cut_lo, cut_hi = 0.11, 0.25
        elif eff_spread is None and net_gap is not None:
            p_blow = _clip((net_gap - 10.5) * 0.018, 0.0, 0.20)
            cut_lo, cut_hi = 0.10, 0.24
        else:
            cut_lo, cut_hi = 0.10, 0.24
    if p_blow > 0.0:
        hit_blow = rng.random(N) < p_blow
        if hit_blow.any():
            cut = rng.uniform(cut_lo, cut_hi, size=int(hit_blow.sum()))
            sim_min[hit_blow] *= (1.0 - cut)

    # Probabilidad de foul trouble (árbitros estrictos + pf_s alto + rival que saca TL)
    opp_pf_mult = 1.08 if opp_fta_rank <= 8 else (1.03 if opp_fta_rank <= 14 else 1.0)
    lam_pf = np.maximum(0.35, pf_s * (sim_min / max(min_s, 10.0)) * ref_foul_factor * opp_pf_mult)
    sim_pf = rng.poisson(lam_pf)
    foul_hit = sim_pf >= 5
    if foul_hit.any():
        cut_pf = rng.uniform(0.10, 0.22, size=int(foul_hit.sum()))
        sim_min[foul_hit] *= (1.0 - cut_pf)

    sim_min = np.clip(sim_min, 4.0, 48.0)
    min_ratio = sim_min / max(float(sim_min.mean()), 1.0)
    # Solo descontar el EXCESO de recorte respecto al histórico normal (~1.5%) para evitar doble castigo a los OVER
    baseline_loss = 0.015
    raw_haircut = float(sim_min.mean()) / max(min_mu, 1.0)
    haircut_ratio = _clip(raw_haircut / (1.0 - baseline_loss), 0.90, 1.03)
    if abs(haircut_ratio - 1.0) < 0.012:
        haircut_ratio = 1.0

    # 3) Volumen de tiros (FGA, 3PA, FTA) coherente con minutos y entorno
    r_fga = rate("fga", 0.30)
    r_fg3a = rate("fg3a", 0.10)
    r_fta = rate("fta", 0.07)
    share_3 = _clip(r_fg3a / max(r_fga, 0.05), 0.0, 0.85)

    # Tasas de acierto encogidas suavemente hacia la media de liga
    fga_tot = float(src["fga"].sum()) if "fga" in src.columns else 0.0
    fg3a_tot = float(src["fg3a"].sum()) if "fg3a" in src.columns else 0.0
    fg3m_tot = float(src["fg3m"].sum()) if "fg3m" in src.columns else 0.0
    fta_tot = float(src["fta"].sum()) if "fta" in src.columns else 0.0
    pts_tot = float(src["pts"].sum()) if "pts" in src.columns else 0.0

    p_3p = (fg3m_tot + 20.0 * 0.36) / (fg3a_tot + 20.0)
    p_ft = 0.78
    fg2a_tot = max(0.0, fga_tot - fg3a_tot)
    fg2m_est = max(0.0, (pts_tot - 3.0 * fg3m_tot - p_ft * fta_tot) / 2.0)
    p_2p = _clip((fg2m_est + 25.0 * 0.52) / (fg2a_tot + 25.0), 0.34, 0.72)

    mu_fga = np.maximum(0.2, r_fga * sim_min * env_pace * f_fat)
    sim_fga = np.rint(_gamma_poisson(rng, mu_fga, 1.18)).astype(int)
    p_share_3 = _beta_rate(rng, share_3, 24.0, N)
    sim_fg3a = rng.binomial(sim_fga, p_share_3)
    sim_fg2a = np.maximum(0, sim_fga - sim_fg3a)

    mu_fta = np.maximum(0.05, r_fta * sim_min * env_pace * ref_foul_factor)
    sim_fta = np.rint(_gamma_poisson(rng, mu_fta, 1.25)).astype(int)

    # Ajusta suavemente la tasa de 3P antes de simular para que 3PM sea coherente con PTS
    target_3pm = max(0.05, proj_by_stat.get("fg3m", r_fga * share_3 * min_mu * p_3p) * haircut_ratio)
    exp_3pm = max(0.05, r_fga * share_3 * min_mu * pace_factor * f_fat * p_3p)
    p_3p_eff = _clip(p_3p * _clip(target_3pm / exp_3pm, 0.78, 1.25), 0.06, 0.58)

    p_3p_draw = _beta_rate(rng, p_3p_eff, 35.0, N)
    p_2p_draw = _beta_rate(rng, p_2p, 40.0, N)
    p_ft_draw = _beta_rate(rng, p_ft, 30.0, N)

    sim_fg3m = rng.binomial(sim_fg3a, p_3p_draw).astype(float)
    sim_fg2m = rng.binomial(sim_fg2a, p_2p_draw).astype(float)
    sim_ftm = rng.binomial(sim_fta, p_ft_draw).astype(float)
    sim_pts_raw = (2.0 * sim_fg2m + 3.0 * sim_fg3m + sim_ftm) * (env_score ** 0.35)

    # Anclaje suave de PTS a la proyección contextual del motor con redondeo probabilístico sin sesgo
    target_pts = max(0.2, proj_by_stat.get("pts", float(sim_pts_raw.mean())) * haircut_ratio)
    raw_pts_mean = max(float(sim_pts_raw.mean()), 0.5)
    pts_scale = _clip(target_pts / raw_pts_mean, 0.78, 1.25)
    pts_scaled = np.maximum(0.0, sim_pts_raw * pts_scale)
    pts_floor = np.floor(pts_scaled)
    sim_pts = pts_floor + (rng.random(N) < (pts_scaled - pts_floor)).astype(float)
    # Coherencia física garantizada: PTS >= 3 * 3PM en cada iteración
    sim_pts = np.maximum(sim_pts, 3.0 * sim_fg3m)

    # Rebotes y asistencias con Gamma-Poisson condicional acoplados a minutos, ritmo y entorno
    target_reb = max(0.1, proj_by_stat.get("reb", rate("reb", 0.12) * min_mu) * haircut_ratio)
    od_reb = _cond_overdispersion(src["reb"].to_numpy(dtype=float), min_arr, "REB")
    mu_reb = np.maximum(0.05, target_reb * min_ratio * (env_pace / max(float(env_pace.mean()), 0.5)))
    sim_reb = _gamma_poisson(rng, mu_reb, od_reb)

    target_ast = max(0.1, proj_by_stat.get("ast", rate("ast", 0.10) * min_mu) * haircut_ratio)
    od_ast = _cond_overdispersion(src["ast"].to_numpy(dtype=float), min_arr, "AST")
    env_ast = (env_pace * np.sqrt(env_score))
    mu_ast = np.maximum(0.05, target_ast * min_ratio * (env_ast / max(float(env_ast.mean()), 0.5)))
    sim_ast = _gamma_poisson(rng, mu_ast, od_ast)

    # Combinadas exactas sumando iteración por iteración (sin tratarlas desconectadas)
    draws = {
        "PTS": sim_pts,
        "REB": sim_reb,
        "AST": sim_ast,
        "3PM": sim_fg3m,
        "PRA": sim_pts + sim_reb + sim_ast,
        "PR": sim_pts + sim_reb,
        "PA": sim_pts + sim_ast,
        "RA": sim_reb + sim_ast,
    }

    return {
        "n_sims": N,
        "min_mean": round(float(sim_min.mean()), 1),
        "min_p20": round(float(np.percentile(sim_min, 20)), 1),
        "blowout_pct": round(100.0 * p_blow, 1),
        "foul_trouble_pct": round(100.0 * float(foul_hit.mean()), 1),
        "draws": draws,
    }


def summarize_draws(arr: np.ndarray) -> dict:
    """Resumen de percentiles reales de la simulación."""
    if arr is None or arr.size == 0:
        return {"mean": 0.0, "sd": 1.0, "p15": 0.0, "p20": 0.0, "p50": 0.0, "p80": 0.0, "p85": 0.0}
    return {
        "mean": float(np.mean(arr)),
        "sd": max(0.5, float(np.std(arr, ddof=1))),
        "p15": float(np.percentile(arr, 15)),
        "p20": float(np.percentile(arr, 20)),
        "p50": float(np.percentile(arr, 50)),
        "p80": float(np.percentile(arr, 80)),
        "p85": float(np.percentile(arr, 85)),
    }


def probs_from_draws(arr: np.ndarray, line: float) -> tuple[float, float, float]:
    """Devuelve (P(over), P(under), P(push)) directo de los draws simulados."""
    if arr is None or arr.size == 0:
        return 0.5, 0.5, 0.0
    n = float(arr.size)
    over = float((arr > line).sum()) / n
    under = float((arr < line).sum()) / n
    push = max(0.0, 1.0 - over - under)
    return over, under, push


def fair_odds_dec(p: float) -> float:
    return round(1.0 / _clip(p, 0.02, 0.98), 3)


def fair_odds_pair(p: float) -> tuple[float, int]:
    d = fair_odds_dec(p)
    return d, decimal_to_american(d)


def build_sim_curve(
    arr: np.ndarray,
    center_line: float,
    market: str,
    p_over_offset: float = 0.0,
    extra_lines: list[float] | None = None,
) -> list[dict]:
    """Construye la curva de probabilidades en líneas .5 para la barra interactiva."""
    if arr is None or arr.size == 0:
        return []
    s = summarize_draws(arr)
    span = 10 if market in ("PTS", "PRA", "PR", "PA") else 4
    lo = max(0.5, math.floor(min(s["p15"] - 1.5, center_line - span)) + 0.5)
    hi = max(lo + 1.0, math.floor(max(s["p85"] + 1.5, center_line + span)) + 0.5)

    lines_set: set[float] = set()
    # Paso 1.0 entre líneas .5; para rangos amplios mantener hasta ~25 puntos
    total_steps = int(round(hi - lo)) + 1
    step = 2.0 if total_steps > 24 else 1.0
    cur_l = lo
    while cur_l <= hi + 1e-6:
        lines_set.add(round(cur_l * 2) / 2)
        cur_l += step
    lines_set.add(round(center_line * 2) / 2)
    for ex in (extra_lines or []):
        if ex is not None and ex >= 0.5:
            lines_set.add(round(float(ex) * 2) / 2)

    out = []
    for L in sorted(lines_set):
        po_raw, pu_raw, pp = probs_from_draws(arr, L)
        denom = max(1e-9, 1.0 - pp)
        po = _clip(po_raw / denom + p_over_offset, 0.02, 0.98)
        pu = _clip(1.0 - po, 0.02, 0.98)
        out.append({
            "line": L,
            "p_over": round(100.0 * po, 1),
            "p_under": round(100.0 * pu, 1),
            "fair_over_dec": fair_odds_dec(po),
            "fair_under_dec": fair_odds_dec(pu),
        })
    return out


# Compatibilidad por si algún módulo consulta el prior clásico
def prior_sd(market: str, mu: float) -> float:
    return SD_PRIOR_K.get(market, 1.2) * math.sqrt(max(mu, 0.3))
