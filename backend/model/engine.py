"""Motor analítico: simulador Monte Carlo, valor (+EV), líneas bajas (1.30+), sentido común y riesgos."""
from __future__ import annotations

import json
import math
from datetime import date

import numpy as np
import pandas as pd

from .. import journal, storage
from ..common import iso_now, norm_name, today_local
from ..config import DB_PATH, DISCRETE_MARKETS, MARKET_COMPONENTS, MARKET_LABELS, MARKETS, PARAMS, ModelParams
from ..sources import prediction_markets, referees
from . import dist, estimator, features, sim
from .features import History, current_rosters, fatigue, league_avgs, load_history, slate, team_profiles

COL = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "PRA": "pra", "PR": "pr", "PA": "pa", "RA": "ra"}
BASE_MARKET = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM"}
COMP_ALLOWED = {"pts": "pts_allowed", "reb": "reb_allowed", "ast": "ast_allowed", "fg3m": "fg3m_allowed"}
COMP_LABEL = {"pts": "puntos", "reb": "rebotes", "ast": "asistencias", "fg3m": "triples"}
BALL_MARKETS = {"PTS", "AST", "PA", "PRA", "PR"}
VEGAS_EXP = {"PTS": 0.6, "PA": 0.55, "PRA": 0.5, "PR": 0.5, "AST": 0.4, "3PM": 0.5, "REB": 0.2, "RA": 0.3}
MIN_EST_LINE = {"PTS": 5.5, "REB": 2.5, "AST": 1.5, "3PM": 0.5, "PRA": 9.5, "PR": 7.5, "PA": 7.5, "RA": 3.5}
MIN_UNDER_LINE = {"PTS": 12.5, "REB": 4.5, "AST": 3.5, "3PM": 2.5, "PRA": 22.5, "PR": 17.5, "PA": 16.5, "RA": 7.5}
VIG = 0.045


def _m(x) -> float:
    x = np.asarray(x, dtype=float)
    return float(np.nanmean(x)) if x.size else float("nan")


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _r(x, d: int = 1):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), d)


# =============================================================== líneas cargadas
def _sane_lines(
    rows: pd.DataFrame | None,
    mean: float,
    sd_emp: float,
    allow_alt: bool = False,
) -> pd.DataFrame | None:
    """Descarta errores absurdos pero CONSERVA líneas bajas desde momio decimal 1.25."""
    if rows is None or rows.empty or not (mean == mean):
        return rows
    sd = sd_emp if sd_emp == sd_emp and sd_emp > 0 else max(1.0, 0.35 * mean)
    if allow_alt:
        lo_tol = max(3.5 * sd, 0.75 * mean, 4.0)
        hi_tol = max(3.0 * sd, 0.60 * mean, 2.5)
        ok = (rows["line"] >= max(0.5, mean - lo_tol)) & (rows["line"] <= mean + hi_tol)
    else:
        tol = max(3.0 * sd, 0.60 * mean, 2.5)
        ok = (rows["line"] - mean).abs() <= tol
    for col in ("over_dec", "under_dec"):
        if col in rows.columns:
            ok &= rows[col].isna() | rows[col].between(1.25, 4.0)
    rows = rows[ok]
    return rows if not rows.empty else None


def _market_consensus(rows: pd.DataFrame) -> dict | None:
    """Probabilidad 'justa' del OVER según varias casas (mediana sin vig)."""
    if rows is None or rows.empty:
        return None
    line = float(rows.groupby("line").size().sort_values(ascending=False).index[0])
    both = rows[rows["line"] == line].dropna(subset=["over_dec", "under_dec"])
    probs = [dist.no_vig(o, u)[0] for o, u in zip(both["over_dec"], both["under_dec"])]
    probs = [x for x in probs if x]
    if not probs:
        return None
    return {"line": line, "p_over": float(np.median(probs)), "n": len(probs)}


def _best_line(rows: pd.DataFrame | None) -> dict | None:
    """Línea estándar a evaluar y mejor momio por lado.

    Si hay captura manual, manda su línea/momio y las demás casas sirven de consenso.
    Si hay varias líneas (alternas), prioriza la más equilibrada (~1.91 decimal).
    """
    if rows is None or rows.empty:
        return None
    api_rows = rows[rows["source"] != "manual"]
    manual = rows[rows["source"] == "manual"]
    consensus = _market_consensus(api_rows)
    if not manual.empty:
        rows = manual.sort_values("fetched_at").tail(1)
    line_stats = []
    for ln, grp in rows.groupby("line"):
        n_bk = int(grp["book"].nunique())
        ov_vals = grp["over_dec"].dropna()
        bal = float((ov_vals - 1.91).abs().median()) if not ov_vals.empty else 0.5
        line_stats.append((float(ln), n_bk, bal))
    line_stats.sort(key=lambda t: (-t[1], t[2]))
    line = line_stats[0][0]
    at = rows[rows["line"] == line]
    out: dict = {"line": line, "n_books": int(rows["book"].nunique()), "consensus": consensus}
    for side in ("over", "under"):
        col = f"{side}_dec"
        valid = at[at[col].notna()]
        if valid.empty:
            out[side] = None
            continue
        best = valid.loc[valid[col].idxmax()]
        out[side] = {"dec": float(best[col]), "book": best["book"], "source": best["source"]}
    out["pair"] = None
    same = at.dropna(subset=["over_dec", "under_dec"])
    if not same.empty:
        r = same.iloc[0]
        out["pair"] = (float(r["over_dec"]), float(r["under_dec"]))
    return out


def _estimated_odds(mkt_mean: float, sd: float, line: float, discrete: bool) -> dict:
    """Momio estimado: probabilidad de mercado + vig típico ~4.5%."""
    po, pu, _ = dist.probs(mkt_mean, sd, line, discrete)
    s = max(1e-9, po + pu)
    po, pu = po / s, pu / s
    out = {}
    for side, pr in (("over", po), ("under", pu)):
        imp = _clip(pr + VIG / 2.0, 0.08, 0.92)
        out[side] = round(1.0 / imp, 3)
    return out


# =============================================================== contexto de equipo
def _consistency(
    vals: np.ndarray,
    line: float,
    side: str,
    proj: float,
    sd: float,
    market: str,
    min_avg: float,
    min_cv: float,
    has_outs: bool,
    p: ModelParams,
) -> dict:
    """Confiabilidad histórica para esta línea (0-100)."""
    arr = np.asarray(vals, dtype=float)
    n = len(arr)
    if n < 5:
        return {"score": 0.0, "ok": False, "n": n, "hits": 0, "cv": None, "floor": None,
                "strong": 0.0, "tail_ok": False}
    over = side == "over"
    mean = max(float(arr.mean()), 0.5)
    cv = float(arr.std(ddof=1)) / mean
    win = arr > line if over else arr < line
    hit_s, hit_l10 = float(win.mean()), float(win[:10].mean())
    pad = 1.0 if market in DISCRETE_MARKETS else max(1.0, 0.12 * line)
    strong = float(((arr >= line + pad) if over else (arr <= line - pad)).mean())
    floor = float(np.percentile(arr, 20)) if over else float(np.percentile(arr, 80))
    tail_ok = (floor > line) if over else (floor < line)
    cv_max = p.cons_max_cv.get(market, 0.35)
    cv_score = _clip(1 - cv / (2 * cv_max), 0, 1)
    min_score = _clip(1 - min_cv / (2 * p.cons_max_min_cv), 0, 1)
    score = 100 * (0.30 * hit_s + 0.20 * hit_l10 + 0.15 * strong + 0.15 * cv_score
                   + 0.10 * min_score + 0.10 * float(tail_ok))
    z = ((proj - line) if over else (line - proj)) / max(sd, 0.5)
    ok = (n >= p.cons_min_games and min_avg >= p.cons_min_minutes and min_cv <= p.cons_max_min_cv
          and cv <= cv_max and hit_s >= p.cons_min_hit_season and hit_l10 >= p.cons_min_hit_l10
          and z >= p.cons_min_z and not (not over and has_outs))
    return {"score": round(score, 1), "ok": ok, "n": n, "hits": int(win.sum()), "cv": cv,
            "floor": floor, "strong": strong, "tail_ok": tail_ok}


def _team_outs(
    h: History,
    team: str,
    inj: pd.DataFrame,
    rosters: pd.DataFrame,
    p: ModelParams,
    statuses=("OUT", "DOUBTFUL"),
) -> dict:
    """Bajas clave según el REPORTE DE LESIONADOS (incluye recién traspasados)."""
    fresh, long_ = [], []
    team_games = h.tg[(h.tg["team"] == team) & (h.tg["season"] == h.season)]["game_id"].head(5).tolist()
    if inj is None or inj.empty or h.pg.empty:
        return {"fresh": fresh, "long": long_, "team_games_l5": team_games}
    tinj = inj[(inj["team"] == team) & (inj["status"].isin(list(statuses)))]
    if tinj.empty:
        return {"fresh": fresh, "long": long_, "team_games_l5": team_games}
    names = h.pg["player_name"].map(norm_name)
    for r in tinj.itertuples(index=False):
        hist = h.pg[names == r.player_norm]
        if hist.empty:
            continue
        cur = hist[hist["season"] == h.season]
        src = cur if len(cur) >= 3 else hist
        mins, fga = _m(src["min"]), _m(src["fga"])
        if not (mins >= p.key_min or fga >= p.key_fga) or len(src) < 3:
            continue
        pid = int(hist.iloc[0]["player_id"])
        played_recent = hist[hist["game_id"].isin(team_games)]["game_id"].nunique()
        item = {"player_id": pid, "name": hist.iloc[0]["player_name"], "status": r.status,
                "min": round(mins, 1), "fga": round(fga, 1)}
        (fresh if played_recent >= 3 or len(team_games) < 3 else long_).append(item)
    return {"fresh": fresh, "long": long_, "team_games_l5": team_games}


def _vacancy(
    h: History,
    pid: int,
    team: str,
    market: str,
    outs: dict,
    g_all: pd.DataFrame,
    base: float,
    fga_s: float,
    ast_s: float,
    p: ModelParams,
) -> tuple[float, list[str], bool]:
    """Efecto de las bajas usando partidos reales del jugador sin esos compañeros."""
    col = COL[market]
    all_outs = outs["fresh"] + outs["long"]
    if not all_outs or base <= 0:
        return 1.0, [], False
    mine = g_all[g_all["team"] == team].copy()
    if mine.empty:
        return 1.0, [], False
    mine["days"] = [(h.D - d).days for d in mine["game_date"]]
    mine = mine[mine["days"] <= p.vac_max_days]
    mine["w"] = 0.5 ** (mine["days"] / p.vac_half_life)

    def split(out_list):
        sub, with_any = mine, set()
        for o in out_list:
            og = h.pg[(h.pg["player_id"] == o["player_id"]) & (h.pg["team"] == team)]
            if og.empty:
                return None, None
            first = og["game_date"].min()
            sub = sub[sub["game_date"] >= first]
            with_any |= set(og["game_id"])
        without = sub[~sub["game_id"].isin(with_any)]
        with_ = sub[sub["game_id"].isin(with_any)]
        return without, with_

    def effect(out_list):
        without, with_ = split(out_list)
        if without is None or len(without) < p.vac_min_games:
            return None
        lvl = float(np.average(without[col], weights=without["w"]))
        n_eff = float(without["w"].sum())
        f = 1 + (lvl / base - 1) * n_eff / (n_eff + 4)
        names = ", ".join(o["name"] for o in out_list)
        note = f"sin {names} ({len(without)} juegos recientes) promedia {lvl:.1f}"
        if with_ is not None and len(with_):
            note += f", contra {_m(with_[col]):.1f} con {'él' if len(out_list) == 1 else 'ellos'}"
        return _clip(f, 0.85, p.vac_cap_evidence), note

    if len(all_outs) >= 2:
        joint = effect(all_outs)
        if joint:
            return joint[0], [joint[1]], True
    factor, notes, evidence = 1.0, [], False
    for o in all_outs:
        e = effect([o])
        if e:
            factor *= e[0]
            notes.append(e[1])
            evidence = True
        elif o in outs["fresh"]:
            # Sin evidencia real de splits, no asumir automáticamente más asistencias por una baja
            g = 0.0 if market == "AST" else (0.022 if market in BALL_MARKETS else 0.01)
            if g > 0.0:
                usage = _clip((fga_s / 15), 0.5, 1.3)
                factor *= 1 + g * usage
    if len(all_outs) >= 2 and evidence:
        factor = 1 + (factor - 1) * 0.75
    cap = p.vac_cap_evidence if evidence else 1.05
    return _clip(factor, 0.85, cap), notes, evidence


# =============================================================== riesgos
def _risks(side: str, c: dict, p: ModelParams) -> list[dict]:
    R = []

    def add(label: str, w: float, sev: str):
        R.append({"label": label, "w": round(w, 2), "sev": sev})

    st = c["status"]
    if st == "OUT":
        add("Está reportado como baja (no juega)", 10, "alta")
    elif st == "DOUBTFUL":
        add("Es duda seria: probablemente no juegue", 4, "alta")
    elif st == "GTD":
        add("Es duda: se decide antes del partido", 1.5, "media")
    elif st == "PROBABLE":
        add("Probable que juegue (reporte médico menor)", 0.3, "baja")
    if c["gp"] < p.short_sample:
        add(f"Pocos partidos para juzgar ({c['gp']} jugados)", 1.5, "media")
    hh, hn = c["h2h_hits"][side], c["h2h_n"]
    if hn >= 3 and hh / hn <= 0.25:
        add(f"Mal historial contra {c['opp']}: acertó {hh} de {hn}", 2.5, "alta")

    ref_crew = c.get("referees")
    if side == "over":
        if c["b2b"]:
            add("Cansancio: jugó ayer (B2B)", 1.2, "media")
        elif c["three_in_four"]:
            add("Cansancio: 3.er partido en 4 noches", 0.8, "baja")
        if c.get("long_road_trip"):
            add(f"Gira larga de visita: partido #{c.get('road_trip_len', 3)} seguido fuera de casa", 0.9, "baja")
        if c.get("altitude"):
            add(f"Altitud: visita a {c.get('altitude_venue') or c['opp']} (desgaste físico extra)", 0.7, "baja")
        if c.get("rest_risk"):
            add("Contexto de tabla: posible rotación corta o descansos", 1.2, "media")
        spread = c["spread_abs"]
        opp_outs = c.get("opp_outs") or []
        opp_outs_min = float(c.get("opp_outs_min") or 0.0)
        if c["min_s"] >= 23 and (
            (spread is not None and spread >= 14.5)
            or (spread is not None and spread >= 11.5 and opp_outs_min >= 80.0)
            or (spread is None and opp_outs_min >= 100.0)
        ):
            why_parts = []
            if spread is not None:
                why_parts.append(f"spread {spread:.1f} pts")
            if opp_outs:
                why_parts.append(f"{len(opp_outs)} bajas clave en {c['opp']}")
            add(f"Riesgo masivo de paliza ({' · '.join(why_parts)}): titulares pueden descansar el 4.º cuarto", 3.6, "alta")
        elif c["min_s"] >= 25 and spread is not None and spread >= p.blowout_spread:
            add(f"Partido muy disparejo (ventaja de {spread:.1f} pts): podría descansar al final", 2.3, "alta")
        elif c["min_s"] >= 25 and ((spread is not None and spread >= 8.0) or opp_outs_min >= 70.0):
            why_mod = f"ventaja de {spread:.1f} pts" if (spread is not None and spread >= 8.0) else f"{len(opp_outs)} bajas clave en {c['opp']}"
            add(f"Partido disparejo ({why_mod}): posible paliza", 1.1, "media")
        elif c["min_s"] >= 26 and c["net_gap"] is not None and c["net_gap"] >= p.blowout_net:
            add("Hay mucha diferencia de nivel entre los equipos", 1.2, "media")
        if c["min_cv"] > 0.22:
            add(f"Minutos variables (CV {c['min_cv']:.0%}): su tiempo en cancha fluctúa", 1.2, "media")
        if c["min_l5"] < c["min_s"] - 3:
            add(f"Juega menos últimamente ({c['min_l5']:.0f} min vs {c['min_s']:.0f} de promedio)", 1.5, "media")
        # Riesgo de faltas combinando jugador + rival + árbitros
        if c["pf_s"] >= 3.0 and ref_crew and ref_crew.get("strict") and c["opp_fta_rank"] <= 10:
            add(f"Riesgo alto de faltas: promedia {c['pf_s']:.1f} PF, rival provoca muchos TL (#{c['opp_fta_rank']}) y terna estricta ({', '.join(ref_crew['officials'][:2])})", 1.6, "media")
        elif c["pf_s"] >= 3.2 and c["opp_fta_rank"] <= 8:
            add("Comete muchas faltas y el rival provoca muchas: podría salir pronto", 1.1, "media")
        elif c["pf_s"] >= 3.2 and ref_crew and ref_crew.get("strict"):
            add("Riesgo de faltas: promedia faltas altas con terna arbitral estricta", 1.0, "media")
        if c["market"] == "3PM" and c["fg3a_l5"] < 0.8 * c["fg3a_s"]:
            add(f"Está tirando menos triples ({c['fg3a_l5']:.1f} intentos vs {c['fg3a_s']:.1f} de promedio)", 1.5, "media")
        elif "pts" in MARKET_COMPONENTS[c["market"]] and c["fga_l5"] < 0.85 * c["fga_s"]:
            add(f"Está tirando menos ({c['fga_l5']:.1f} tiros vs {c['fga_s']:.1f} de promedio)", 1.3, "media")
    else:  # ----------------------------------------- escudo anti-trampa del UNDER
        nf, nl = len(c["outs"]["fresh"]), len(c["outs"]["long"])
        names = ", ".join(o["name"] for o in c["outs"]["fresh"])
        if nf >= 2:
            add(f"Faltan 2+ compañeros importantes ({names}): tendrá más el balón", 4.5, "alta")
        elif nf == 1:
            add(f"Falta un compañero importante ({names}): tendrá más el balón", 2.5, "media")
        if nl:
            ln = ", ".join(o["name"] for o in c["outs"]["long"])
            add(f"No juega {ln} (fuera desde hace tiempo): puede tener más el balón",
                min(3.0, 1.5 * nl), "media")
        if (c["line_source"] == "mercado" and (nf + nl) >= 1 and c["l10"] == c["l10"]
                and c["line"] >= p.inflated_line_ratio * c["l10"]):
            add(f"Posible trampa: la línea ({c['line']}) ya subió mucho por las bajas (su promedio reciente es {c['l10']:.1f})",
                1.5, "alta")
            c["trap"] = True
        if c["opp_pace_rank"] <= 5:
            add("El rival juega muy rápido: habrá más jugadas", 1.0, "media")
        if c["opp_b2b"]:
            add("El rival jugó ayer: su defensa puede estar cansada", 0.8, "baja")
        if ref_crew and ref_crew.get("strict") and "pts" in MARKET_COMPONENTS[c["market"]]:
            add("Terna arbitral estricta: más tiros libres pueden inflar puntos", 0.7, "baja")
        vol_up = (c["fg3a_l5"] >= 1.15 * c["fg3a_s"]) if c["market"] == "3PM" else (c["fga_l5"] >= 1.15 * c["fga_s"])
        if c["min_l5"] >= c["min_s"] + 3 or vol_up:
            add("Viene jugando más minutos o tirando más", 1.3, "media")
        comps = MARKET_COMPONENTS[c["market"]]
        if "reb" in comps and c["opp_reb_rank"] <= 5:
            add("El rival permite muchos rebotes", 1.0, "media")
        if "ast" in comps and c["opp_ast_rank"] <= 5:
            add("El rival permite muchas asistencias", 1.0, "media")
    R.sort(key=lambda x: -x["w"])
    return R


def _risk_level(risks: list[dict], status: str) -> tuple[str, float]:
    top3 = sorted((float(r["w"]) for r in risks), reverse=True)[:3]
    s = sum(top3)
    max_w = top3[0] if top3 else 0.0
    if status in ("OUT", "DOUBTFUL") or max_w >= 3.5 or s >= 5.2:
        return "ALTO", s
    if s >= 2.4:
        return "MEDIO", s
    return "BAJO", s


# =============================================================== textos y desglose
def _reasons(side: str, c: dict, ev: float | None, real_line: bool) -> list[str]:
    cand: list[tuple[float, str]] = []
    up = side == "over"
    line, proj = c["line"], c["proj"]
    word = "más de" if up else "menos de"
    h10, n10 = c["hits10"][side], c["n10"]
    h5, n5 = c["hits5"][side], c["n5"]
    if n10 and h10 / n10 >= 0.6:
        cand.append((10 * h10 / n10, f"Hizo {word} {line} en {h10} de sus últimos {n10} partidos ({h5} de {n5} recientes)."))
    edge = (proj - line) if up else (line - proj)
    if edge > 0:
        pct = 100 * edge / max(line, 0.5)
        txt = f"La simulación espera {proj:.1f} (mediana {c['sim_p50']:.1f}) frente a la línea de {line}"
        if real_line and ev is not None and ev > 0:
            txt += f"; el momio paga valor (+{ev:.1f}% EV)"
        cand.append((6 + min(pct, 25) / 3, txt + "."))
    if up and c["f_vac"] > 1.02:
        names = ", ".join(o["name"] for o in c["outs"]["fresh"] + c["outs"]["long"])
        txt = f"Sin {names} en la cancha tendrá más oportunidades (+{100 * (c['f_vac'] - 1):.0f}% esperado)"
        if c["vac_notes"]:
            txt += f"; {c['vac_notes'][0]}"
        cand.append((8.5, txt + "."))
    if not up and not c["outs"]["fresh"] and not c["outs"]["long"]:
        cand.append((2.2, "Su equipo está completo: no hay bajas que inflen su uso."))
    vol_l5, vol_s, vol_lbl = (
        (c["fg3a_l5"], c["fg3a_s"], "intentos de triple") if c["market"] == "3PM"
        else (c["fga_l5"], c["fga_s"], "tiros por partido")
    )
    if vol_s > 0:
        ratio = vol_l5 / vol_s
        if up and ratio >= 1.08:
            cand.append((6.5, f"Volumen al alza: {vol_l5:.1f} {vol_lbl} en L5 (temp. {vol_s:.1f}, FTA {c['fta_l5']:.1f})."))
        if not up and ratio <= 0.92:
            cand.append((6.5, f"Volumen a la baja: {vol_l5:.1f} {vol_lbl} en L5 (temp. {vol_s:.1f}, FTA {c['fta_l5']:.1f})."))
    pr = c["opp_pace_rank"]
    if up and pr <= 8:
        cand.append((5.5, f"El rival juega rápido ({c['opp_pace']:.1f} pos., #{pr} de 30): más jugadas para sumar."))
    if not up and pr >= 23:
        cand.append((5.5, f"El rival juega lento ({c['opp_pace']:.1f} pos., #{pr} de 30): menos jugadas."))
    for comp, rank, val, extra in c["def_parts"]:
        if up and rank <= 8:
            cand.append((6 + (9 - rank) / 3, f"Defensa rival permisiva en {COMP_LABEL[comp]}: permite {val:.1f}/juego (#{rank} de 30){extra}."))
        if not up and rank >= 23:
            cand.append((6 + (rank - 22) / 3, f"Defensa rival sólida en {COMP_LABEL[comp]}: permite solo {val:.1f}/juego (#{rank} de 30){extra}."))
    hn = c["h2h_n"]
    if hn >= 2:
        hh = c["h2h_hits"][side]
        if hh / hn >= 0.67:
            cand.append((7, f"Contra {c['opp']} cumple {hh} de {hn} veces (promedio {c['h2h_mean']:.1f})."))
    if c["n_cond"] >= 5 and c["season_mean"] > 0:
        diff = c["cond_mean"] / c["season_mean"] - 1
        lugar = "local" if c["home"] else "visitante"
        if (up and diff >= 0.04) or (not up and diff <= -0.04):
            cand.append((4.5, f"De {lugar} promedia {c['cond_mean']:.1f} (general {c['season_mean']:.1f})."))
    cand.sort(key=lambda x: -x[0])
    out = [t for _, t in cand[:4]]
    fillers = [
        f"Volumen: {c['fga_l5']:.1f} FGA / {c['fg3a_l5']:.1f} 3PA / {c['fta_l5']:.1f} FTA recientes · {c['min_l5']:.0f} min (CV {c['min_cv']:.0%}).",
        f"Forma: L5 {c['l5']:.1f} · L10 {c['l10']:.1f} · Temp. {c['season_mean']:.1f} · ritmo rival #{pr}/30.",
    ]
    for f in fillers:
        if len(out) >= 2:
            break
        out.append(f)
    return out[:4]


def _venue_txt(vf: dict | None, is_home: bool) -> str:
    if not vf:
        return "—"
    sl = vf.get("home_season" if is_home else "away_season")
    l10 = vf.get("home_l10" if is_home else "away_l10")
    tag = "en casa" if is_home else "de visita"
    if not sl:
        return f"Sin partidos {tag}"
    parts = [f"{sl['w']}-{sl['l']} temp. {tag} (dif. {sl['net']:+.1f})"]
    if l10 and l10["gp"] >= 3:
        parts.append(f"L{l10['gp']}: {l10['w']}-{l10['l']}")
    return " · ".join(parts)


def _details(c: dict) -> list[list[str]]:
    lugar = "local" if c["home"] else "visitante"
    m = MARKET_LABELS[c["market"]].lower()
    h2h = (f"{c['h2h_n']} partidos, promedio {c['h2h_mean']:.1f}") if c["h2h_n"] else "Sin enfrentamientos recientes"
    th2h = c.get("team_h2h") or {}
    th2h_txt = (f"{th2h['wins']}-{th2h['losses']} ({th2h['n']} juegos) · dif. {th2h['avg_diff']:+.1f} · total prom. {th2h['avg_total']:.1f} · ritmo {th2h['avg_pace']:.1f}"
                if th2h.get("n") else "Sin datos suficientes")
    rows = [
        ["Estado de forma", f"{c['l5']:.1f} (L5) · {c['l10']:.1f} (L10) · {c['season_mean']:.1f} (temp.)"],
        ["Volumen de tiros", f"FGA {c['fga_l5']:.1f}/{c['fga_s']:.1f} · 3PA {c['fg3a_l5']:.1f}/{c['fg3a_s']:.1f} · FTA {c['fta_l5']:.1f}/{c['fta_s']:.1f} (L5/temp.)"],
        ["Estabilidad de minutos", f"{c['min_l5']:.0f} min L5 · {c['min_l10']:.0f} L10 · {c['min_s']:.0f} temp. (CV {c['min_cv']:.0%})"],
        [f"Jugando de {lugar}", f"{c['cond_mean']:.1f} en {c['n_cond']} partidos" if c["n_cond"] else "Sin datos suficientes"],
        ["H2H jugador vs " + c["opp"], h2h],
        ["H2H equipos", th2h_txt],
        ["Ritmo rival", f"{c['opp_pace']:.1f} pos. (#{c['opp_pace_rank']} de 30 más rápidos · L10 {c['opp_pace_l10']:.1f})"],
        ["Rebotes permitidos", f"Tot {c['opp_reb']:.1f} (#{c['opp_reb_rank']}) · Of {c['opp_oreb']:.1f} (#{c['opp_oreb_rank']}) · Def {c['opp_dreb']:.1f} (#{c['opp_dreb_rank']})"],
        [f"Defensa rival en {m}", " · ".join(f"{v:.1f} {COMP_LABEL[k]} (#{r}/30){e}" for k, r, v, e in c["def_parts"])],
    ]
    if c.get("referees"):
        rc = c["referees"]
        rows.append(["Árbitros", f"{', '.join(rc['officials'])} · {rc['label']} ({rc['fouls_pg']:.1f} faltas / {rc['fta_pg']:.1f} TL · O/U {rc['over_pct']:.0f}%)"])
    fat_parts = []
    if c["b2b"]:
        fat_parts.append("jugó ayer (B2B)")
    if c["three_in_four"]:
        fat_parts.append("3 en 4 noches")
    if c.get("long_road_trip"):
        fat_parts.append(f"gira de {c.get('road_trip_len')} juegos fuera")
    if c.get("altitude"):
        fat_parts.append(f"altitud en {c.get('altitude_venue')}")
    if c["opp_b2b"]:
        fat_parts.append("rival jugó ayer")
    if fat_parts:
        rows.append(["Fatiga y viaje", ", ".join(fat_parts).capitalize()])
    ctx = []
    if c["spread_team"] is not None:
        ctx.append(f"spread {c['spread_team']:+.1f}")
    if c["total"] is not None:
        ctx.append(f"total {c['total']:.1f}")
    if c.get("importance"):
        ctx.append(c["importance"]["label"])
    if ctx:
        rows.append(["Contexto de partido", " · ".join(ctx)])
    return rows


def _team_form(h: History) -> dict:
    """Resumen L10 de cada equipo (compatible con payloads existentes)."""
    vf = features.team_venue_form(h)
    out = {}
    for team, data in vf.items():
        ov = data.get("overall")
        if ov:
            out[team] = {"w": ov["w"], "l": ov["l"], "net": ov["net"], "streak": ov["streak"]}
    return out


def _form_txt(f: dict | None) -> str:
    if not f:
        return "—"
    return f"{f['w']}-{f['l']} últimos {f['w'] + f['l']} (dif. {f['net']:+.1f})"


# =============================================================== líneas bajas (parlays)
def _score_parlay_candidate(
    *,
    line: float,
    odds_dec: float,
    p_real: float,
    is_real_alt: bool,
    vals: np.ndarray,
    sim_draws: np.ndarray,
    sim_sum: dict,
    min_s: float,
    min_cv: float,
    fga_s: float,
    fg3a_s: float,
    market: str,
    spread_abs: float | None,
    foul_pct: float,
    b2b: bool,
    long_road_trip: bool,
    altitude: bool,
    status: str,
) -> dict:
    """Calcula el puntaje de seguridad (parlay_score 0-100) para una línea baja OVER."""
    win = vals > line
    h5 = float(win[:5].mean()) if len(vals[:5]) else 0.5
    h10 = float(win[:10].mean()) if len(vals[:10]) else 0.5
    hS = float(win.mean()) if len(vals) else 0.5
    emp_p20 = float(np.percentile(vals, 20)) if len(vals) >= 5 else sim_sum["p20"]
    sim_p15 = sim_sum["p15"]
    sim_p20 = sim_sum["p20"]

    # 1) Piso real (30%): P15/P20 simulado + P20 empírico frente a la línea baja
    denom = max(line, 1.0)
    floor_score = (
        0.40 * _clip(0.55 + (sim_p15 - line) / (0.65 * denom), 0.0, 1.0)
        + 0.35 * _clip(0.55 + (sim_p20 - line) / (0.65 * denom), 0.0, 1.0)
        + 0.25 * _clip(0.55 + (emp_p20 - line) / (0.65 * denom), 0.0, 1.0)
    )
    # 2) Cumplimiento real L5/L10/Temp (25%)
    hit_score = 0.25 * h5 + 0.40 * h10 + 0.35 * hS
    # 3) Estabilidad de minutos + colchón de volumen (20%)
    min_stab = _clip(1.0 - min_cv / 0.30, 0.0, 1.0) * _clip(min_s / 30.0, 0.4, 1.0)
    if market == "3PM":
        vol_buf = _clip(fg3a_s / 7.5, 0.2, 1.0)
    elif market in ("REB", "AST", "RA"):
        vol_buf = _clip(min_s / 30.0, 0.3, 1.0)
    else:
        vol_buf = _clip(fga_s / 15.0, 0.25, 1.0)
    stab_score = 0.65 * min_stab + 0.35 * vol_buf
    # 4) Bajo riesgo de paliza, faltas, fatiga y dudas médicas (15%)
    pen = 0.0
    if spread_abs is not None and spread_abs >= 11.0:
        pen += 0.40
    elif spread_abs is not None and spread_abs >= 8.0:
        pen += 0.18
    if foul_pct >= 22.0:
        pen += 0.25
    elif foul_pct >= 14.0:
        pen += 0.12
    if b2b:
        pen += 0.15
    if long_road_trip:
        pen += 0.10
    if altitude:
        pen += 0.08
    if status == "GTD":
        pen += 0.35
    safety_risk = _clip(1.0 - pen, 0.0, 1.0)
    # 5) Ventaja real vs implícita del momio (10%)
    p_imp = 1.0 / odds_dec
    edge_pts = 100.0 * (p_real - p_imp)
    edge_score = _clip(0.50 + edge_pts / 18.0, 0.0, 1.0)

    total = 100.0 * (
        0.30 * floor_score
        + 0.25 * hit_score
        + 0.20 * stab_score
        + 0.15 * safety_risk
        + 0.10 * edge_score
    )
    if is_real_alt:
        total += 1.5
    return {
        "parlay_score": round(_clip(total, 0.0, 100.0), 1),
        "p_implied": round(100.0 * p_imp, 1),
        "prob_edge_pts": round(edge_pts, 1),
        "emp_p20": round(emp_p20, 1),
        "h5": f"{int(win[:5].sum())}/{len(vals[:5])}",
        "h10": f"{int(win[:10].sum())}/{len(vals[:10])}",
        "h10_pct": round(100.0 * h10),
        "hS": f"{int(win.sum())}/{len(vals)}",
        "hS_pct": round(100.0 * hS),
    }


def _find_parlay_low(
    *,
    pid: int,
    market: str,
    std_line: float,
    parent_line_source: str,
    alt_rows: pd.DataFrame | None,
    draws: np.ndarray,
    sim_sum: dict,
    vals: np.ndarray,
    raw_est: float,
    sd_est: float,
    discrete: bool,
    p_over_offset: float,
    min_s: float,
    min_cv: float,
    fga_s: float,
    fg3a_s: float,
    spread_abs: float | None,
    foul_pct: float,
    b2b: bool,
    long_road_trip: bool,
    altitude: bool,
    status: str,
    p: ModelParams,
    prob_fn=None,
    mkt_center: float | None = None,
    role_ok: bool = True,
    all_real_over: dict[float, tuple[float, str]] | None = None,
) -> dict | None:
    """Encuentra el mejor escalón de línea baja (OVER) en rango 1.30–1.75 decimal."""
    candidates: list[dict] = []
    real_map: dict[float, tuple[float, str]] = dict(all_real_over) if all_real_over else {}
    if alt_rows is not None and not alt_rows.empty:
        valid = alt_rows[alt_rows["over_dec"].notna()]
        for ln, grp in valid.groupby("line"):
            ln_f = float(ln)
            best_row = grp.loc[grp["over_dec"].idxmax()]
            dec_b = float(best_row["over_dec"])
            cur = real_map.get(ln_f)
            if cur is None or dec_b > cur[0]:
                real_map[ln_f] = (dec_b, str(best_row["book"]))
    seen_real_lines: set[float] = set(real_map.keys())

    def _eval_candidate(ln_f: float, dec: float, book: str, is_real_alt: bool) -> dict | None:
        if is_real_alt:
            if ln_f < 0.5 or ln_f > std_line + 0.01:
                return None
            if abs(ln_f - std_line) <= 0.01 and dec >= 1.72:
                return None
        else:
            if ln_f < 0.5 or ln_f > std_line - 0.49:
                return None

        if prob_fn is not None:
            p_real = float(prob_fn(ln_f))
        else:
            po_raw, _, pp = sim.probs_from_draws(draws, ln_f)
            p_sim = po_raw / max(1e-9, 1.0 - pp)
            w = np.where(np.arange(len(vals)) < 10, 1.0, 0.4)
            emp = (float((w * (vals > ln_f)).sum()) + 2.0) / (float((w * (vals != ln_f)).sum()) + 4.0)
            p_real = _clip(p.w_dist * p_sim + (1.0 - p.w_dist) * emp + p_over_offset * 0.4, 0.05, 0.97)

        if p_real < 0.58:
            return None

        win = vals > ln_f
        n5, n10, nS = len(vals[:5]), len(vals[:10]), len(vals)
        h5_r = float(win[:5].mean()) if n5 else 0.0
        h10_r = float(win[:10].mean()) if n10 else 0.0
        hS_r = float(win.mean()) if nS else 0.0
        emp_p20 = float(np.percentile(vals, 20)) if nS >= 5 else sim_sum["p20"]

        sc = _score_parlay_candidate(
            line=ln_f, odds_dec=dec, p_real=p_real, is_real_alt=is_real_alt,
            vals=vals, sim_draws=draws, sim_sum=sim_sum,
            min_s=min_s, min_cv=min_cv, fga_s=fga_s, fg3a_s=fg3a_s, market=market,
            spread_abs=spread_abs, foul_pct=foul_pct, b2b=b2b,
            long_road_trip=long_road_trip, altitude=altitude, status=status,
        )
        l5_ok = (n5 < 5) or (h5_r >= 0.80) or (h5_r >= 0.60 and h10_r >= 0.80 and p_real >= 0.75)
        l10_ok = (n10 < 8) or (h10_r >= 0.80) or (h10_r >= 0.70 and h5_r >= 0.80 and hS_r >= 0.72)
        s_ok = (nS < 8) or (hS_r >= 0.70)
        floor_ok = sim_sum["p20"] >= ln_f - 0.5 and emp_p20 >= ln_f - 1.0
        blowout_bad = spread_abs is not None and spread_abs >= 12.5 and min_s >= 24.0
        rec_ok = bool(
            role_ok
            and not blowout_bad
            and p_real >= 0.72
            and sc["prob_edge_pts"] >= -4.5
            and l5_ok and l10_ok and s_ok and floor_ok
            and sc["parlay_score"] >= 61.0
        )
        return {
            "line": ln_f, "odds_dec": round(dec, 3), "book": book,
            "is_real_alt": is_real_alt, "p_real": p_real, "rec_ok": rec_ok, **sc,
        }

    # A) Líneas alternas reales en prop_alt_lines / prop_lines
    for ln_f, (dec, book) in sorted(real_map.items()):
        if not (p.parlay_min_odds <= dec <= p.parlay_max_odds):
            continue
        cand = _eval_candidate(ln_f, dec, book, True)
        if cand is not None:
            candidates.append(cand)

    # B) Si ya existe una escalera real de líneas alternas de las casas, NO inventar escalones estimados
    has_real_alt_ladder = any(ln < std_line - 0.01 for ln in real_map)
    if not has_real_alt_ladder:
        mc = mkt_center if (mkt_center is not None and mkt_center == mkt_center) else (raw_est if raw_est == raw_est else sim_sum["mean"])
        sd_book = max(0.55, 0.75 * sd_est)
        max_steps = int(min(12, math.floor(std_line)))
        for k in range(1, max_steps + 1):
            ln_f = round((std_line - k) * 2) / 2
            if ln_f < 0.5 or ln_f in seen_real_lines:
                continue
            po_m, pu_m, _ = dist.probs(mc, sd_book, ln_f, discrete)
            po_mkt = po_m / max(1e-9, po_m + pu_m)
            step_scale = 2.5 if market == "PTS" else 1.0
            alt_vig = 0.045 + 0.015 * min(max(1.0, (std_line - ln_f) / step_scale), 4.0)
            imp_est = _clip(po_mkt + alt_vig, 0.10, 0.95)
            dec_est = round(1.0 / imp_est, 3)
            if not (p.parlay_min_odds <= dec_est <= p.parlay_max_odds):
                continue
            cand = _eval_candidate(ln_f, dec_est, "escalón estimado", False)
            if cand is not None:
                candidates.append(cand)

    if not candidates:
        return None
    # Prefiere candidatas recomendables, luego alternas reales de casas y mayor seguridad/probabilidad
    candidates.sort(key=lambda x: (-int(x["rec_ok"]), -int(x["is_real_alt"]), -x["parlay_score"], -x["p_real"], -x["prob_edge_pts"]))
    return candidates[0]


def _build_safe_parlay(parlay_picks: list[dict], p: ModelParams) -> dict | None:
    """Arma una Combinada Segura Sugerida (2–4 patas, partidos distintos, cuota ~2.00–3.00)."""
    # También ajusta min_prob local de safe_parlay si hay suficientes patas de >=72%
    eligible = [
        x for x in parlay_picks
        if x.get("tier") in ("ÉLITE", "SÓLIDO")
        and x["status"] == "ACTIVO" and x["risk"] != "ALTO" and not x["irregular"]
        and x["parlay_score"] >= p.parlay_min_score and x["p_model"] >= 72.0
    ]
    if len(eligible) < 2:
        return None
    # Mejor pick por jugador, luego partidos distintos
    best_by_player: dict[int, dict] = {}
    for x in eligible:
        cur = best_by_player.get(x["player_id"])
        if cur is None or x["parlay_score"] > cur["parlay_score"]:
            best_by_player[x["player_id"]] = x
    ordered = sorted(best_by_player.values(), key=lambda x: (-x["parlay_score"], -x["prob_edge_pts"]))

    legs: list[dict] = []
    used_games: set[str] = set()
    comb_dec = 1.0
    for cand in ordered:
        gkey = "-".join(sorted((cand["team"], cand["opp"])))
        if gkey in used_games:
            continue
        next_dec = comb_dec * cand["odds_dec"]
        if len(legs) >= 2 and next_dec > p.parlay_target_combo_hi + 0.15:
            continue
        legs.append(cand)
        used_games.add(gkey)
        comb_dec = next_dec
        if len(legs) >= 2 and comb_dec >= p.parlay_target_combo_lo:
            if len(legs) >= 3 or comb_dec >= 2.35:
                break
        if len(legs) >= 4:
            break

    if len(legs) < 2:
        return None
    joint_prob = 1.0
    imp_joint = 1.0
    for lg in legs:
        joint_prob *= lg["p_model"] / 100.0
        imp_joint *= 1.0 / lg["odds_dec"]
    comb_dec = round(comb_dec, 3)
    return {
        "legs": [{
            "id": lg["id"],
            "player_id": lg["player_id"],
            "player": lg["player"],
            "team": lg["team"],
            "opp": lg["opp"],
            "home": lg["home"],
            "market": lg["market"],
            "market_label": lg["market_label"],
            "line": lg["line"],
            "std_line": lg["std_line"],
            "odds_dec": lg["odds_dec"],
            "odds_am": lg["odds_am"],
            "p_model": lg["p_model"],
            "implied": lg["implied"],
            "parlay_score": lg["parlay_score"],
            "is_real_alt": lg["is_real_alt"],
            "top_risk": lg["top_risk"],
            "parent_id": lg["parent_id"],
        } for lg in legs],
        "combined_dec": comb_dec,
        "combined_am": dist.decimal_to_american(comb_dec),
        "joint_prob": round(100.0 * joint_prob, 1),
        "implied_joint_prob": round(100.0 * imp_joint, 1),
        "ev_pct": round(100.0 * (joint_prob * comb_dec - 1.0), 1),
    }


# =============================================================== núcleo
def _load_referees_map(iso: str, D: date, p: ModelParams) -> dict[tuple[str, str], list[str]]:
    df = storage.query("SELECT home, away, officials FROM game_referees WHERE date = ?", (iso,))
    if df.empty and p.referees_enabled and "demo" not in DB_PATH.name and D == today_local():
        try:
            fetched = referees.fetch_referees(D)
            if fetched is not None and not fetched.empty:
                started = storage.started_teams(iso)
                if started:
                    fetched = fetched[~(fetched["home"].isin(started) | fetched["away"].isin(started))]
                if not fetched.empty:
                    storage.upsert_df("game_referees", fetched)
                    df = fetched
        except Exception:  # noqa: BLE001
            pass
    out: dict[tuple[str, str], list[str]] = {}
    if not df.empty:
        for r in df.itertuples(index=False):
            try:
                lst = json.loads(r.officials) if isinstance(r.officials, str) else list(r.officials)
                out[(str(r.home), str(r.away))] = [str(x) for x in lst if str(x).strip()]
            except (ValueError, TypeError):
                continue
    return out


def build_day(D: date, p: ModelParams = PARAMS) -> dict:
    storage.init_db()
    h = load_history(D)
    tp = team_profiles(h)
    lg = league_avgs(tp)
    games = slate(h)
    iso = D.isoformat()
    gl = storage.query("SELECT * FROM game_lines WHERE date = ?", (iso,))
    inj = storage.query("SELECT * FROM injuries WHERE date = ?", (iso,))
    props = storage.query("SELECT * FROM prop_lines WHERE date = ?", (iso,))
    alt_props = storage.query("SELECT * FROM prop_alt_lines WHERE date = ?", (iso,))
    pos = storage.query("SELECT * FROM players")
    pos_map = dict(zip(pos["player_id"], pos["position"])) if not pos.empty else {}
    calib = estimator.load_calibration()
    prob_cal = journal.load_calibration()
    rosters = current_rosters(h, p.active_days)
    vform = features.team_venue_form(h)
    form = {t: {"w": d["overall"]["w"], "l": d["overall"]["l"], "net": d["overall"]["net"], "streak": d["overall"]["streak"]}
            for t, d in vform.items() if d.get("overall")}
    standings_map = features.standings(h)
    dvp_map = features.dvp_profiles(h, pos_map)
    open_map = features.opening_lines(iso)
    refs_map = _load_referees_map(iso, D, p)
    pm_data = prediction_markets.fetch_nba_pm(D) if p.pm_enabled else {"games": {}, "props": {}, "sources": []}

    groups = {pid: g for pid, g in h.pg.groupby("player_id")} if not h.pg.empty else {}
    props_by = {k: g for k, g in props.groupby(["player_norm", "market"])} if not props.empty else {}
    multi_book_slate = bool(not props.empty and int(props["book"].nunique()) >= 3)
    # Combina prop_lines + prop_alt_lines para que la búsqueda de líneas bajas vea todo lo real
    if not alt_props.empty and not props.empty:
        alt_all = pd.concat([alt_props, props], ignore_index=True).drop_duplicates(
            ["player_norm", "market", "line", "book", "source"], keep="first"
        )
    elif not alt_props.empty:
        alt_all = alt_props
    else:
        alt_all = props
    alt_props_by = {k: g for k, g in alt_all.groupby(["player_norm", "market"])} if not alt_all.empty else {}

    picks: list[dict] = []
    parlay_picks: list[dict] = []
    players_payload: dict = {}
    games_payload: list[dict] = []
    pairs: list[dict] = []

    for gm in games.itertuples(index=False):
        line_row = gl[(gl["home"] == gm.home) & (gl["away"] == gm.away)]
        spread_home = None if line_row.empty else line_row.iloc[0]["spread_home"]
        total = None if line_row.empty else line_row.iloc[0]["total"]
        spread_home = None if spread_home is None or pd.isna(spread_home) else float(spread_home)
        total = None if total is None or pd.isna(total) else float(total)
        fat = {t: fatigue(h, t, game_home=gm.home) for t in (gm.home, gm.away)}
        outs = {t: _team_outs(h, t, inj, rosters, p) for t in (gm.home, gm.away)} if not rosters.empty else {}
        doubts = {t: _team_outs(h, t, inj, rosters, p, ("GTD",)) for t in (gm.home, gm.away)} if not rosters.empty else {}
        th2h_home = features.team_h2h(h, gm.home, gm.away)
        th2h_away = features.team_h2h(h, gm.away, gm.home)
        st_home = standings_map.get(gm.home)
        st_away = standings_map.get(gm.away)
        imp = features.game_importance(st_home, st_away)
        ref_crew = referees.crew_metrics(refs_map.get((gm.home, gm.away)))
        pm_game = pm_data["games"].get(tuple(sorted((gm.home, gm.away))))

        games_payload.append(_game_card(
            gm, tp, spread_home, total, fat, outs,
            vform.get(gm.home), vform.get(gm.away), th2h_home,
            st_home, st_away, imp, ref_crew, pm_game,
        ))
        if tp.empty or rosters.empty:
            continue
        for team, opp, is_home, th2h_t in (
            (gm.home, gm.away, True, th2h_home),
            (gm.away, gm.home, False, th2h_away),
        ):
            if team not in tp.index or opp not in tp.index:
                continue
            spread_team = None if spread_home is None else (spread_home if is_home else -spread_home)
            team_ctx = dict(
                team=team, opp=opp, home=is_home, spread_team=spread_team, total=total,
                start_utc=gm.start_utc, fat=fat[team], opp_fat=fat[opp], outs=outs[team], opp_outs=outs[opp],
                tp=tp, lg=lg,
                doubts=[x for x in doubts[team]["fresh"] + doubts[team]["long"]],
                form=form.get(team), opp_form=form.get(opp),
                venue_form=vform.get(team), opp_venue_form=vform.get(opp),
                team_h2h=th2h_t,
                standings=standings_map.get(team), opp_standings=standings_map.get(opp),
                importance=imp, rest_risk=bool(imp["rest_risk"].get(team)),
                referees=ref_crew, pm_game=pm_game, pm_props=pm_data["props"],
                dvp_map=dvp_map, open_map=open_map,
                multi_book_slate=multi_book_slate,
            )
            roster = rosters[(rosters["team"] == team) & (rosters["active"])]
            for r in roster.itertuples(index=False):
                g = groups.get(r.player_id)
                if g is None:
                    continue
                res = _player(
                    h, p, r.player_id, r.player_name, g, team_ctx, inj,
                    props_by, alt_props_by, calib, pos_map.get(r.player_id, ""),
                    pairs, prob_cal,
                )
                if res:
                    rows, p_rows, payload = res
                    picks += rows
                    parlay_picks += p_rows
                    players_payload[str(r.player_id)] = payload

    picks.sort(key=lambda x: -x["rank_score"])
    parlay_picks.sort(key=lambda x: (-x["parlay_score"], -x["prob_edge_pts"]))
    safe_parlay = _build_safe_parlay(parlay_picks, p)

    if pairs:
        storage.upsert_df("estimator_pairs", pd.DataFrame(pairs))
    _started = storage.started_teams(D.isoformat())
    if D >= today_local() and inj.empty:
        for x in picks:
            x["risks"] = [{"label": "Sin reporte de lesionados de hoy: revisa las bajas antes de apostar",
                           "w": 2.0, "sev": "media"}] + x["risks"]
            if x["tier"] == "ÉLITE":
                x["tier"] = "SÓLIDO"
    inj_today = inj[inj["team"].isin(set(games["home"]) | set(games["away"]))] if not inj.empty else inj
    day_meta = storage.get_meta(f"day_refreshed_{iso}", {}) or {}
    n_real = sum(1 for x in picks if x["line_source"] == "mercado")
    return {
        "date": iso,
        "generated_at": iso_now(),
        "summary": {
            "games": len(games),
            "injury_source": day_meta.get("injury_source"),
            "injury_updated": day_meta.get("at"),
            "picks": len(picks),
            "parlay_picks": len(parlay_picks),
            "injury_pdf": storage.get_meta(f"injury_pdf_{iso}"),
            "lines_real": n_real,
            "lines_estimated": len(picks) - n_real,
            "games_pending": int(sum(t not in _started for t in games["home"])) if len(games) else 0,
            "lines_sources": sorted(props["source"].unique().tolist()) if not props.empty else [],
            "pm_sources": pm_data.get("sources", []),
            "referees_count": len(refs_map),
            "history_updated": storage.get_meta("history_updated"),
            "history_games": int(h.tg["game_id"].nunique()) if not h.tg.empty else 0,
            "sim_n": p.sim_n,
        },
        "games": games_payload,
        "injuries": [] if inj_today is None or inj_today.empty else
        inj_today[["team", "player_name", "status", "comment", "source"]].to_dict("records"),
        "picks": picks,
        "parlay_picks": parlay_picks,
        "safe_parlay": safe_parlay,
        "players": players_payload,
        "markets": {m: MARKET_LABELS[m] for m in MARKETS},
        "parlay_config": {"min_odds": p.parlay_min_odds, "max_odds": p.parlay_max_odds},
    }


def _game_card(
    gm, tp, spread_home, total, fat, outs,
    vform_h, vform_a, th2h_h, st_h, st_a, imp, ref_crew, pm_game,
) -> dict:
    def prof(t):
        if tp.empty or t not in tp.index:
            return None
        x = tp.loc[t]
        keys = ["pace", "pace_l10", "pace_rank", "pace_l10_rank", "def_rtg", "def_rtg_rank", "net_rtg",
                "net_rtg_rank", "reb_allowed", "reb_allowed_rank", "oreb_allowed", "oreb_allowed_rank",
                "dreb_allowed", "dreb_allowed_rank", "fg3m_allowed", "fg3m_allowed_rank", "pts_allowed",
                "pts_allowed_rank", "ast_allowed", "ast_allowed_rank", "fta_allowed", "fta_allowed_rank"]
        d = {k: (_r(x[k], 1) if not k.endswith("rank") else int(x[k])) for k in keys}
        d["sample"] = x["sample"]
        return d

    ph, pa = prof(gm.home), prof(gm.away)
    pace_comb = None
    if ph and pa:
        pace_comb = round(((0.6 * ph["pace"] + 0.4 * ph["pace_l10"]) + (0.6 * pa["pace"] + 0.4 * pa["pace_l10"])) / 2, 1)
    return {
        "game_id": gm.game_id, "home": gm.home, "away": gm.away, "start_utc": gm.start_utc,
        "status": gm.status_text, "spread_home": spread_home, "total": total, "pace_combined": pace_comb,
        "home_profile": ph, "away_profile": pa,
        "home_fatigue": fat[gm.home], "away_fatigue": fat[gm.away],
        "home_outs": outs.get(gm.home, {}).get("fresh", []) + outs.get(gm.home, {}).get("long", []) if outs else [],
        "away_outs": outs.get(gm.away, {}).get("fresh", []) + outs.get(gm.away, {}).get("long", []) if outs else [],
        "home_venue_form": vform_h, "away_venue_form": vform_a,
        "team_h2h": th2h_h, "home_standings": st_h, "away_standings": st_a,
        "importance": imp, "referees": ref_crew, "pm": pm_game,
    }


def _player(h, p, pid, name, g, t, inj, props_by, alt_props_by, calib, position, pairs, prob_cal):
    cur = g[g["season"] == h.season]
    prev = g[g["season"] == h.prev_season]
    gp = len(cur)
    if gp < p.min_games:
        return None
    min_s, min_l5, min_l10 = _m(cur["min"]), _m(cur.head(5)["min"]), _m(cur.head(10)["min"])
    if max(min_s, min_l5) < p.min_minutes:
        return None
    pnorm = norm_name(name)
    st_row = inj[inj["player_norm"] == pnorm] if not inj.empty else inj
    status = st_row.iloc[0]["status"] if st_row is not None and not st_row.empty else "ACTIVO"
    status_comment = st_row.iloc[0]["comment"] if status != "ACTIVO" else ""
    t = dict(t)
    t["outs"] = {"fresh": [o for o in t["outs"]["fresh"] if o["player_id"] != int(pid)],
                 "long": [o for o in t["outs"]["long"] if o["player_id"] != int(pid)]}
    tp, lg = t["tp"], t["lg"]
    me, op = tp.loc[t["team"]], tp.loc[t["opp"]]
    h2h_g = g[g["opp"] == t["opp"]].head(6)
    cond = cur[cur["home"] == (1 if t["home"] else 0)]
    other = cur[cur["home"] != (1 if t["home"] else 0)]
    min_cv = float(np.std(cur.head(10)["min"]) / max(min_l10, 1.0))
    min_sd = float(np.std(cur.head(15)["min"], ddof=1)) if gp >= 3 else float("nan")

    ref_crew = t.get("referees")
    ref_foul_factor = ref_crew["foul_factor"] if ref_crew else 1.0
    ref_total_factor = ref_crew["total_factor"] if ref_crew else 1.0
    vf_me = t.get("venue_form") or {}
    vf_op = t.get("opp_venue_form") or {}
    th2h = t.get("team_h2h") or {}

    opp_outs_raw = t.get("opp_outs") or {}
    opp_key_outs = opp_outs_raw.get("fresh", []) + opp_outs_raw.get("long", [])
    opp_outs_min = round(sum(float(o["min"]) for o in opp_key_outs), 1)

    base_ctx = {
        "player_id": int(pid), "player": name, "team": t["team"], "opp": t["opp"], "home": t["home"],
        "status": status, "gp": gp, "min_s": min_s, "min_l5": min_l5, "min_l10": min_l10, "min_cv": min_cv,
        "fga_s": _m(cur["fga"]), "fga_l5": _m(cur.head(5)["fga"]), "fga_l10": _m(cur.head(10)["fga"]),
        "fg3a_s": _m(cur["fg3a"]), "fg3a_l5": _m(cur.head(5)["fg3a"]), "fg3a_l10": _m(cur.head(10)["fg3a"]),
        "fta_s": _m(cur["fta"]), "fta_l5": _m(cur.head(5)["fta"]), "fta_l10": _m(cur.head(10)["fta"]),
        "pf_s": _m(cur["pf"]),
        "b2b": t["fat"]["b2b"], "three_in_four": t["fat"]["three_in_four"],
        "road_trip_len": t["fat"].get("road_trip_len", 0),
        "long_road_trip": t["fat"].get("long_road_trip", False),
        "altitude": t["fat"].get("altitude", False),
        "altitude_venue": t["fat"].get("altitude_venue"),
        "opp_b2b": t["opp_fat"]["b2b"],
        "outs": t["outs"], "opp_outs": opp_key_outs, "opp_outs_min": opp_outs_min, "spread_team": t["spread_team"],
        "spread_abs": None if t["spread_team"] is None else abs(t["spread_team"]),
        "total": t["total"],
        "net_gap": abs(float(me["net_rtg"] - op["net_rtg"])),
        "opp_pace": float(op["pace"]), "opp_pace_l10": float(op["pace_l10"]), "opp_pace_rank": int(op["pace_rank"]),
        "opp_fta_rank": int(op["fta_for_rank"]), "opp_reb": float(op["reb_allowed"]),
        "opp_reb_rank": int(op["reb_allowed_rank"]), "opp_oreb": float(op["oreb_allowed"]),
        "opp_oreb_rank": int(op["oreb_allowed_rank"]), "opp_dreb": float(op["dreb_allowed"]),
        "opp_dreb_rank": int(op["dreb_allowed_rank"]), "opp_ast_rank": int(op["ast_allowed_rank"]),
        "opp_def_rtg": float(op["def_rtg"]), "opp_def_rtg_rank": int(op["def_rtg_rank"]),
        "h2h_n": len(h2h_g), "n_cond": len(cond),
        "referees": ref_crew, "team_h2h": th2h, "importance": t.get("importance"),
        "rest_risk": t.get("rest_risk", False),
    }

    # Ritmo combinado (incorporando levemente ritmo de casa/visita si hay muestra)
    own_pace = 0.6 * me["pace"] + 0.4 * me["pace_l10"]
    opp_pace = 0.6 * op["pace"] + 0.4 * op["pace_l10"]
    me_vs = vf_me.get("home_season" if t["home"] else "away_season")
    op_vs = vf_op.get("away_season" if t["home"] else "home_season")
    if me_vs and me_vs["gp"] >= 6 and me_vs.get("pace"):
        own_pace = 0.8 * own_pace + 0.2 * me_vs["pace"]
    if op_vs and op_vs["gp"] >= 6 and op_vs.get("pace"):
        opp_pace = 0.8 * opp_pace + 0.2 * op_vs["pace"]
    game_pace = (own_pace + opp_pace) / 2
    if th2h.get("n", 0) >= 3 and th2h.get("avg_pace"):
        game_pace = 0.90 * game_pace + 0.10 * th2h["avg_pace"]
    pace_w = 0.5 if t["total"] is not None else 1.0
    f_pace_raw = game_pace / max(own_pace, 85.0)
    f_pace = _clip(f_pace_raw ** pace_w, 0.94, 1.06)

    team_implied = None
    if t["total"] is not None and t["spread_team"] is not None:
        team_implied = t["total"] / 2 - t["spread_team"] / 2
    elif t["total"] is not None:
        team_implied = t["total"] / 2

    # Fatiga (B2B, 3 en 4, gira larga 3+ fuera, altitud DEN/UTA)
    f_fat = (0.97 if t["fat"]["b2b"] else 0.985 if t["fat"]["three_in_four"] else 1.0)
    if t["fat"].get("long_road_trip"):
        f_fat *= 0.988
    if t["fat"].get("altitude"):
        f_fat *= 0.985
    if t["opp_fat"]["b2b"]:
        f_fat *= 1.015

    # Ajuste suave de equipo por forma local/visita y H2H de equipo
    f_team_venue = 1.0
    if me_vs and me_vs["gp"] >= 5 and op_vs and op_vs["gp"] >= 5:
        vgap = _clip((me_vs["net"] - op_vs["net"]) / 20.0, -1.0, 1.0)
        f_team_venue = _clip(1.0 + 0.015 * vgap, 0.98, 1.02)
    f_team_h2h = 1.0
    if th2h.get("n", 0) >= 2 and th2h.get("avg_total") and t["total"]:
        ratio_h2h = th2h["avg_total"] / max(t["total"], 180.0)
        f_team_h2h = _clip(1.0 + 0.20 * (ratio_h2h - 1.0), 0.975, 1.025)

    # Pre-cálculo contextual de las 4 estadísticas base para alimentar el simulador coherente
    dvp_role = features.pos_bucket(position)
    dvp_opp = (t.get("dvp_map") or {}).get((t["opp"], dvp_role)) if dvp_role else None
    open_map = t.get("open_map") or {}
    base_stat_ctx: dict[str, dict] = {}
    proj_by_stat: dict[str, float] = {}
    f_vac_min_cands = []
    for stat_col, mk_base in BASE_MARKET.items():
        vals_b = cur[stat_col].to_numpy(dtype=float)
        l5_b, l10_b, s_b = _m(vals_b[:5]), _m(vals_b[:10]), _m(vals_b)
        if gp < 10 and len(prev):
            s_b = (s_b * gp + _m(prev[stat_col]) * (10 - gp)) / 10
        base_b = l5_b * p.w_l5 + l10_b * p.w_l10 + s_b * p.w_season
        cm_b = _m(cond[stat_col])
        f_sp_b = (_clip(1 + (cm_b / _m(vals_b) - 1) * min(1, len(cond) / 20) * 0.5, 0.92, 1.08)
                  if len(cond) >= 5 and _m(vals_b) > 0 else (p.home_factor if t["home"] else p.road_factor))
        f_sp_b *= f_team_venue if stat_col == "pts" else 1.0
        hm_b = _m(h2h_g[stat_col])
        f_h2h_b = (_clip(1 + (hm_b / base_b - 1) * min(len(h2h_g), 6) / 6 * 0.25, 0.92, 1.08)
                   if len(h2h_g) >= 2 and base_b > 0 else 1.0)
        f_veg_b = (_clip((team_implied / me["pts_for"]) ** VEGAS_EXP[mk_base], 0.94, 1.06)
                   if team_implied is not None and me["pts_for"] > 0 else 1.0)
        key_a = COMP_ALLOWED[stat_col]
        ratio_d = op[key_a + "_100"] / lg[key_a + "_100"] if lg.get(key_a + "_100") else 1.0
        f_def_b = _clip(1 + 0.5 * (ratio_d - 1), 0.92, 1.08)
        if dvp_opp and stat_col in dvp_opp:
            f_def_b = _clip(0.72 * f_def_b + 0.28 * float(dvp_opp[stat_col]), 0.92, 1.08)
        f_vac_b, vac_notes_b, vac_ev_b = _vacancy(h, pid, t["team"], mk_base, t["outs"], g, base_b,
                                                  base_ctx["fga_s"], _m(cur["ast"]), p)
        if f_vac_b != 1.0:
            f_vac_min_cands.append(1.0 + 0.45 * (f_vac_b - 1.0))
        adj_ctx_b = _clip(f_sp_b * f_h2h_b * f_pace * f_veg_b * f_def_b * f_fat * (f_team_h2h if stat_col == "pts" else 1.0),
                          p.adj_low, p.adj_high)
        adj_b = adj_ctx_b * f_vac_b if vac_ev_b else _clip(adj_ctx_b * f_vac_b, p.adj_low, p.adj_high)
        proj_by_stat[stat_col] = max(0.05, base_b * adj_b)
        base_stat_ctx[stat_col] = {
            "f_split": f_sp_b, "f_h2h": f_h2h_b, "f_vegas": f_veg_b,
            "f_def": f_def_b, "f_vac": f_vac_b, "vac_notes": vac_notes_b, "vac_ev": vac_ev_b,
        }

    vegas_pts_factor = base_stat_ctx["pts"]["f_vegas"]
    f_vac_min = _clip(float(np.mean(f_vac_min_cands)) if f_vac_min_cands else 1.0, 0.95, 1.10)

    # Ejecuta simulador Monte Carlo UNA vez por jugador (coherente entre simples y combinadas)
    sim_res = sim.simulate_player(
        date_iso=h.D.isoformat(),
        player_id=int(pid),
        cur=cur,
        prev=prev,
        proj_by_stat=proj_by_stat,
        min_s=min_s,
        min_l5=min_l5,
        min_l10=min_l10,
        min_sd=min_sd,
        f_vac_min=f_vac_min,
        pace_factor=f_pace,
        vegas_pts_factor=vegas_pts_factor,
        ref_foul_factor=ref_foul_factor,
        ref_total_factor=ref_total_factor,
        spread_abs=base_ctx["spread_abs"],
        opp_outs_min=opp_outs_min,
        net_gap=base_ctx["net_gap"],
        pf_s=base_ctx["pf_s"],
        opp_fta_rank=base_ctx["opp_fta_rank"],
        f_fat=f_fat,
        n_sims=p.sim_n,
    )

    rows: list[dict] = []
    p_rows: list[dict] = []
    sim_curves_map: dict[str, list[list[float]]] = {}
    pm_props = t.get("pm_props") or {}

    for market in MARKETS:
        col = COL[market]
        if market == "3PM" and base_ctx["fg3a_l10"] < p.min_3pa:
            continue
        vals = cur[col].to_numpy(dtype=float)
        l5, l10, s_mean = _m(vals[:5]), _m(vals[:10]), _m(vals)
        if gp < 10 and len(prev):
            s_mean = (s_mean * gp + _m(prev[col]) * (10 - gp)) / 10
        base = l5 * p.w_l5 + l10 * p.w_l10 + s_mean * p.w_season
        cond_mean, other_mean = _m(cond[col]), _m(other[col])
        f_split = (_clip(1 + (cond_mean / _m(vals) - 1) * min(1, len(cond) / 20) * 0.5, 0.92, 1.08)
                   if len(cond) >= 5 and _m(vals) > 0 else (p.home_factor if t["home"] else p.road_factor))
        h2h_mean = _m(h2h_g[col])
        f_h2h = (_clip(1 + (h2h_mean / base - 1) * min(len(h2h_g), 6) / 6 * 0.25, 0.92, 1.08)
                 if len(h2h_g) >= 2 and base > 0 else 1.0)
        f_vegas = (_clip((team_implied / me["pts_for"]) ** VEGAS_EXP[market], 0.94, 1.06)
                   if team_implied is not None and me["pts_for"] > 0 else 1.0)
        comps = MARKET_COMPONENTS[market]
        comp_means = {cc: max(_m(cur[cc]), 0.1) for cc in comps}
        tot_c = sum(comp_means.values())
        f_def, def_parts = 0.0, []
        f_dvp_mkt = 0.0
        for cc in comps:
            key_a = COMP_ALLOWED[cc]
            ratio_d = op[key_a + "_100"] / lg[key_a + "_100"] if lg.get(key_a + "_100") else 1.0
            wt_c = comp_means[cc] / tot_c
            f_def += wt_c * (1 + 0.5 * (ratio_d - 1))
            if dvp_opp and cc in dvp_opp:
                f_dvp_mkt += wt_c * float(dvp_opp[cc])
            else:
                f_dvp_mkt += wt_c * 1.0
            extra_txt = ""
            if cc == "reb":
                extra_txt = f" ({op['oreb_allowed']:.1f} Of #{int(op['oreb_allowed_rank'])} · {op['dreb_allowed']:.1f} Def #{int(op['dreb_allowed_rank'])})"
            def_parts.append((cc, int(op[key_a + "_rank"]), float(op[key_a]), extra_txt))
        f_def = _clip(f_def, 0.92, 1.08)
        if dvp_opp:
            f_def = _clip(0.72 * f_def + 0.28 * f_dvp_mkt, 0.92, 1.08)
        f_vac, vac_notes, vac_evidence = _vacancy(h, pid, t["team"], market, t["outs"], g, base,
                                                  base_ctx["fga_s"], _m(cur["ast"]), p)
        adj_ctx = _clip(f_split * f_h2h * f_pace * f_vegas * f_def * f_fat * f_team_venue, p.adj_low, p.adj_high)
        adj = adj_ctx * f_vac if vac_evidence else _clip(adj_ctx * f_vac, p.adj_low, p.adj_high)

        # Usa los draws coherentes del simulador Monte Carlo
        draws = sim_res["draws"][market]
        sim_sum = sim.summarize_draws(draws)
        proj = sim_sum["mean"]
        sd_emp = float(np.std(vals, ddof=1)) if gp >= 3 else float("nan")
        sd = max(sim_sum["sd"], 0.6)
        discrete = market in DISCRETE_MARKETS

        # Línea estándar (conserva momios >= 1.25) y mapa completo de cuotas reales OVER (incl. 1.04–1.24)
        best = _best_line(_sane_lines(props_by.get((pnorm, market)), _m(vals), sd_emp, allow_alt=False))
        raw_alt_df = alt_props_by.get((pnorm, market))
        all_real_over: dict[float, tuple[float, str]] = {}
        if raw_alt_df is not None and not raw_alt_df.empty:
            mean_v = _m(vals)
            sd_v = sd_emp if sd_emp == sd_emp and sd_emp > 0 else max(1.0, 0.35 * max(mean_v, 1.0))
            lo_t = max(3.5 * sd_v, 0.75 * mean_v, 4.0)
            hi_t = max(3.0 * sd_v, 0.60 * mean_v, 2.5)
            ov_df = raw_alt_df[
                raw_alt_df["over_dec"].notna()
                & (raw_alt_df["line"] >= max(0.5, mean_v - lo_t))
                & (raw_alt_df["line"] <= mean_v + hi_t)
                & raw_alt_df["over_dec"].between(1.04, 3.60)
            ]
            for ln_a, ga in ov_df.groupby("line"):
                br = ga.loc[ga["over_dec"].idxmax()]
                all_real_over[float(ln_a)] = (float(br["over_dec"]), str(br["book"]))
        alt_sane = _sane_lines(raw_alt_df, _m(vals), sd_emp, allow_alt=True)
        raw_est = estimator.raw_estimate(l5, l10, s_mean, f_def, f_vac, f_fat)
        est_line = estimator.estimate_line(market, raw_est, calib)
        if best:
            line, line_source = best["line"], "mercado"
            if raw_est == raw_est:
                pairs.append({"date": h.D.isoformat(), "player_norm": pnorm, "market": market,
                              "raw_est": round(raw_est, 3), "line": line})
        else:
            line, line_source = est_line, "estimada"
            if not (line == line) or line < MIN_EST_LINE[market]:
                continue
        if not (line == line):
            continue

        # Línea inflada
        med = float(np.median(vals)) if len(vals) else float("nan")
        sd_ref = sd_emp if sd_emp == sd_emp and sd_emp > 0 else max(1.0, 0.3 * (med if med == med else 1))
        why = None
        if line_source == "mercado" and len(vals) >= 8 and med > 0 and line >= med * p.infl_ratio \
                and not (vac_evidence and f_vac >= 1.05):
            if vals[0] >= med + p.infl_sd * sd_ref:
                why = f"su último partido ({vals[0]:.0f})"
            elif l5 >= p.hot_ratio * med:
                why = f"su racha ({l5:.1f} en los últimos 5)"
        inflated = why is not None

        def hits_fn(arr):
            arr = np.asarray(arr, dtype=float)
            return {"over": int((arr > line).sum()), "under": int((arr < line).sum())}

        c = dict(base_ctx)
        c.update({
            "market": market, "line": line, "line_source": line_source, "proj": proj,
            "sim_p15": sim_sum["p15"], "sim_p20": sim_sum["p20"], "sim_p50": sim_sum["p50"], "sim_p80": sim_sum["p80"],
            "l5": l5, "l10": l10, "season_mean": _m(vals), "cond_mean": cond_mean, "other_mean": other_mean,
            "h2h_mean": h2h_mean, "hits5": hits_fn(vals[:5]), "n5": len(vals[:5]),
            "hits10": hits_fn(vals[:10]), "n10": len(vals[:10]), "hitsS": hits_fn(vals), "nS": len(vals),
            "h2h_hits": hits_fn(h2h_g[col]), "f_vac": f_vac, "vac_notes": vac_notes, "f_vegas": f_vegas,
            "team_implied": team_implied, "def_parts": def_parts, "trap": False,
        })
        est_odds = _estimated_odds(raw_est, dist.blended_sd(market, raw_est if raw_est == raw_est else proj, sd_emp, gp), line, discrete)
        p_over, p_under, p_push = sim.probs_from_draws(draws, line)
        pair = best.get("pair") if best else None
        nv_over, nv_under = dist.no_vig(*(pair or (None, None)))
        pm_ref = pm_props.get((pnorm, market))
        details = _details(c)
        cons_m = (best or {}).get("consensus")
        w_emp_arr = np.where(np.arange(len(vals)) < 10, 1.0, 0.4)
        base_over_risks = _risks("over", c, p)
        doubt_all = [x for x in t.get("doubts", []) if x["player_id"] != pid]
        base_risk_w_for_low = sum(
            sorted(
                ([float(r["w"]) for r in base_over_risks] + ([1.2] if doubt_all else [])),
                reverse=True,
            )[:3]
        )

        # Mapa de pares reales de líneas alternas (para anclar directo si existe a L)
        alt_nv_over: dict[float, float] = {}
        if alt_sane is not None and not alt_sane.empty:
            both_alt = alt_sane.dropna(subset=["over_dec", "under_dec"])
            for ln_a, ga in both_alt.groupby("line"):
                nvs = [dist.no_vig(o, u)[0] for o, u in zip(ga["over_dec"], ga["under_dec"])]
                nvs = [x for x in nvs if x]
                if nvs:
                    alt_nv_over[float(ln_a)] = float(np.median(nvs))

        def _over_prob_at_line(L: float, *, rscore_override: float | None = None, return_precal: bool = False):
            """Probabilidad OVER unificada para cualquier línea L (sin sesgo en líneas bajas)."""
            is_alt_line = abs(L - line) >= 0.49
            po_L, _, pp_L = sim.probs_from_draws(draws, L)
            p_sim_L = po_L / max(1e-9, 1.0 - pp_L)
            # Empirical Bayes: en alternas encoger hacia el simulador (NO hacia 50%)
            if is_alt_line:
                emp_L = (float((w_emp_arr * (vals > L)).sum()) + 3.0 * p_sim_L) / (float((w_emp_arr * (vals != L)).sum()) + 3.0)
            else:
                emp_L = (float((w_emp_arr * (vals > L)).sum()) + 2.0) / (float((w_emp_arr * (vals != L)).sum()) + 4.0)
            p_raw_L = p.w_dist * p_sim_L + (1.0 - p.w_dist) * emp_L
            # Contracción dependiente de distancia (fuerte en líneas estándar AST, mínima en colas bajas)
            base_shrink = 0.78 if (market == "AST" and not is_alt_line) else p.calibration_shrink
            if is_alt_line:
                shrink_eff = base_shrink + (0.97 - base_shrink) * min(1.0, abs(L - line) / max(sd, 1.0))
            else:
                shrink_eff = base_shrink
            p_st_L = _clip(0.5 + shrink_eff * (p_raw_L - 0.5), 0.02, 0.98)

            # Consenso de mercado: ancla directa en alternas reales si existen
            mkt_refs_L: list[tuple[float, float]] = []
            if L in alt_nv_over:
                mkt_refs_L.append((_clip(alt_nv_over[L], 0.03, 0.97), 0.7))
            elif is_alt_line and L in all_real_over:
                p_alt_mkt = _clip((1.0 / all_real_over[L][0]) - 0.04, 0.05, 0.94)
                mkt_refs_L.append((p_alt_mkt, 0.35))
            elif cons_m:
                m_ov = cons_m["p_over"]
                if abs(cons_m["line"] - L) > 1e-6:
                    po_c, _, pp_c = sim.probs_from_draws(draws, cons_m["line"])
                    m_ov += p_sim_L - po_c / max(1e-9, 1.0 - pp_c)
                decay = math.exp(-abs(L - line) / max(sd, 1.0)) if abs(L - line) > 1e-6 else 1.0
                mkt_refs_L.append((_clip(m_ov, 0.03, 0.97), (0.7 if cons_m["n"] >= 3 else 0.5) * decay))
            if pm_ref:
                pm_ov = float(pm_ref["p_over"])
                if abs(pm_ref["line"] - L) > 1e-6:
                    po_pm, _, pp_pm = sim.probs_from_draws(draws, pm_ref["line"])
                    pm_ov += p_sim_L - po_pm / max(1e-9, 1.0 - pp_pm)
                decay_pm = math.exp(-abs(L - pm_ref["line"]) / max(sd, 1.0)) if abs(L - pm_ref["line"]) > 1e-6 else 1.0
                mkt_refs_L.append((_clip(pm_ov, 0.03, 0.97), 0.35 * decay_pm))

            p_bl_L = p_st_L
            if mkt_refs_L:
                w_sum_L = sum(wt for _, wt in mkt_refs_L)
                if w_sum_L > 0.05:
                    p_mk_L = sum(pr * wt for pr, wt in mkt_refs_L) / w_sum_L
                    base_w_mkt = 1.0 - (p.w_model_many_books if (cons_m and cons_m["n"] >= 3) else p.w_model_few_books)
                    if market == "AST" and not is_alt_line:
                        base_w_mkt = min(0.55, base_w_mkt + 0.10)
                    w_mkt_eff = base_w_mkt * min(1.0, w_sum_L / 0.5)
                    p_bl_L = (1.0 - w_mkt_eff) * p_st_L + w_mkt_eff * p_mk_L

            rw = base_risk_w_for_low if rscore_override is None else rscore_override
            r_pen_L = min(0.035, 0.006 * rw) * (4.0 * p_bl_L * (1.0 - p_bl_L))
            p_pre_L = _clip(p_bl_L - r_pen_L, 0.02, 0.98)
            # La curva isotónica PAV fue entrenada solo en líneas estándar (40–68%): no deformar colas bajas
            p_cal_L = p_pre_L if is_alt_line else journal.apply_calibration(p_pre_L, prob_cal)
            if return_precal:
                return p_cal_L, p_pre_L
            return p_cal_L

        # ---- Busca el mejor escalón de línea baja (1.30–1.75) para Parlays
        # Solo estadísticas simples ajustables; clasifica entre Recomendadas y resto del tablero
        parlay_alt = None
        if (market in ("PTS", "REB", "AST", "3PM") and status not in ("OUT", "DOUBTFUL")
                and gp >= 5 and min_s >= 16.0):
            sd_est = dist.blended_sd(market, raw_est if raw_est == raw_est else proj, sd_emp, gp)
            if cons_m:
                mkt_center = cons_m["line"] + (cons_m["p_over"] - 0.5) * 2.0 * sd
            elif line_source == "mercado":
                mkt_center = line
            else:
                mkt_center = raw_est if raw_est == raw_est else sim_sum["mean"]
            role_ok = (status in ("ACTIVO", "PROBABLE") and gp >= 6 and min_s >= 22.0 and min_l5 >= 19.0 and min_cv <= 0.24)
            cand_low = _find_parlay_low(
                pid=int(pid), market=market, std_line=line, parent_line_source=line_source,
                alt_rows=alt_sane, draws=draws, sim_sum=sim_sum, vals=vals,
                raw_est=raw_est, sd_est=sd_est, discrete=discrete,
                p_over_offset=0.0, min_s=min_s, min_cv=min_cv,
                fga_s=base_ctx["fga_s"], fg3a_s=base_ctx["fg3a_s"],
                spread_abs=base_ctx["spread_abs"], foul_pct=sim_res["foul_trouble_pct"],
                b2b=base_ctx["b2b"], long_road_trip=base_ctx["long_road_trip"],
                altitude=base_ctx["altitude"], status=status, p=p,
                prob_fn=_over_prob_at_line,
                mkt_center=mkt_center,
                role_ok=role_ok,
                all_real_over=all_real_over,
            )
            if cand_low:
                f_dec_low, f_am_low = sim.fair_odds_pair(cand_low["p_real"])
                parlay_alt = {
                    "line": cand_low["line"],
                    "odds_dec": cand_low["odds_dec"],
                    "odds_am": dist.decimal_to_american(cand_low["odds_dec"]),
                    "fair_odds_dec": f_dec_low,
                    "fair_odds_am": f_am_low,
                    "book": cand_low["book"],
                    "p_model": round(100.0 * cand_low["p_real"], 1),
                    "implied": cand_low["p_implied"],
                    "prob_edge_pts": cand_low["prob_edge_pts"],
                    "parlay_score": cand_low["parlay_score"],
                    "is_real_alt": cand_low["is_real_alt"],
                    "rec_ok": bool(cand_low["rec_ok"]),
                    "emp_p20": cand_low["emp_p20"],
                    "hit_l5": cand_low["h5"],
                    "hit_l10": cand_low["h10"],
                    "hit_l10_pct": cand_low["h10_pct"],
                    "hit_season": cand_low["hS"],
                    "hit_season_pct": cand_low["hS_pct"],
                }

        # Curva base de simulación para la barra "Mueve la línea" (incluye cuota real de casino si existe)
        extra_set = {ln_a for ln_a in all_real_over if 0.5 <= ln_a <= line + (10.0 if market == "PTS" else 4.0)}
        if parlay_alt:
            extra_set.add(parlay_alt["line"])
        extra_curve = sorted(extra_set) if extra_set else None
        over_curve_pts = sim.build_sim_curve(draws, line, market, p_over_offset=0.0, extra_lines=extra_curve)
        sim_curves_map[market] = [
            (
                [pt["line"], round(100.0 * _over_prob_at_line(pt["line"]), 1), round(all_real_over[pt["line"]][0], 3)]
                if pt["line"] in all_real_over
                else [pt["line"], round(100.0 * _over_prob_at_line(pt["line"]), 1)]
            )
            for pt in over_curve_pts
        ]

        for side in ("over", "under"):
            risks = _risks(side, c, p)
            level, rscore = _risk_level(risks, status)
            over = side == "over"
            p_sim_side = (p_over if over else p_under) / max(1e-9, 1.0 - p_push)
            # Mezcla calibrada: simulador Monte Carlo + tasa empírica real (L10 pesa 1, resto 0.4)
            w_emp = w_emp_arr
            win = (vals > line) if over else (vals < line)
            nopush = vals != line
            emp = (float((w_emp * win).sum()) + 2.0) / (float((w_emp * nopush).sum()) + 4.0)
            n_fresh = len(t["outs"]["fresh"])
            if not over and n_fresh:
                lam = 0.4 if n_fresh == 1 else 0.2
                emp = 0.5 + lam * (emp - 0.5)
            p_raw = p.w_dist * p_sim_side + (1.0 - p.w_dist) * emp
            shrink_side = 0.78 if market == "AST" else p.calibration_shrink
            p_stats = _clip(0.5 + shrink_side * (p_raw - 0.5), 0.02, 0.98)

            # Consenso limpio: casas sin vig + referencia pública de Prediction Markets (si existe)
            p_mkt, p_blend = None, p_stats
            mkt_refs: list[tuple[float, float]] = []
            if cons_m:
                m_over = cons_m["p_over"]
                if cons_m["line"] != line:
                    po_c, _, pp_c = sim.probs_from_draws(draws, cons_m["line"])
                    m_over += p_over / max(1e-9, 1 - p_push) - po_c / max(1e-9, 1 - pp_c)
                m_over = _clip(m_over, 0.03, 0.97)
                mkt_refs.append((m_over if over else 1 - m_over, 0.7 if cons_m["n"] >= 3 else 0.5))
            if pm_ref:
                pm_over = float(pm_ref["p_over"])
                if pm_ref["line"] != line:
                    po_pm, _, pp_pm = sim.probs_from_draws(draws, pm_ref["line"])
                    pm_over += p_over / max(1e-9, 1 - p_push) - po_pm / max(1e-9, 1 - pp_pm)
                pm_over = _clip(pm_over, 0.03, 0.97)
                mkt_refs.append((pm_over if over else 1 - pm_over, 0.35))
            if mkt_refs:
                p_mkt = sum(pr * wt for pr, wt in mkt_refs) / sum(wt for _, wt in mkt_refs)
                w_mod = p.w_model_many_books if (cons_m and cons_m["n"] >= 3) else p.w_model_few_books
                if market == "AST":
                    w_mod = max(0.45, w_mod - 0.10)
                p_blend = w_mod * p_stats + (1.0 - w_mod) * p_mkt

            cons = _consistency(vals, line, side, proj, sd, market, min_s, min_cv,
                                bool(t["outs"]["fresh"] or t["outs"]["long"]), p)
            smean = c["season_mean"]
            hit_s = cons["hits"] / cons["n"] if cons["n"] else 0.0
            floor_pick = bool(cons["tail_ok"]) and hit_s >= p.floor_min_hit and cons["n"] >= 8
            minutes_safe = min_s >= p.minutes_safe and min_cv <= 0.15
            extra = []

            if inflated and over:
                extra.append({"label": f"Línea inflada: la casa la subió por {why}; su nivel normal es {med:.1f}",
                              "w": 1.6, "sev": "media"})
            if over and not inflated and l5 >= p.hot_ratio * smean and line > smean and not floor_pick:
                extra.append({"label": f"Viene en racha ({l5:.1f} L5 vs {smean:.1f} temp.): revisa si la línea ya la descuenta",
                              "w": 1.1, "sev": "baja"})
            if not over and l5 <= smean / p.hot_ratio and line < smean and not floor_pick:
                extra.append({"label": f"Viene en mala racha ({l5:.1f} vs {smean:.1f} temp.): puede rebotar",
                              "w": 1.1, "sev": "baja"})
            if over and market == "AST" and line >= 2.5 and _m(cur["ast"]) < p.playmaker_ast and not floor_pick:
                extra.append({"label": "No es generador principal: sus asistencias dependen de la eficacia ajena",
                              "w": 1.4, "sev": "media"})
            if over and market == "3PM" and line >= 2.5 and base_ctx["fg3a_s"] < p.shooter_3pa and not floor_pick:
                extra.append({"label": "Volumen moderado de triples: requiere buen porcentaje hoy",
                              "w": 1.4, "sev": "media"})
            gap = max(1.0, 0.4 * line)
            busts = int(((vals <= line - gap) if over else (vals >= line + gap)).sum())
            bust_rate = busts / max(1, len(vals))
            if p_mkt is not None and p_stats - p_mkt >= p.market_disagree:
                extra.append({"label": f"Consenso limpio difiere: {100 * p_mkt:.0f}% vs {100 * p_stats:.0f}% del modelo",
                              "w": 1.2, "sev": "media"})
            if not over and market in ("PTS", "PRA", "PR", "PA") and (base_ctx["fga_s"] >= 15 or min_s >= 33):
                extra.append({"label": "“Menos de” a titular de alto volumen: una noche caliente lo supera",
                              "w": 1.3, "sev": "media"})
            role_regress = []
            if market in ("PRA", "PR", "PA", "RA"):
                rnames = {"pts": "puntos", "reb": "rebotes", "ast": "asistencias"}
                for cc in MARKET_COMPONENTS[market]:
                    c_s, c_l5 = _m(cur[cc]), _m(cur.head(5)[cc])
                    if c_s <= 0 or line <= 0:
                        continue
                    hot = c_l5 >= p.combo_role_ratio * c_s and (c_l5 - c_s) >= 1.0
                    cold = c_l5 <= c_s / p.combo_role_ratio and (c_s - c_l5) >= 1.0
                    if c_l5 / line < p.combo_role_share and c_s / line < p.combo_role_share:
                        continue
                    if over and hot:
                        role_regress.append(f"{rnames[cc].capitalize()} L5 ({c_l5:.1f}) muy arriba de su rol ({c_s:.1f})")
                    elif not over and cold:
                        role_regress.append(f"{rnames[cc].capitalize()} L5 ({c_l5:.1f}) muy abajo de su rol ({c_s:.1f})")
                for txt in role_regress:
                    extra.append({"label": txt, "w": 1.2, "sev": "baja"})
            cv_now = cons["cv"] if cons["cv"] is not None else 0.0
            h10r = c["hits10"][side] / max(1, c["n10"])
            clears = (hit_s >= 0.65 and h10r >= 0.70) or (c["n10"] >= 10 and h10r >= 0.80 and (c["hits5"][side] / max(1, c["n5"])) >= 0.80)
            irregular = (len(vals) >= 8 and not clears
                         and (cv_now > p.irr_cv_mult * p.cons_max_cv.get(market, 0.35)
                              or bust_rate > p.irr_bust or min_cv > p.irr_min_cv))
            # Evita triple penalización por volatilidad: agrega SOLO un riesgo dominante
            if len(vals) >= 8 and bust_rate > p.bust_max:
                extra.append({"label": f"Partidos muy {'bajos' if over else 'altos'} con frecuencia ({busts} de {len(vals)})",
                              "w": min(2.0, 1.0 + 4.0 * (bust_rate - p.bust_max)), "sev": "media"})
            elif irregular and not floor_pick:
                extra.append({"label": "Jugador irregular: varianza alta partido a partido", "w": 1.5, "sev": "media"})
            # Riesgos visibles con peso moderado (SIN censura automática)
            doubt = [x for x in t.get("doubts", []) if x["player_id"] != pid]
            if doubt:
                extra.append({"label": "Compañero en duda (" + ", ".join(x["name"] for x in doubt) + "): vigilar confirmación",
                              "w": 1.2, "sev": "media"})
            n5 = min(5, len(vals))
            h5 = int(((vals[:5] > line) if over else (vals[:5] < line)).sum()) if n5 else 0
            recent_against = n5 >= 5 and h5 <= 2
            if recent_against:
                extra.append({
                    "label": f"Racha reciente en contra: {h5} de 5 a favor en esta línea",
                    "w": 1.0 if h5 == 2 else 1.6,
                    "sev": "baja" if h5 == 2 else "media",
                })
            # Movimiento de línea desde la apertura (si existe histórico previo hoy)
            open_ln = open_map.get((pnorm, market)) if line_source == "mercado" else None
            line_move = round(line - open_ln, 1) if open_ln is not None else 0.0
            move_thr = 1.5 if market in ("PTS", "PRA", "PR", "PA") else 1.0
            if open_ln is not None and abs(line_move) >= move_thr:
                against = (not over and line_move > 0) or (over and line_move < 0)
                if against:
                    extra.append({"label": f"Movimiento de mercado en contra: abrió en {open_ln} y pasó a {line}",
                                  "w": 1.1, "sev": "baja"})
            role_up = c["min_l5"] >= c["min_s"] + 3
            if extra:
                risks = sorted(risks + extra, key=lambda r: -r["w"])
                level, rscore = _risk_level(risks, status)

            if over:
                p_cal, p_precal = _over_prob_at_line(line, rscore_override=rscore, return_precal=True)
                # Sincroniza el punto exacto de la línea estándar en la curva compartida
                for pair_pt in sim_curves_map[market]:
                    if abs(pair_pt[0] - line) < 1e-6:
                        pair_pt[1] = round(100.0 * p_cal, 1)
                        break
            else:
                r_pen = min(0.035, 0.006 * rscore) * (4.0 * p_blend * (1.0 - p_blend))
                p_precal = _clip(p_blend - r_pen, 0.02, 0.98)
                p_cal = journal.apply_calibration(p_precal, prob_cal)
            p_win = p_cal * (1 - p_push)

            side_odds = (best or {}).get(side) if best else None
            if side_odds:
                dec, book = side_odds["dec"], side_odds["book"]
            elif line_source == "estimada":
                dec, book = est_odds[side], "estimado"
            else:
                dec, book = dist.american_to_decimal(p.default_odds_american), None
            implied = dist.implied(dec)
            novig = nv_over if over else nv_under
            ev = dist.ev_pct(p_win, p_push, dec)
            fair_dec, fair_am = sim.fair_odds_pair(p_cal)

            # Puntaje combinado (Derechas: valor + probabilidad + consistencia + contexto)
            hh = c["hits5"][side] / max(1, c["n5"]) * 0.30 + c["hits10"][side] / max(1, c["n10"]) * 0.45
            hw = 0.75
            if c["h2h_n"] >= 2:
                hh += c["h2h_hits"][side] / c["h2h_n"] * 0.25
                hw = 1.0
            hit_score = 100 * hh / hw
            z = ((proj - line) if over else (line - proj)) / sd
            margin_score = 50 + 50 * math.tanh(z / 0.75)
            ctx_score = _clip(50 + (250 if over else -250) * (adj - 1), 0, 100)
            classic = 0.40 * hit_score + 0.35 * margin_score + 0.25 * ctx_score
            prob_score = _clip(50 + (100 * p_cal - 50) * 2.5, 0, 100)
            conf = 0.35 * classic + 0.25 * cons["score"] + 0.40 * prob_score - 2.6 * rscore
            if any(r["label"].startswith("Mal historial") for r in risks):
                conf -= 5
            infl_value = inflated and not over and not (t["outs"]["fresh"] or t["outs"]["long"]) and not role_up
            if infl_value:
                conf += 3
            if floor_pick:
                conf += p.floor_bonus
            if minutes_safe:
                conf += 2
            real_price = line_source == "mercado" and side_odds is not None
            if real_price and ev > p.max_believable_ev:
                risks = [{"label": f"Línea sospechosa (+{ev:.0f}% EV): revisa la línea en tu casa",
                          "w": 5.0, "sev": "alta"}] + risks
                level, rscore = "ALTO", rscore + 5
            if real_price and ev < -p.max_overprice:
                conf -= 0.8 * (-ev - p.max_overprice)
            if role_regress:
                conf -= 2.5
            conf = _clip(conf, 0, 100)

            # Niveles de sentido común para Derechas:
            # - Momios estándar (no -200 disfrazados de derecha)
            # - Jugadores establecidos (no rotación de 17 min)
            # - Unders solo en jugadores principales y líneas disponibles en casinos
            n_books_here = int((best or {}).get("n_books", 0))
            multi_book_slate = bool(t.get("multi_book_slate", False))
            odds_ok_derecha = not real_price or (1.72 <= dec <= 2.35)
            regular_ok = gp >= 6 and min_s >= 22.0 and min_l5 >= 18.0
            pts_s_val = _m(cur["pts"])
            under_ok = True
            if not over:
                under_ok = (
                    min_s >= 26.0
                    and min_l10 >= 24.5
                    and (base_ctx["fga_s"] >= 9.5 or pts_s_val >= 12.0)
                    and line >= MIN_UNDER_LINE.get(market, 0.5)
                    and (market != "3PM" or base_ctx["fg3a_s"] >= 4.8)
                    and (not (real_price and multi_book_slate) or (n_books_here >= 2 and ev >= 0.5))
                )
            elite_min_p = 0.61 if market == "AST" else p.elite_prob
            solid_min_p = 0.58 if market == "AST" else (p.over_min_prob if over else 0.56)
            if (status in ("OUT", "DOUBTFUL") or level == "ALTO"
                    or (real_price and ev < -p.max_overprice)
                    or not odds_ok_derecha or not regular_ok or not under_ok):
                tier = "JUSTO"
                if level == "ALTO":
                    conf = min(conf, 59.0)
            elif (conf >= p.elite_score and level == "BAJO" and p_cal >= elite_min_p
                  and cons["score"] >= p.elite_consistency and (over or p_cal >= elite_min_p)):
                tier = "ÉLITE"
            elif conf >= p.solid_score and p_cal >= solid_min_p:
                tier = "SÓLIDO"
            else:
                tier = "JUSTO"

            cond_vals = cond[col].to_numpy(dtype=float)
            venue_hit = float(((cond_vals > line) if over else (cond_vals < line)).mean()) if len(cond_vals) >= 5 else hit_s
            form_me, form_op = t.get("form"), t.get("opp_form")
            form_adj = 0.0
            if form_me and form_op:
                gap_f = _clip((form_me["net"] - form_op["net"]) / 10, -1, 1)
                form_adj = 2.0 * gap_f if over else -1.0 * gap_f
            ev_bonus = _clip(ev * 0.4, -2.0, 5.0) if real_price else 0.0
            rank_score = (0.42 * prob_score + 0.30 * conf + 0.14 * cons["score"] + 10 * venue_hit
                          + form_adj + ev_bonus - (6 if irregular and not floor_pick else 0)
                          - (10 if level == "ALTO" else 2.5 if level == "MEDIO" else 0))
            if status in ("OUT", "DOUBTFUL"):
                rank_score -= 50

            reasons = _reasons(side, c, ev if real_price else None, real_price)
            if infl_value:
                reasons = [f"Línea inflada por {why}; su nivel normal es {med:.1f}."] + reasons[:3]
            if floor_pick:
                reasons = [(f"Pick de piso: P20 histórico {cons['floor']:.1f} supera {line} ({cons['hits']}/{cons['n']} temp.)."
                            if over else
                            f"Pick de piso: P80 histórico {cons['floor']:.1f} bajo {line} ({cons['hits']}/{cons['n']} temp.).")] + reasons[:3]

            # Detalles compactos específicos del mercado (el resto vive una sola vez en players[pid])
            pick_details = [
                ["Consistencia", f"{cons['score']:.0f}/100 · cumplió {cons['hits']}/{cons['n']} · CV {0 if cons['cv'] is None else cons['cv']:.0%}"],
                ["Como " + ("local" if t["home"] else "visitante"),
                 f"cumplió {round(100 * venue_hit)}% " + (f"en {len(cond_vals)} partidos" if len(cond_vals) >= 5 else "(pocos partidos: se usa temporada)")],
                ["Defensa rival en " + MARKET_LABELS[market].lower(),
                 " · ".join(f"{v:.1f} {COMP_LABEL[k]} (#{r}/30){e}" for k, r, v, e in c["def_parts"])],
                ["Simulación Monte Carlo", f"{sim_res['n_sims']} iteraciones · P15 {sim_sum['p15']:.1f} · P20 {sim_sum['p20']:.1f} · P50 {sim_sum['p50']:.1f} · P80 {sim_sum['p80']:.1f}"],
            ]
            if dvp_opp and dvp_role and abs(f_dvp_mkt - 1.0) >= 0.02:
                pct_d = 100.0 * (f_dvp_mkt - 1.0)
                pick_details.append([f"Defensa rival vs posición ({dvp_role})", f"{pct_d:+.1f}% frente al promedio de liga"])
            if open_ln is not None and abs(line_move) >= 0.5:
                pick_details.append(["Movimiento de línea", f"abrió en {open_ln} → ahora {line}"])

            pick_obj = {
                "id": f"{pid}-{market}-{side}", "player_id": int(pid), "player": name, "position": position,
                "team": t["team"], "opp": t["opp"], "home": t["home"], "market": market,
                "market_label": MARKET_LABELS[market], "side": side.upper(),
                "line": line, "line_source": line_source, "est_line": est_line, "book": book,
                "n_books": (best or {}).get("n_books", 0), "odds_dec": round(dec, 3),
                "odds_am": dist.decimal_to_american(dec),
                "fair_odds_dec": fair_dec, "fair_odds_am": fair_am,
                "implied": _r(100 * implied, 1) if implied else None,
                "implied_novig": _r(100 * novig, 1) if novig else None,
                "proj": round(proj, 2), "sd": round(sd, 2), "discrete": discrete,
                "sim_p15": round(sim_sum["p15"], 1), "sim_p20": round(sim_sum["p20"], 1),
                "sim_p50": round(sim_sum["p50"], 1), "sim_p80": round(sim_sum["p80"], 1),
                "sim_prob": round(100.0 * p_sim_side, 1),
                "sim_n": sim_res["n_sims"], "blowout_pct": sim_res["blowout_pct"],
                "foul_trouble_pct": sim_res["foul_trouble_pct"],
                "edge": round((proj - line) if over else (line - proj), 2),
                "edge_pct": round(100 * ((proj - line) if over else (line - proj)) / max(line, 0.5), 1),
                "p_model": round(100 * p_win, 1), "p_push": round(100 * p_push, 1),
                "p_stats": round(100 * p_stats * (1 - p_push), 1), "p_precal": round(100 * p_precal, 2),
                "p_market": round(100 * p_mkt, 1) if p_mkt is not None else None,
                "pm_ref": pm_ref,
                "conf_classic": round(classic, 1),
                "n_market": cons_m["n"] if cons_m else 0, "start_utc": t["start_utc"],
                "ev": round(ev, 1), "ev_real": real_price,
                "hit_l5": f"{c['hits5'][side]}/{c['n5']}", "hit_l10": f"{c['hits10'][side]}/{c['n10']}",
                "hit_l10_pct": round(100 * c["hits10"][side] / max(1, c["n10"]), 0),
                "hit_season": f"{c['hitsS'][side]}/{c['nS']}",
                "h2h": f"{c['h2h_hits'][side]}/{c['h2h_n']}" if c["h2h_n"] else "—",
                "l5": _r(l5), "l10": _r(l10), "season_avg": _r(_m(vals)),
                "min_l5": _r(min_l5), "min_s": _r(min_s),
                "conf": round(conf, 1), "tier": tier, "risk": level, "risk_score": round(rscore, 2),
                "rank_score": round(rank_score, 1), "irregular": bool(irregular and not floor_pick),
                "venue_hit": round(100 * venue_hit), "venue_n": int(len(cond_vals)) if len(cond_vals) >= 5 else 0,
                "form": form_me, "opp_form": form_op,
                "role_regress": bool(role_regress),
                "risks": risks, "reasons": reasons, "trap": bool(c.get("trap")) and not over,
                "status": status, "status_comment": status_comment,
                "vacancy": {"outs": [o["name"] for o in t["outs"]["fresh"] + t["outs"]["long"]],
                            "boost_pct": round(100 * (f_vac - 1), 1)},
                "factors": {"split": round(f_split, 3), "h2h": round(f_h2h, 3), "pace": round(f_pace, 3),
                            "vegas": round(f_vegas, 3), "defense": round(f_def, 3), "fatigue": round(f_fat, 3),
                            "vacancy": round(f_vac, 3), "base": round(base, 2)},
                "details": pick_details,
                "consistency": cons["score"], "consistent": cons["ok"],
                "floor_pick": floor_pick, "minutes_safe": minutes_safe,
                "inflated": inflated, "normal_level": _r(med), "vac_evidence": vac_evidence,
                "b2b": c["b2b"], "three_in_four": c["three_in_four"], "opp_b2b": c["opp_b2b"],
                "road_trip_len": c["road_trip_len"], "long_road_trip": c["long_road_trip"],
                "altitude": c["altitude"], "altitude_venue": c["altitude_venue"],
                "spread_team": t["spread_team"], "total": t["total"],
                "parlay_alt": parlay_alt,
            }
            rows.append(pick_obj)

            # Registro compacto para "Líneas bajas (1.30+)" — riesgo/nivel propios de la línea baja
            if over and parlay_alt is not None:
                _std_only = ("Racha reciente en contra", "Línea inflada", "Partidos muy",
                             "Consenso limpio difiere", "Línea sospechosa", "Mal historial",
                             "Jugador irregular")
                p_low_risks = [r for r in risks if not r["label"].startswith(_std_only)]
                p_low_level, _ = _risk_level(p_low_risks, status)
                top_risk = p_low_risks[0]["label"] if p_low_risks else "Sin riesgos mayores"
                if p_low_level == "ALTO" or not parlay_alt.get("rec_ok"):
                    low_tier = "JUSTO"
                elif parlay_alt["parlay_score"] >= 74.0 and parlay_alt["p_model"] >= 78.0 and p_low_level == "BAJO":
                    low_tier = "ÉLITE"
                else:
                    low_tier = "SÓLIDO"
                p_rows.append({
                    "id": f"{pid}-{market}-over-baja",
                    "parent_id": pick_obj["id"],
                    "mode": "parlay_baja",
                    "player_id": int(pid), "player": name, "position": position,
                    "team": t["team"], "opp": t["opp"], "home": t["home"],
                    "market": market, "market_label": MARKET_LABELS[market], "side": "OVER",
                    "line": parlay_alt["line"], "std_line": line,
                    "line_source": "mercado" if parlay_alt["is_real_alt"] else line_source,
                    "parent_line_source": line_source,
                    "is_real_alt": parlay_alt["is_real_alt"],
                    "book": parlay_alt["book"],
                    "odds_dec": parlay_alt["odds_dec"], "odds_am": parlay_alt["odds_am"],
                    "fair_odds_dec": parlay_alt["fair_odds_dec"], "fair_odds_am": parlay_alt["fair_odds_am"],
                    "p_model": parlay_alt["p_model"], "implied": parlay_alt["implied"],
                    "prob_edge_pts": parlay_alt["prob_edge_pts"],
                    "parlay_score": parlay_alt["parlay_score"],
                    "proj": round(proj, 2), "sd": round(sd, 2), "discrete": discrete,
                    "sim_p15": round(sim_sum["p15"], 1), "sim_p20": round(sim_sum["p20"], 1),
                    "sim_p50": round(sim_sum["p50"], 1), "sim_p80": round(sim_sum["p80"], 1),
                    "emp_p20": parlay_alt["emp_p20"],
                    "hit_l5": parlay_alt["hit_l5"], "hit_l10": parlay_alt["hit_l10"],
                    "hit_l10_pct": parlay_alt["hit_l10_pct"],
                    "hit_season": parlay_alt["hit_season"], "hit_season_pct": parlay_alt["hit_season_pct"],
                    "tier": low_tier, "risk": p_low_level, "irregular": False,
                    "status": status, "status_comment": status_comment,
                    "top_risk": top_risk,
                    "start_utc": t["start_utc"],
                })

    keep = ["game_date", "opp", "home", "min", "fga", "fg3a", "fta", "pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"]

    def pack(df):
        out = df[keep].copy()
        out["game_date"] = out["game_date"].astype(str)
        return out.round(1).to_dict("records")

    player_tech = {
        "shooting_volume": {
            "fga_l5": _r(base_ctx["fga_l5"]), "fga_s": _r(base_ctx["fga_s"]),
            "fg3a_l5": _r(base_ctx["fg3a_l5"]), "fg3a_s": _r(base_ctx["fg3a_s"]),
            "fta_l5": _r(base_ctx["fta_l5"]), "fta_s": _r(base_ctx["fta_s"]),
            "min_l5": _r(min_l5), "min_l10": _r(min_l10), "min_s": _r(min_s),
            "min_cv": round(min_cv, 3),
        },
        "pace": {
            "opp_pace": _r(op["pace"]), "opp_pace_l10": _r(op["pace_l10"]),
            "opp_pace_rank": int(op["pace_rank"]), "game_pace": _r(game_pace),
        },
        "rebounds_allowed": {
            "reb": _r(op["reb_allowed"]), "reb_rank": int(op["reb_allowed_rank"]),
            "oreb": _r(op["oreb_allowed"]), "oreb_rank": int(op["oreb_allowed_rank"]),
            "dreb": _r(op["dreb_allowed"]), "dreb_rank": int(op["dreb_allowed_rank"]),
        },
    }

    payload = {
        "name": name, "team": t["team"], "opp": t["opp"], "position": position, "home": t["home"],
        "form": t.get("form"), "opp_form": t.get("opp_form"),
        "venue_form": vf_me, "opp_venue_form": vf_op,
        "team_h2h": th2h, "standings": t.get("standings"), "opp_standings": t.get("opp_standings"),
        "importance": t.get("importance"), "referees": ref_crew, "pm_game": t.get("pm_game"),
        "sim_curves": sim_curves_map,
        "tech": player_tech,
        "games": pack(cur),  # temporada completa para aciertos exactos en la barra
        "h2h": pack(h2h_g),
        "outs": [o["name"] for o in t["outs"]["fresh"] + t["outs"]["long"]],
        "b2b": t["fat"]["b2b"], "three_in_four": t["fat"]["three_in_four"],
        "road_trip_len": t["fat"].get("road_trip_len", 0),
        "long_road_trip": t["fat"].get("long_road_trip", False),
        "altitude": t["fat"].get("altitude", False),
        "altitude_venue": t["fat"].get("altitude_venue"),
    }
    return rows, p_rows, payload


def calibrate_estimator() -> dict:
    """Recalibra el estimador de líneas con todas las líneas reales vistas hasta hoy."""
    df = storage.query("SELECT market, raw_est, line FROM estimator_pairs")
    pairs = {m: list(zip(g["raw_est"], g["line"])) for m, g in df.groupby("market")} if not df.empty else {}
    return estimator.fit(pairs)
