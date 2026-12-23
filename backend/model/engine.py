"""Motor analítico: proyección ajustada, riesgos, escudo anti-trampa, confianza y +EV."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from .. import journal, storage
from ..common import iso_now, norm_name, today_local
from ..config import DISCRETE_MARKETS, MARKET_COMPONENTS, MARKET_LABELS, MARKETS, PARAMS, ModelParams
from . import dist, estimator, features
from .features import History, current_rosters, fatigue, league_avgs, load_history, slate, team_profiles

COL = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "PRA": "pra", "PR": "pr", "PA": "pa", "RA": "ra"}
COMP_ALLOWED = {"pts": "pts_allowed", "reb": "reb_allowed", "ast": "ast_allowed", "fg3m": "fg3m_allowed"}
COMP_LABEL = {"pts": "puntos", "reb": "rebotes", "ast": "asistencias", "fg3m": "triples"}
BALL_MARKETS = {"PTS", "AST", "PA", "PRA", "PR"}
VEGAS_EXP = {"PTS": 0.6, "PA": 0.55, "PRA": 0.5, "PR": 0.5, "AST": 0.4, "3PM": 0.5, "REB": 0.2, "RA": 0.3}


def _m(x) -> float:
    x = np.asarray(x, dtype=float)
    return float(np.nanmean(x)) if x.size else float("nan")


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


def _r(x, d=1):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), d)


# =============================================================== líneas cargadas
def _sane_lines(rows: pd.DataFrame | None, mean: float, sd_emp: float) -> pd.DataFrame | None:
    """Descarta líneas absurdas para ese jugador (en vivo, alternas o errores de la fuente)
    y momios fuera de rango (más caros que -400 o más altos que +300)."""
    if rows is None or rows.empty or not (mean == mean):
        return rows
    sd = sd_emp if sd_emp == sd_emp and sd_emp > 0 else max(1.0, 0.35 * mean)
    tol = max(3 * sd, 0.6 * mean, 2.5)
    ok = (rows["line"] - mean).abs() <= tol
    for col in ("over_dec", "under_dec"):
        ok &= rows[col].isna() | rows[col].between(1.25, 4.0)
    rows = rows[ok]
    return rows if not rows.empty else None


def _market_consensus(rows: pd.DataFrame) -> dict | None:
    """Probabilidad 'justa' del OVER según varias casas: se quita el margen (vig) de cada
    una y se toma la mediana. Es la referencia más difícil de superar."""
    if rows is None or rows.empty:
        return None
    line = float(rows.groupby("line").size().sort_values(ascending=False).index[0])
    both = rows[(rows["line"] == line)].dropna(subset=["over_dec", "under_dec"])
    probs = [dist.no_vig(o, u)[0] for o, u in zip(both["over_dec"], both["under_dec"])]
    probs = [x for x in probs if x]
    if not probs:
        return None
    return {"line": line, "p_over": float(np.median(probs)), "n": len(probs)}


def _best_line(rows: pd.DataFrame) -> dict | None:
    """Línea a evaluar y mejor momio por lado.

    Si capturaste tu casa (manual), se evalúa SU línea y SU momio, y las demás casas
    sirven solo como consenso del mercado."""
    if rows is None or rows.empty:
        return None
    api_rows = rows[rows["source"] != "manual"]
    manual = rows[rows["source"] == "manual"]
    consensus = _market_consensus(api_rows)
    if not manual.empty:
        rows = manual.sort_values("fetched_at").tail(1)
    counts = rows.groupby("line").size().sort_values(ascending=False)
    line = float(counts.index[0])
    at = rows[rows["line"] == line]
    out = {"line": line, "n_books": int(rows["book"].nunique()), "consensus": consensus}
    for side in ("over", "under"):
        col = f"{side}_dec"
        valid = at[at[col].notna()]
        if valid.empty:
            out[side] = None
            continue
        best = valid.loc[valid[col].idxmax()]
        out[side] = {"dec": float(best[col]), "book": best["book"], "source": best["source"]}
    out["pair"] = None  # par over/under de UNA misma casa para quitar el vig
    same = at.dropna(subset=["over_dec", "under_dec"])
    if not same.empty:
        r = same.iloc[0]
        out["pair"] = (float(r["over_dec"]), float(r["under_dec"]))
    return out


MIN_EST_LINE = {"PTS": 5.5, "REB": 2.5, "AST": 1.5, "3PM": 0.5, "PRA": 9.5, "PR": 7.5, "PA": 7.5, "RA": 3.5}
VIG = 0.045


def _estimated_odds(mkt_mean: float, sd: float, line: float, discrete: bool) -> dict:
    """Momio estimado: probabilidad 'de la casa' (media de mercado) + vig típico ~4.5%.

    Evita el +EV artificial que generaría redondear la línea a .5 sin ajustar el precio
    (en conteos bajos la casa mueve el momio, no la línea)."""
    po, pu, pp = dist.probs(mkt_mean, sd, line, discrete)
    s = max(1e-9, po + pu)
    po, pu = po / s, pu / s
    out = {}
    for side, pr in (("over", po), ("under", pu)):
        imp = _clip(pr + VIG / 2, 0.08, 0.92)
        out[side] = round(1 / imp, 3)
    return out


# =============================================================== contexto de equipo
def _consistency(vals: np.ndarray, line: float, side: str, proj: float, sd: float, market: str,
                 min_avg: float, min_cv: float, has_outs: bool, p: ModelParams) -> dict:
    """Qué tan CONFIABLE es este jugador para esta línea (0-100) y si pasa el filtro estricto."""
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
    # colchón: veces que cumplió con margen (no por medio punto)
    pad = 1.0 if market in DISCRETE_MARKETS else max(1.0, 0.12 * line)
    strong = float(((arr >= line + pad) if over else (arr <= line - pad)).mean())
    floor = float(np.percentile(arr, 20)) if over else float(np.percentile(arr, 80))
    tail_ok = (floor > line) if over else (floor < line)  # su "mal día" típico aún cumple
    cv_max = p.cons_max_cv.get(market, 0.35)
    cv_score = _clip(1 - cv / (2 * cv_max), 0, 1)
    min_score = _clip(1 - min_cv / (2 * p.cons_max_min_cv), 0, 1)
    score = 100 * (0.30 * hit_s + 0.20 * hit_l10 + 0.15 * strong + 0.15 * cv_score
                   + 0.10 * min_score + 0.10 * float(tail_ok))
    z = ((proj - line) if over else (line - proj)) / max(sd, 0.5)
    ok = (n >= p.cons_min_games and min_avg >= p.cons_min_minutes and min_cv <= p.cons_max_min_cv
          and cv <= cv_max and hit_s >= p.cons_min_hit_season and hit_l10 >= p.cons_min_hit_l10
          and z >= p.cons_min_z and not (not over and has_outs))  # UNDER con bajas en su equipo: nunca
    return {"score": round(score, 1), "ok": ok, "n": n, "hits": int(win.sum()), "cv": cv,
            "floor": floor, "strong": strong, "tail_ok": tail_ok}


def _team_outs(h: History, team: str, inj: pd.DataFrame, rosters: pd.DataFrame, p: ModelParams,
               statuses=("OUT", "DOUBTFUL")) -> dict:
    """Bajas clave según el REPORTE DE LESIONADOS (no según con quién jugó).

    Así cuenta también a jugadores recién traspasados que aún no debutan con el equipo
    (p. ej. llegó lesionado). 'fresh' = jugaba con el equipo hasta hace poco (su ausencia
    aún no está en los promedios); 'long' = lleva tiempo fuera.
    """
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
        src = cur if len(cur) >= 3 else hist  # si casi no ha jugado este año, usa la temporada pasada
        mins, fga = _m(src["min"]), _m(src["fga"])
        if not (mins >= p.key_min or fga >= p.key_fga) or len(src) < 3:
            continue
        pid = int(hist.iloc[0]["player_id"])
        played_recent = hist[hist["game_id"].isin(team_games)]["game_id"].nunique()
        item = {"player_id": pid, "name": hist.iloc[0]["player_name"], "status": r.status,
                "min": round(mins, 1), "fga": round(fga, 1)}
        (fresh if played_recent >= 3 or len(team_games) < 3 else long_).append(item)
    return {"fresh": fresh, "long": long_, "team_games_l5": team_games}


def _vacancy(h: History, pid: int, team: str, market: str, outs: dict, g_all: pd.DataFrame, base: float,
             fga_s: float, ast_s: float, p: ModelParams) -> tuple[float, list[str], bool]:
    """Efecto de las bajas usando partidos REALES del jugador sin esos compañeros.

    - Temporada actual y anterior, solo con el mismo equipo y desde que el compañero llegó.
    - Peso por antigüedad (vida media de ~75 días); más de 1 año no cuenta.
    - Si faltan 2+ compañeros y hay 3+ partidos sin todos ellos, se usan esos.
    - Sin pruebas suficientes: impulso genérico pequeño.
    Devuelve (factor, notas para la tarjeta, si hubo evidencia real)."""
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
        """Partidos del jugador sin TODOS esos compañeros, dentro de su etapa en el equipo."""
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
        f = 1 + (lvl / base - 1) * n_eff / (n_eff + 4)   # crece con la muestra (y su antigüedad)
        names = ", ".join(o["name"] for o in out_list)
        note = f"sin {names} ({len(without)} juegos recientes) promedia {lvl:.1f}"
        if with_ is not None and len(with_):
            note += f", contra {_m(with_[col]):.1f} con {'él' if len(out_list) == 1 else 'ellos'}"
        return _clip(f, 0.85, p.vac_cap_evidence), note

    if len(all_outs) >= 2:  # bajas dobles: primero partidos sin TODOS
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
        elif o in outs["fresh"]:  # sin pruebas: impulso genérico moderado
            g = 0.022 if market in BALL_MARKETS else 0.01
            usage = _clip((ast_s / 6) if market == "AST" else (fga_s / 15), 0.5, 1.3)
            factor *= 1 + g * usage
    if len(all_outs) >= 2 and evidence:  # efectos por separado: más prudencia
        factor = 1 + (factor - 1) * 0.75
    cap = p.vac_cap_evidence if evidence else 1.05
    return _clip(factor, 0.85, cap), notes, evidence


# =============================================================== riesgos
def _risks(side: str, c: dict, p: ModelParams) -> list[dict]:
    R = []

    def add(label, w, sev):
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

    if side == "over":
        if c["b2b"]:
            add("Cansancio: jugó ayer", 1.2, "media")
        elif c["three_in_four"]:
            add("Cansancio: 3.er partido en 4 noches", 0.8, "baja")
        spread = c["spread_abs"]
        if c["min_s"] >= 26 and spread is not None and spread >= p.blowout_spread:
            add(f"Partido muy disparejo (ventaja de {spread:.1f} pts): podría descansar al final", 2.0, "alta")
        elif c["min_s"] >= 26 and spread is not None and spread >= 8:
            add(f"Partido disparejo (ventaja de {spread:.1f} pts): posible paliza", 1.0, "media")
        elif c["min_s"] >= 26 and c["net_gap"] is not None and c["net_gap"] >= p.blowout_net:
            add("Hay mucha diferencia de nivel entre los equipos", 1.2, "media")
        if c["min_cv"] > 0.22:
            add("Sus minutos en cancha varían mucho de partido a partido", 1.2, "media")
        if c["min_l5"] < c["min_s"] - 3:
            add(f"Juega menos últimamente ({c['min_l5']:.0f} min vs {c['min_s']:.0f} de promedio)", 1.5, "media")
        if c["pf_s"] >= 3.2 and c["opp_fta_rank"] <= 8:
            add("Comete muchas faltas y el rival provoca muchas: podría salir pronto", 1.0, "media")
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
    s = sum(r["w"] for r in risks)
    if status in ("OUT", "DOUBTFUL") or s >= 4:
        return "ALTO", s
    if s >= 2:
        return "MEDIO", s
    return "BAJO", s


# =============================================================== textos
def _reasons(side: str, c: dict, ev: float | None, real_line: bool) -> list[str]:
    cand: list[tuple[float, str]] = []
    up = side == "over"
    line, proj = c["line"], c["proj"]
    word = "más de" if up else "menos de"
    h10, n10 = c["hits10"][side], c["n10"]
    h5, n5 = c["hits5"][side], c["n5"]
    if n10 and h10 / n10 >= 0.6:
        cand.append((10 * h10 / n10, f"Hizo {word} {line} en {h10} de sus últimos {n10} partidos ({h5} de los últimos {n5})."))
    edge = (proj - line) if up else (line - proj)
    if edge > 0:
        pct = 100 * edge / max(line, 0.5)
        txt = f"Nuestro modelo espera {proj:.1f}, un margen de {abs(edge):.1f} sobre la línea de {line}"
        if real_line and ev is not None and ev > 0:
            txt += f"; el momio paga más de lo que debería (+{ev:.1f}% de valor)"
        cand.append((6 + min(pct, 25) / 3, txt + "."))
    if up and c["f_vac"] > 1.02:
        names = ", ".join(o["name"] for o in c["outs"]["fresh"] + c["outs"]["long"])
        txt = f"Sin {names} en la cancha tendrá más oportunidades (+{100 * (c['f_vac'] - 1):.0f}% esperado)"
        if c["vac_notes"]:
            txt += f"; {c['vac_notes'][0]}"
        cand.append((8.5, txt + "."))
    if not up and not c["outs"]["fresh"] and not c["outs"]["long"]:
        cand.append((2, "Su equipo está completo: no hay bajas que inflen sus números."))
    vol_l5, vol_s, vol_lbl = ((c["fg3a_l5"], c["fg3a_s"], "intentos de triple") if c["market"] == "3PM"
                              else (c["fga_l5"], c["fga_s"], "tiros por partido"))
    if vol_s > 0:
        ratio = vol_l5 / vol_s
        if up and ratio >= 1.1:
            cand.append((6.5, f"Está tirando más: {vol_l5:.1f} {vol_lbl} en sus últimos 5 juegos (promedio {vol_s:.1f})."))
        if not up and ratio <= 0.9:
            cand.append((6.5, f"Está tirando menos: {vol_l5:.1f} {vol_lbl} en sus últimos 5 juegos (promedio {vol_s:.1f})."))
    pr = c["opp_pace_rank"]
    if up and pr <= 8:
        cand.append((5.5, f"El rival juega rápido (el {pr}.º más rápido de 30): más jugadas para sumar."))
    if not up and pr >= 23:
        cand.append((5.5, f"El rival juega lento (el {pr}.º de 30 en velocidad): menos jugadas."))
    for comp, rank, val, extra in c["def_parts"]:
        if up and rank <= 8:
            cand.append((6 + (9 - rank) / 3, f"La defensa rival es débil en {COMP_LABEL[comp]}: permite {val:.1f} por partido (de las {rank} más permisivas)."))
        if not up and rank >= 23:
            cand.append((6 + (rank - 22) / 3, f"La defensa rival es fuerte en {COMP_LABEL[comp]}: permite solo {val:.1f} por partido."))
    hn = c["h2h_n"]
    if hn >= 2:
        hh = c["h2h_hits"][side]
        if hh / hn >= 0.67:
            cand.append((7, f"Contra {c['opp']} le va bien para este lado: {hh} de {hn} veces (promedio {c['h2h_mean']:.1f})."))
    if c["n_cond"] >= 5 and c["season_mean"] > 0:
        diff = c["cond_mean"] / c["season_mean"] - 1
        lugar = "local" if c["home"] else "visitante"
        if (up and diff >= 0.04) or (not up and diff <= -0.04):
            cand.append((4.5, f"Jugando de {lugar} promedia {c['cond_mean']:.1f} (su promedio general es {c['season_mean']:.1f})."))
    if c["team_implied"] is not None:
        if up and c["f_vegas"] >= 1.025:
            cand.append((4, f"Las casas esperan un partido de muchos puntos: {c['team_implied']:.0f} para su equipo."))
        if not up and c["f_vegas"] <= 0.975:
            cand.append((4, f"Las casas esperan un partido de pocos puntos: {c['team_implied']:.0f} para su equipo."))
    cand.sort(key=lambda x: -x[0])
    out = [t for _, t in cand[:4]]
    fillers = [f"El modelo espera {proj:.1f} frente a la línea de {line}.",
               f"Hizo {word} {line} en {h10} de sus últimos {n10} partidos."]
    for f in fillers:  # señal débil: se muestran los datos tal cual, sin adornar
        if len(out) >= 2:
            break
        out.append(f)
    return out[:4]


def _details(c: dict) -> list[list[str]]:
    lugar = "local" if c["home"] else "visitante"
    m = MARKET_LABELS[c["market"]].lower()
    h2h = (f"{c['h2h_n']} partidos, promedio {c['h2h_mean']:.1f}") if c["h2h_n"] else "No se han enfrentado recientemente"
    rows = [
        ["Promedio reciente", f"{c['l5']:.1f} (últimos 5) · {c['l10']:.1f} (últimos 10) · {c['season_mean']:.1f} (temporada)"],
        ["Minutos en cancha", f"{c['min_l5']:.0f} min recientes · {c['min_s']:.0f} min de promedio"],
        ["Tiros por partido", f"{c['fga_l5']:.1f} recientes · {c['fga_s']:.1f} de promedio (triples intentados: {c['fg3a_l5']:.1f})"],
        [f"Jugando de {lugar}", f"{c['cond_mean']:.1f} de promedio en {c['n_cond']} partidos" if c["n_cond"] else "Sin datos suficientes"],
        [f"Contra {c['opp']}", h2h],
        ["Velocidad del rival", f"El {c['opp_pace_rank']}.º más rápido de 30 equipos"],
        ["Rebotes que permite el rival", f"{c['opp_reb']:.1f} por partido (el {c['opp_reb_rank']}.º que más permite)"],
        [f"Defensa rival en {m}", " · ".join(f"permite {v:.1f} {COMP_LABEL[k]} (lugar {r} de 30)" for k, r, v, _ in c["def_parts"])],
    ]
    ctx = []
    if c["spread_team"] is not None:
        ctx.append("su equipo es favorito" if c["spread_team"] < 0 else "su equipo no es favorito")
    if c["total"] is not None:
        ctx.append(f"se esperan {c['total']:.0f} puntos en total")
    if c["b2b"]:
        ctx.append("jugó ayer")
    if c["opp_b2b"]:
        ctx.append("el rival jugó ayer")
    if ctx:
        rows.append(["Contexto", ", ".join(ctx).capitalize()])
    return rows


# =============================================================== núcleo
_OPEN: dict = {}  # líneas de apertura del día que se está calculando


def casino_risk(*, over: bool, market: str, line: float, open_line: float | None, dec: float | None,
                real_price: bool, season: float, l5: float, l10: float, min_s: float, min_l5: float,
                vol_s: float, vol_l5: float, has_outs: bool, p: ModelParams) -> list[dict]:
    """Etiquetas RIESGO DE CASINAZO. No ocultan el pick: solo advierten y restan confianza."""
    tags = []
    move = None if open_line is None else line - open_line
    thr = p.casino_move_big if market in ("PTS", "PRA", "PR", "PA") else p.casino_move_small
    moved = move is not None and ((move >= thr) if over else (move <= -thr))
    cheap = real_price and dec is not None and dec < p.casino_min_odds
    if cheap or moved:
        why = []
        if moved:
            why.append(f"la línea se movió de {open_line:g} a {line:g}")
        if cheap:
            why.append(f"el momio bajó a {dec:.2f} ({dist.decimal_to_american(dec):+.0f})")
        severe = (cheap and dec < p.casino_extreme_odds) or (moved and abs(move) >= 2 * thr)
        tags.append({"kind": "libros", "label": "RIESGO DE CASINAZO (Ajuste de libros): " + " y ".join(why),
                     "move": None if move is None else round(move, 1), "open_line": open_line, "dec": dec,
                     "severe": bool(severe)})
    hot_ratio = max(l5, l10) / season if season > 0 else 0
    hot = (hot_ratio >= p.casino_streak_ratio) if over else (season > 0 and min(l5, l10) / season
                                                            <= 1 / p.casino_streak_ratio)
    vol_jump = (not has_outs and min_s > 0 and vol_s > 0
                and (min_l5 >= p.casino_volume_jump * min_s or vol_l5 >= p.casino_volume_jump * vol_s))
    inflated_vs_base = season > 0 and ((line >= p.casino_line_vs_base * season) if over
                                       else (line <= season / p.casino_line_vs_base))
    if hot and (moved or cheap or inflated_vs_base or vol_jump):
        porque = ("subieron la línea" if moved or inflated_vs_base else
                  "el momio está castigado" if cheap else "su volumen reciente es atípico")
        tags.append({"kind": "racha", "label": (
            f"RIESGO DE CASINAZO (Racha / Ajuste): viene {'muy arriba' if over else 'muy abajo'} de su nivel "
            f"({max(l5, l10) if over else min(l5, l10):.1f} reciente vs {season:.1f} en la temporada) y {porque}"),
            "move": None if move is None else round(move, 1), "open_line": open_line, "dec": dec,
            "severe": bool((moved or cheap) and (hot_ratio >= p.casino_extreme_ratio if over else
                                                  season > 0 and min(l5, l10) / season <= 1 / p.casino_extreme_ratio))})
    return tags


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
    global _OPEN
    _OPEN = features.opening_lines(iso)
    pos = storage.query("SELECT * FROM players")
    pos_map = dict(zip(pos["player_id"], pos["position"])) if not pos.empty else {}
    calib = estimator.load_calibration()
    prob_cal = journal.load_calibration()
    rosters = current_rosters(h, p.active_days)
    form = _team_form(h)
    groups = {pid: g for pid, g in h.pg.groupby("player_id")} if not h.pg.empty else {}
    props_by = {k: g for k, g in props.groupby(["player_norm", "market"])} if not props.empty else {}

    picks, players_payload, games_payload = [], {}, []
    pairs: list[dict] = []
    for gm in games.itertuples(index=False):
        line_row = gl[(gl["home"] == gm.home) & (gl["away"] == gm.away)]
        spread_home = None if line_row.empty else line_row.iloc[0]["spread_home"]
        total = None if line_row.empty else line_row.iloc[0]["total"]
        spread_home = None if spread_home is None or pd.isna(spread_home) else float(spread_home)
        total = None if total is None or pd.isna(total) else float(total)
        fat = {t: fatigue(h, t) for t in (gm.home, gm.away)}
        outs = {t: _team_outs(h, t, inj, rosters, p) for t in (gm.home, gm.away)} if not rosters.empty else {}
        doubts = {t: _team_outs(h, t, inj, rosters, p, ("GTD",)) for t in (gm.home, gm.away)} \
            if not rosters.empty else {}
        games_payload.append(_game_card(gm, tp, spread_home, total, fat, outs))
        if tp.empty or rosters.empty:
            continue
        for team, opp, is_home in ((gm.home, gm.away, True), (gm.away, gm.home, False)):
            if team not in tp.index or opp not in tp.index:
                continue
            spread_team = None if spread_home is None else (spread_home if is_home else -spread_home)
            team_ctx = dict(team=team, opp=opp, home=is_home, spread_team=spread_team, total=total,
                            start_utc=gm.start_utc,
                            fat=fat[team], opp_fat=fat[opp], outs=outs[team], tp=tp, lg=lg,
                            doubts=[x for x in doubts[team]["fresh"] + doubts[team]["long"]],
                            form=form.get(team), opp_form=form.get(opp))
            roster = rosters[(rosters["team"] == team) & (rosters["active"])]
            for r in roster.itertuples(index=False):
                g = groups.get(r.player_id)
                if g is None:
                    continue
                res = _player(h, p, r.player_id, r.player_name, g, team_ctx, inj, props_by, calib,
                              pos_map.get(r.player_id, ""), pairs, prob_cal)
                if res:
                    rows, payload = res
                    picks += rows
                    players_payload[str(r.player_id)] = payload

    picks.sort(key=lambda x: -x["rank_score"])
    if pairs:
        storage.upsert_df("estimator_pairs", pd.DataFrame(pairs))
    _started = storage.started_teams(D.isoformat())
    if D >= today_local() and inj.empty:  # sin reporte de lesionados de hoy: nada es "Muy recomendable"
        for x in picks:
            x["risks"] = [{"label": "Sin reporte de lesionados de hoy: revisa las bajas antes de apostar",
                           "w": 2.0, "sev": "media"}] + x["risks"]
            if x["tier"] == "ÉLITE":
                x["tier"] = "SÓLIDO"
    inj_today = inj[inj["team"].isin(set(games["home"]) | set(games["away"]))] if not inj.empty else inj
    day_meta = storage.get_meta(f"day_refreshed_{iso}", {}) or {}
    n_real = sum(1 for x in picks if x["line_source"] == "mercado")
    return {
        "date": iso, "generated_at": iso_now(),
        "summary": {
            "games": len(games), "injury_source": day_meta.get("injury_source"),
            "injury_updated": day_meta.get("at"), "picks": len(picks),
            "injury_pdf": storage.get_meta(f"injury_pdf_{iso}"),
            "lines_real": n_real, "lines_estimated": len(picks) - n_real,
            "games_pending": int(sum(t not in _started for t in games["home"])) if len(games) else 0,
            "lines_sources": sorted(props["source"].unique().tolist()) if not props.empty else [],
            "history_updated": storage.get_meta("history_updated"),
            "history_games": int(h.tg["game_id"].nunique()) if not h.tg.empty else 0,
        },
        "games": games_payload,
        "injuries": [] if inj_today is None or inj_today.empty else
        inj_today[["team", "player_name", "status", "comment", "source"]].to_dict("records"),
        "picks": picks,
        "players": players_payload,
        "markets": {m: MARKET_LABELS[m] for m in MARKETS},
    }


def _team_form(h: History) -> dict:
    """Estado de forma: últimos 10 partidos (ganados-perdidos y diferencia de puntos)."""
    tg = h.tg
    if tg.empty or "opp_pts" not in tg.columns:
        return {}
    cur = tg[tg["season"] == h.season].sort_values("game_date", ascending=False)
    out = {}
    for team, g in cur.groupby("team", sort=False):
        g = g.head(10)
        diff = (g["pts"] - g["opp_pts"]).to_numpy(dtype=float)
        if not len(diff):
            continue
        w = int((diff > 0).sum())
        streak, first = 0, diff[0] > 0
        for d in diff:
            if (d > 0) != first:
                break
            streak += 1
        out[team] = {"w": w, "l": len(diff) - w, "net": round(float(diff.mean()), 1),
                     "streak": f"{'G' if first else 'P'}{streak}"}
    return out


def _form_txt(f: dict | None) -> str:
    if not f:
        return "—"
    return f"{f['w']}-{f['l']} en sus últimos {f['w'] + f['l']} (dif. {f['net']:+.1f})"


def _game_card(gm, tp, spread_home, total, fat, outs) -> dict:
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
    }


def _player(h, p, pid, name, g, t, inj, props_by, calib, position, pairs, prob_cal):
    cur = g[g["season"] == h.season]
    prev = g[g["season"] == h.prev_season]
    gp = len(cur)
    if gp < p.min_games:
        return None
    min_s, min_l5 = _m(cur["min"]), _m(cur.head(5)["min"])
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

    base_ctx = {
        "player_id": int(pid), "player": name, "team": t["team"], "opp": t["opp"], "home": t["home"],
        "status": status, "gp": gp, "min_s": min_s, "min_l5": min_l5, "min_l10": _m(cur.head(10)["min"]),
        "min_cv": float(np.std(cur.head(10)["min"]) / max(_m(cur.head(10)["min"]), 1)),
        "fga_s": _m(cur["fga"]), "fga_l5": _m(cur.head(5)["fga"]),
        "fg3a_s": _m(cur["fg3a"]), "fg3a_l5": _m(cur.head(5)["fg3a"]), "fg3a_l10": _m(cur.head(10)["fg3a"]),
        "pf_s": _m(cur["pf"]), "b2b": t["fat"]["b2b"], "three_in_four": t["fat"]["three_in_four"],
        "opp_b2b": t["opp_fat"]["b2b"], "outs": t["outs"], "spread_team": t["spread_team"],
        "spread_abs": None if t["spread_team"] is None else abs(t["spread_team"]), "total": t["total"],
        "net_gap": abs(float(me["net_rtg"] - op["net_rtg"])),
        "opp_pace": float(op["pace"]), "opp_pace_l10": float(op["pace_l10"]), "opp_pace_rank": int(op["pace_rank"]),
        "opp_fta_rank": int(op["fta_for_rank"]), "opp_reb": float(op["reb_allowed"]),
        "opp_reb_rank": int(op["reb_allowed_rank"]), "opp_oreb": float(op["oreb_allowed"]),
        "opp_oreb_rank": int(op["oreb_allowed_rank"]), "opp_dreb": float(op["dreb_allowed"]),
        "opp_dreb_rank": int(op["dreb_allowed_rank"]), "opp_ast_rank": int(op["ast_allowed_rank"]),
        "opp_def_rtg": float(op["def_rtg"]), "opp_def_rtg_rank": int(op["def_rtg_rank"]),
        "h2h_n": len(h2h_g), "n_cond": len(cond),
    }
    # ritmo y Vegas (comunes a todos los mercados)
    own_pace = 0.6 * me["pace"] + 0.4 * me["pace_l10"]
    opp_pace = 0.6 * op["pace"] + 0.4 * op["pace_l10"]
    game_pace = (own_pace + opp_pace) / 2
    pace_w = 0.5 if t["total"] is not None else 1.0
    f_pace_raw = game_pace / own_pace
    team_implied = None
    if t["total"] is not None and t["spread_team"] is not None:
        team_implied = t["total"] / 2 - t["spread_team"] / 2
    elif t["total"] is not None:
        team_implied = t["total"] / 2
    f_fat = (0.97 if t["fat"]["b2b"] else 0.985 if t["fat"]["three_in_four"] else 1.0) * \
        (1.015 if t["opp_fat"]["b2b"] else 1.0)

    rows = []
    for market in MARKETS:
        col = COL[market]
        if market == "3PM" and base_ctx["fg3a_l10"] < p.min_3pa:
            continue
        vals = cur[col].to_numpy(dtype=float)
        l5, l10, s_mean = _m(vals[:5]), _m(vals[:10]), _m(vals)
        if gp < 10 and len(prev):
            s_mean = (s_mean * gp + _m(prev[col]) * (10 - gp)) / 10
        parts = [(l5, p.w_l5), (l10, p.w_l10), (s_mean, p.w_season)]
        base = sum(v * w for v, w in parts) / sum(w for _, w in parts)
        # local / visita
        f_split = 1.0
        cond_mean, other_mean = _m(cond[col]), _m(other[col])
        if len(cond) >= 5 and _m(vals) > 0:
            f_split = _clip(1 + (cond_mean / _m(vals) - 1) * min(1, len(cond) / 20) * 0.5, 0.92, 1.08)
        else:  # pocos partidos como local/visita: efecto promedio de la liga
            f_split = p.home_factor if t["home"] else p.road_factor
        # H2H
        f_h2h, h2h_mean = 1.0, _m(h2h_g[col])
        if len(h2h_g) >= 2 and base > 0:
            f_h2h = _clip(1 + (h2h_mean / base - 1) * min(len(h2h_g), 6) / 6 * 0.25, 0.92, 1.08)
        f_pace = _clip(f_pace_raw ** pace_w, 0.94, 1.06)
        f_vegas = 1.0
        if team_implied is not None and me["pts_for"] > 0:
            f_vegas = _clip((team_implied / me["pts_for"]) ** VEGAS_EXP[market], 0.94, 1.06)
        # defensa específica del rival para el mercado exacto
        comps = MARKET_COMPONENTS[market]
        comp_means = {c: max(_m(cur[c]), 0.1) for c in comps}
        tot = sum(comp_means.values())
        f_def, def_parts = 0.0, []
        for c in comps:
            key = COMP_ALLOWED[c]
            ratio = op[key + "_100"] / lg[key + "_100"] if lg.get(key + "_100") else 1.0
            f_def += (comp_means[c] / tot) * (1 + 0.5 * (ratio - 1))
            extra = ""
            if c == "reb":
                extra = f": {op['oreb_allowed']:.1f} Of (#{int(op['oreb_allowed_rank'])}) y {op['dreb_allowed']:.1f} Def (#{int(op['dreb_allowed_rank'])})"
            def_parts.append((c, int(op[key + "_rank"]), float(op[key]), extra))
        f_def = _clip(f_def, 0.92, 1.08)
        f_vac, vac_notes, vac_evidence = _vacancy(h, pid, t["team"], market, t["outs"], g, base,
                                                  base_ctx["fga_s"], _m(cur["ast"]), p)
        # tope a los SUPUESTOS (rival, ritmo, Vegas…); el efecto de bajas con datos reales va aparte
        adj_ctx = _clip(f_split * f_h2h * f_pace * f_vegas * f_def * f_fat, p.adj_low, p.adj_high)
        adj = adj_ctx * f_vac if vac_evidence else _clip(adj_ctx * f_vac, p.adj_low, p.adj_high)
        proj = base * adj
        sd_emp = float(np.std(vals, ddof=1)) if gp >= 3 else float("nan")
        sd = dist.blended_sd(market, proj, sd_emp, gp)
        discrete = market in DISCRETE_MARKETS

        # ---------------------------------------------- línea: mercado o estimada
        best = _best_line(_sane_lines(props_by.get((pnorm, market)), _m(vals), sd_emp))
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
                continue  # una casa no ofrecería este prop
        if not (line == line):
            continue
        # ---- línea inflada: la casa la subió por un partidazo o una racha (nivel normal = mediana)
        med = float(np.median(vals)) if len(vals) else float("nan")
        sd_ref = sd_emp if sd_emp == sd_emp and sd_emp > 0 else max(1.0, 0.3 * (med if med == med else 1))
        why = None
        if line_source == "mercado" and len(vals) >= 8 and med > 0 and line >= med * p.infl_ratio \
                and not (vac_evidence and f_vac >= 1.05):  # una baja comprobada sí justifica la subida
            if vals[0] >= med + p.infl_sd * sd_ref:
                why = f"su último partido ({vals[0]:.0f})"
            elif l5 >= p.hot_ratio * med:
                why = f"su racha ({l5:.1f} en los últimos 5)"
        inflated = why is not None

        def hits(arr):
            arr = np.asarray(arr, dtype=float)
            return {"over": int((arr > line).sum()), "under": int((arr < line).sum())}

        c = dict(base_ctx)
        c.update({
            "market": market, "line": line, "line_source": line_source, "proj": proj, "l5": l5, "l10": l10,
            "season_mean": _m(vals), "cond_mean": cond_mean, "other_mean": other_mean, "h2h_mean": h2h_mean,
            "hits5": hits(vals[:5]), "n5": len(vals[:5]), "hits10": hits(vals[:10]), "n10": len(vals[:10]),
            "hitsS": hits(vals), "nS": len(vals), "h2h_hits": hits(h2h_g[col]), "f_vac": f_vac,
            "vac_notes": vac_notes, "f_vegas": f_vegas, "team_implied": team_implied, "def_parts": def_parts,
            "trap": False,
        })
        ctx_mult = adj
        est_odds = _estimated_odds(raw_est, sd, line, discrete)
        p_over, p_under, p_push = dist.probs(proj, sd, line, discrete)
        pair = best.get("pair") if best else None
        nv_over, nv_under = dist.no_vig(*(pair or (None, None)))
        details = _details(c)

        for side in ("over", "under"):
            risks = _risks(side, c, p)
            level, rscore = _risk_level(risks, status)
            p_dist_side = (p_over if side == "over" else p_under) / max(1e-9, 1 - p_push)
            # tasa empírica suavizada (L10 pesa 1, resto de temporada 0.4), prior Beta(2,2)
            arr = vals
            w = np.where(np.arange(len(arr)) < 10, 1.0, 0.4)
            win = (arr > line) if side == "over" else (arr < line)
            nopush = arr != line
            emp = (float((w * win).sum()) + 2) / (float((w * nopush).sum()) + 4)
            n_fresh = len(t["outs"]["fresh"])
            if side == "under" and n_fresh:
                lam = 0.4 if n_fresh == 1 else 0.2  # historial con estrellas sanas pierde peso
                emp = 0.5 + lam * (emp - 0.5)
            p_raw = p.w_dist * p_dist_side + (1 - p.w_dist) * emp
            # (1) señal estadística: la del modelo clásico
            p_stats = _clip(0.5 + p.calibration_shrink * (p_raw - 0.5), 0.02, 0.98)
            # (2) mercado como ANCLA: corrige extremos sin borrar la ventaja del modelo
            cons_m = (best or {}).get("consensus")
            p_mkt, p_blend = None, p_stats
            if cons_m:
                m_over = cons_m["p_over"]
                if cons_m["line"] != line:  # la casa usa otra línea: se traslada con nuestra distribución
                    po_c, _, pp_c = dist.probs(proj, sd, cons_m["line"], discrete)
                    m_over += p_over / max(1e-9, 1 - p_push) - po_c / max(1e-9, 1 - pp_c)
                m_over = _clip(m_over, 0.03, 0.97)
                p_mkt = m_over if side == "over" else 1 - m_over
                w_mod = p.w_model_many_books if cons_m["n"] >= 3 else p.w_model_few_books
                p_blend = w_mod * p_stats + (1 - w_mod) * p_mkt
            # (3) reglas aprendidas de tus resultados
            cons = _consistency(vals, line, side, proj, sd, market, min_s, base_ctx["min_cv"],
                                bool(t["outs"]["fresh"] or t["outs"]["long"]), p)
            over = side == "over"
            smean = c["season_mean"]
            hit_s = cons["hits"] / cons["n"] if cons["n"] else 0
            floor_pick = bool(cons["tail_ok"]) and hit_s >= p.floor_min_hit and cons["n"] >= 8
            minutes_safe = min_s >= p.minutes_safe and base_ctx["min_cv"] <= 0.15
            role_block = False
            extra = []
            if inflated and over:
                extra.append({"label": f"Línea inflada: la casa la subió por {why}; su nivel normal es {med:.1f}",
                              "w": 2.0, "sev": "media"})
            # racha: solo importa si la casa YA subió (o bajó) la línea por ella
            if over and not inflated and l5 >= p.hot_ratio * smean and line > smean and not floor_pick:
                extra.append({"label": f"Viene en racha ({l5:.1f} en sus últimos 5 vs {smean:.1f} de promedio): "
                                       f"la línea ya la incluye y suele regresar a su nivel", "w": 1.5, "sev": "media"})
            if not over and l5 <= smean / p.hot_ratio and line < smean and not floor_pick:
                extra.append({"label": f"Viene en mala racha ({l5:.1f} vs {smean:.1f} de promedio): "
                                       f"suele regresar a su nivel", "w": 1.5, "sev": "media"})
            # estadísticas que dependen del rol (Brooks en asistencias)
            if over and market == "AST" and line >= 2.5 and _m(cur["ast"]) < p.playmaker_ast and not floor_pick:
                role_block = True
                extra.append({"label": "No es generador de juego: sus asistencias dependen de que otros anoten",
                              "w": 2.0, "sev": "media"})
            if over and market == "3PM" and line >= 2.5 and base_ctx["fg3a_s"] < p.shooter_3pa and not floor_pick:
                role_block = True
                extra.append({"label": "No es tirador de volumen: necesita una noche caliente para pasar la línea",
                              "w": 2.0, "sev": "media"})
            # tasa de desplome: partidos muy por debajo (o encima) de la línea
            gap = max(1.0, 0.4 * line)
            busts = int(((vals <= line - gap) if over else (vals >= line + gap)).sum())
            bust_rate = busts / max(1, len(vals))
            if len(vals) >= 8 and bust_rate > p.bust_max:
                extra.append({"label": f"Tiene partidos muy {'malos' if over else 'altos'} con frecuencia "
                                       f"({busts} de {len(vals)}) para esta línea",
                              "w": min(3.0, 1.0 + 8 * (bust_rate - p.bust_max)), "sev": "media"})
            if p_mkt is not None and p_stats - p_mkt >= p.market_disagree:
                extra.append({"label": f"El mercado no está de acuerdo: le da {100 * p_mkt:.0f}% "
                                       f"(nuestra estadística {100 * p_stats:.0f}%)", "w": 1.5, "sev": "media"})
            if side == "under" and market in ("PTS", "PRA", "PR", "PA") and \
                    (base_ctx["fga_s"] >= 15 or min_s >= 33):
                extra.append({"label": "“Menos de” a un titular con mucho volumen: un buen partido lo rompe",
                              "w": 1.5, "sev": "media"})
            # combinadas: un componente que viene muy por encima (o debajo) de su rol suele regresar
            role_regress = []
            if market in ("PRA", "PR", "PA", "RA"):
                names = {"pts": "puntos", "reb": "rebotes", "ast": "asistencias"}
                for cc in MARKET_COMPONENTS[market]:
                    c_s, c_l5 = _m(cur[cc]), _m(cur.head(5)[cc])
                    if c_s <= 0 or line <= 0:
                        continue
                    hot = c_l5 >= p.combo_role_ratio * c_s and (c_l5 - c_s) >= 1.0
                    cold = c_l5 <= c_s / p.combo_role_ratio and (c_s - c_l5) >= 1.0
                    if c_l5 / line < p.combo_role_share and c_s / line < p.combo_role_share:
                        continue  # componente chico: no mueve la línea
                    if over and hot:
                        role_regress.append(f"Sus {names[cc]} recientes ({c_l5:.1f}) están muy por encima de su "
                                            f"rol habitual ({c_s:.1f}): lo normal es que regrese a su nivel")
                    elif not over and cold:
                        role_regress.append(f"Sus {names[cc]} recientes ({c_l5:.1f}) están muy por debajo de su "
                                            f"rol habitual ({c_s:.1f}): lo normal es que regrese a su nivel")
                for txt in role_regress:
                    extra.append({"label": txt, "w": 2.0, "sev": "media"})
            # irregular: números o minutos muy cambiantes -> no se recomienda
            cv_now = cons["cv"] if cons["cv"] is not None else 0.0
            # ...pero si a ESTA línea cumple casi siempre, su variación no le afecta (p. ej. Castle 8 de 10)
            h10r = c["hits10"][side] / max(1, c["n10"])
            h5r = c["hits5"][side] / max(1, c["n5"])
            clears = (hit_s >= 0.65 and h10r >= 0.70) or (c["n10"] >= 10 and h10r >= 0.80 and h5r >= 0.80)
            irregular = (len(vals) >= 8 and not clears
                         and (cv_now > p.irr_cv_mult * p.cons_max_cv.get(market, 0.35)
                              or bust_rate > p.irr_bust or base_ctx["min_cv"] > p.irr_min_cv))
            if irregular and not floor_pick:
                extra.append({"label": "Jugador irregular: sus números cambian mucho de un partido a otro",
                              "w": 2.0, "sev": "media"})
            # compañero importante en duda: si juega o no cambia mucho su rol -> no se recomienda fuerte
            doubt = [x for x in t.get("doubts", []) if x["player_id"] != pid]
            if doubt:
                extra.append({"label": "Compañero importante en duda (" + ", ".join(x["name"] for x in doubt)
                                       + "): si juega o no cambia mucho sus números", "w": 2.5, "sev": "media"})
            # la forma reciente contradice el pick (p. ej. "Menos de" a quien pasó la línea 4 de sus últimos 5)
            n5 = min(5, len(vals))
            h5 = int(((vals[:5] > line) if over else (vals[:5] < line)).sum()) if n5 else 0
            recent_against = n5 >= 5 and h5 <= 2
            if recent_against:
                extra.append({"label": f"Sus últimos 5 partidos van en contra: solo {h5} de 5 a favor",
                              "w": 2.5, "sev": "media"})
            role_up = c["min_l5"] >= c["min_s"] + 3
            if extra:
                risks = sorted(risks + extra, key=lambda r: -r["w"])
                level, rscore = _risk_level(risks, status)
            p_cal = _clip(p_blend - min(0.06, 0.01 * rscore), 0.02, 0.98)
            p_precal = p_cal
            p_cal = journal.apply_calibration(p_cal, prob_cal)  # aprende de los resultados reales
            p_win = p_cal * (1 - p_push)

            side_odds = (best or {}).get(side) if best else None
            if side_odds:
                dec, book = side_odds["dec"], side_odds["book"]
            elif line_source == "estimada":
                dec, book = est_odds[side], "estimado"
            else:
                dec, book = dist.american_to_decimal(p.default_odds_american), None
            implied = dist.implied(dec)
            novig = nv_over if side == "over" else nv_under
            ev = dist.ev_pct(p_win, p_push, dec)

            # (4) puntaje combinado 0-100
            hh = c["hits5"][side] / max(1, c["n5"]) * 0.30 + c["hits10"][side] / max(1, c["n10"]) * 0.45
            hw = 0.75
            if c["h2h_n"] >= 2:
                hh += c["h2h_hits"][side] / c["h2h_n"] * 0.25
                hw = 1.0
            hit_score = 100 * hh / hw
            z = ((proj - line) if side == "over" else (line - proj)) / sd
            margin_score = 50 + 50 * math.tanh(z / 0.75)
            ctx_score = _clip(50 + (250 if side == "over" else -250) * (ctx_mult - 1), 0, 100)
            classic = 0.40 * hit_score + 0.35 * margin_score + 0.25 * ctx_score  # el modelo que dio el 10/14
            prob_score = _clip(50 + (100 * p_cal - 50) * 2.5, 0, 100)  # 50%→50 · 60%→75 · 70%→100
            conf = 0.35 * classic + 0.25 * cons["score"] + 0.40 * prob_score - 3.0 * rscore
            if any(r["label"].startswith("Mal historial") for r in risks):
                conf -= 6
            infl_value = (inflated and not over and not (t["outs"]["fresh"] or t["outs"]["long"])
                          and not role_up)  # si juega más minutos, la subida puede ser real
            if infl_value:      # "Menos de" en línea inflada sin bajas que la justifiquen
                conf += 3
            if floor_pick:      # cumple aunque tenga un mal día
                conf += p.floor_bonus
            if minutes_safe:    # titular con minutos asegurados
                conf += 2
            real_price = line_source == "mercado" and side_odds is not None
            if real_price and ev > p.max_believable_ev:  # demasiado bueno para ser verdad
                risks = [{"label": f"Línea sospechosa (valor de +{ev:.0f}%): revisa la línea en tu casa antes de apostar",
                          "w": 5.0, "sev": "alta"}] + risks
                level, rscore = "ALTO", rscore + 5
            if real_price and ev < -p.max_overprice:  # la casa cobra de más: no se recomienda
                conf -= 0.8 * (-ev - p.max_overprice)
            if role_regress:
                conf -= 4
            vol_key = "fg3a" if market == "3PM" else "fga"
            casino = casino_risk(
                over=over, market=market, line=line, open_line=_OPEN.get((pnorm, market)) if real_price else None,
                dec=dec if real_price else None, real_price=real_price, season=_m(vals), l5=_m(vals[:5]),
                l10=_m(vals[:10]), min_s=c["min_s"], min_l5=c["min_l5"], vol_s=c[f"{vol_key}_s"],
                vol_l5=c[f"{vol_key}_l5"], has_outs=bool(t["outs"]["fresh"] or t["outs"]["long"]), p=p)
            if casino:
                risks = [{"label": x["label"], "w": 1.5, "sev": "media"} for x in casino] + risks
                conf -= p.casino_penalty * sum(x["severe"] for x in casino)  # solo extremos restan
            conf = _clip(conf, 0, 100)
            # (5) niveles
            if doubt or recent_against:
                conf = _clip(conf - 5, 0, 100)
            if (role_block or (irregular and not floor_pick) or (real_price and ev < -p.max_overprice)
                    or recent_against or doubt):
                tier = "JUSTO"
            elif level == "ALTO":
                tier, conf = "JUSTO", min(conf, 59.0)
            elif (conf >= p.elite_score and level == "BAJO" and p_cal >= p.elite_prob
                  and cons["score"] >= p.elite_consistency):
                tier = "ÉLITE"
            elif conf >= p.solid_score and p_cal >= p.solid_prob:
                tier = "SÓLIDO"
            else:
                tier = "JUSTO"
            # (5b) lo que los resultados reales dicen que no funciona
            if tier != "JUSTO":
                if market in p.no_recommend_markets:
                    tier = "JUSTO"
                elif market in p.strict_markets and not (floor_pick or (h10r >= 0.80 and hit_s >= 0.65)):
                    tier = "JUSTO"
                elif over and p_cal < p.over_min_prob:
                    tier = "JUSTO"
            if tier == "ÉLITE" and not (floor_pick or market in p.elite_markets
                                        or (not over and cons["score"] >= 55)):
                tier = "SÓLIDO"
            # (6) orden: probabilidad de cobrar + confianza + consistencia + local/visita + forma
            cond_vals = cond[col].to_numpy(dtype=float)
            if len(cond_vals) >= 5:
                venue_hit = float(((cond_vals > line) if over else (cond_vals < line)).mean())
            else:
                venue_hit = hit_s
            form_me, form_op = t.get("form"), t.get("opp_form")
            form_adj = 0.0
            if form_me and form_op:
                gap = _clip((form_me["net"] - form_op["net"]) / 10, -1, 1)
                form_adj = 2.0 * gap if over else -1.0 * gap
            rank_score = (0.45 * prob_score + 0.30 * conf + 0.15 * cons["score"] + 10 * venue_hit
                          + form_adj - (8 if irregular and not floor_pick else 0)
                          - (10 if level == "ALTO" else 3 if level == "MEDIO" else 0))
            if status in ("OUT", "DOUBTFUL"):
                rank_score -= 50
            real = line_source == "mercado" and side_odds is not None
            reasons = _reasons(side, c, ev if real else None, real)
            if infl_value:
                reasons = [f"Línea inflada: la casa la subió por {why}, pero su nivel normal es {med:.1f}. "
                           f"Lo más común es que regrese a su nivel."] + reasons[:3]
            if floor_pick:
                reasons = [(f"Pick de piso: aun en sus peores partidos hace {cons['floor']:.0f}, más que la línea de {line}; "
                            if over else
                            f"Pick de piso: aun en sus mejores partidos se queda en {cons['floor']:.0f}, debajo de {line}; ")
                           + f"cumplió {cons['hits']} de {cons['n']} esta temporada."] + reasons[:3]
            elif cons["ok"]:
                word = "más de" if side == "over" else "menos de"
                reasons = [f"Muy consistente: hizo {word} {line} en {cons['hits']} de {cons['n']} partidos "
                           f"de la temporada, y aun en sus malos días ({cons['floor']:.0f}) cumple."
                           if cons["tail_ok"] else
                           f"Muy consistente: hizo {word} {line} en {cons['hits']} de {cons['n']} partidos "
                           f"de la temporada, con números estables."] + reasons[:3]
            pick_details = details + [["Consistencia", f"{cons['score']:.0f}/100 · cumplió {cons['hits']} de "
                                       f"{cons['n']} · variación {0 if cons['cv'] is None else cons['cv']:.0%}"],
                                      ["Forma de los equipos", f"{t['team']}: {_form_txt(form_me)} · "
                                       f"{t['opp']}: {_form_txt(form_op)}"],
                                      ["Como " + ("local" if t["home"] else "visitante"),
                                       f"cumplió {round(100 * venue_hit)}% "
                                       + (f"en {len(cond_vals)} partidos" if len(cond_vals) >= 5 else
                                          "(pocos partidos: se usa su temporada completa)")]]
            rows.append({
                "id": f"{pid}-{market}-{side}", "player_id": int(pid), "player": name, "position": position,
                "team": t["team"], "opp": t["opp"], "home": t["home"], "market": market,
                "market_label": MARKET_LABELS[market], "side": side.upper(),
                "line": line, "line_source": line_source, "est_line": est_line, "book": book,
                "n_books": (best or {}).get("n_books", 0), "odds_dec": round(dec, 3),
                "odds_am": dist.decimal_to_american(dec), "implied": _r(100 * implied, 1) if implied else None,
                "implied_novig": _r(100 * novig, 1) if novig else None,
                "proj": round(proj, 2), "sd": round(sd, 2), "discrete": discrete,
                "edge": round((proj - line) if side == "over" else (line - proj), 2),
                "edge_pct": round(100 * ((proj - line) if side == "over" else (line - proj)) / max(line, 0.5), 1),
                "p_model": round(100 * p_win, 1), "p_push": round(100 * p_push, 1),
                "p_stats": round(100 * p_stats * (1 - p_push), 1), "p_precal": round(100 * p_precal, 2),
                "p_market": round(100 * p_mkt, 1) if p_mkt is not None else None,
                "conf_classic": round(classic, 1),
                "n_market": cons_m["n"] if cons_m else 0, "start_utc": t["start_utc"],
                "ev": round(ev, 1), "ev_real": real,
                "hit_l5": f"{c['hits5'][side]}/{c['n5']}", "hit_l10": f"{c['hits10'][side]}/{c['n10']}",
                "hit_l10_pct": round(100 * c["hits10"][side] / max(1, c["n10"]), 0),
                "hit_season": f"{c['hitsS'][side]}/{c['nS']}",
                "h2h": f"{c['h2h_hits'][side]}/{c['h2h_n']}" if c["h2h_n"] else "—",
                "l5": _r(l5), "l10": _r(l10), "season_avg": _r(_m(vals)),
                "min_l5": _r(min_l5), "min_s": _r(min_s),
                "conf": round(conf, 1), "tier": tier, "risk": level, "risk_score": round(rscore, 2),
                "rank_score": round(rank_score, 1), "irregular": bool(irregular and not floor_pick),
                "venue_hit": round(100 * venue_hit), "venue_n": int(len(cond_vals)) if len(cond_vals) >= 5 else 0,
                "form": form_me, "opp_form": form_op, "role_regress": bool(role_regress),
                "risks": risks, "reasons": reasons, "trap": bool(c.get("trap")) and side == "under",
                "status": status, "status_comment": status_comment,
                "vacancy": {"outs": [o["name"] for o in t["outs"]["fresh"] + t["outs"]["long"]],
                            "boost_pct": round(100 * (f_vac - 1), 1)},
                "factors": {"split": round(f_split, 3), "h2h": round(f_h2h, 3), "pace": round(f_pace, 3),
                            "vegas": round(f_vegas, 3), "defense": round(f_def, 3), "fatigue": round(f_fat, 3),
                            "vacancy": round(f_vac, 3), "base": round(base, 2)},
                "details": pick_details, "consistency": cons["score"], "consistent": cons["ok"],
                "floor_pick": floor_pick, "minutes_safe": minutes_safe,
                "casino": [x["kind"] for x in casino], "casino_detail": casino,
                "inflated": inflated, "normal_level": _r(med), "vac_evidence": vac_evidence,
                "b2b": c["b2b"], "three_in_four": c["three_in_four"],
                "opp_b2b": c["opp_b2b"], "spread_team": t["spread_team"], "total": t["total"],
            })

    keep = ["game_date", "opp", "home", "min", "fga", "fg3a", "pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"]
    def pack(df):
        out = df[keep].copy()
        out["game_date"] = out["game_date"].astype(str)
        return out.round(1).to_dict("records")

    payload = {"name": name, "team": t["team"], "opp": t["opp"], "position": position, "home": t["home"],
               "form": t.get("form"), "opp_form": t.get("opp_form"),
               "games": pack(cur.head(30)), "h2h": pack(h2h_g),
               "outs": [o["name"] for o in t["outs"]["fresh"] + t["outs"]["long"]],
               "b2b": t["fat"]["b2b"], "three_in_four": t["fat"]["three_in_four"]}
    return rows, payload


def calibrate_estimator() -> dict:
    """Recalibra el estimador de líneas con todas las líneas reales vistas hasta hoy."""
    df = storage.query("SELECT market, raw_est, line FROM estimator_pairs")
    pairs = {m: list(zip(g["raw_est"], g["line"])) for m, g in df.groupby("market")} if not df.empty else {}
    return estimator.fit(pairs)
