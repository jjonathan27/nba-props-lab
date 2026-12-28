"""Construcción de features estrictamente con partidos ANTERIORES a la fecha D (anti-fuga)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import storage
from ..common import previous_season, season_for

STAT_COLS = ["min", "fga", "fg3a", "fg3m", "fta", "pf", "pts", "reb", "oreb", "dreb", "ast", "tov"]


@dataclass
class History:
    D: date
    season: str
    prev_season: str
    pg: pd.DataFrame          # partidos de jugador con fecha < D (temporada actual + anterior)
    tg: pd.DataFrame          # partidos de equipo con fecha < D, con columnas opp_*
    schedule: pd.DataFrame    # agenda completa (para B2B / 3 en 4 y la jornada)


def load_history(D: date) -> History:
    season = season_for(D)
    prev = previous_season(season)
    iso = D.isoformat()
    pg = storage.query(
        "SELECT * FROM player_games WHERE game_date < ? AND season IN (?, ?) AND min > 0",
        (iso, season, prev))
    tg = storage.query("SELECT * FROM team_games WHERE game_date < ? AND season IN (?, ?)",
                       (iso, season, prev))
    sched = storage.query("SELECT * FROM schedule")
    for df in (pg, tg):
        if not df.empty:
            df["game_date"] = pd.to_datetime(df["game_date"]).dt.date
    # fuga cero: doble verificación explícita
    assert pg.empty or (pg["game_date"] < D).all()
    assert tg.empty or (tg["game_date"] < D).all()
    if not pg.empty:
        pg["pra"] = pg["pts"] + pg["reb"] + pg["ast"]
        pg["pr"] = pg["pts"] + pg["reb"]
        pg["pa"] = pg["pts"] + pg["ast"]
        pg["ra"] = pg["reb"] + pg["ast"]
        pg = pg.sort_values("game_date", ascending=False).reset_index(drop=True)
    if not tg.empty:
        tg = _add_opponent(tg)
    return History(D, season, prev, pg, tg, sched)


def _add_opponent(tg: pd.DataFrame) -> pd.DataFrame:
    tg = tg.copy()
    tg["poss"] = tg["fga"] - tg["oreb"] + tg["tov"] + 0.44 * tg["fta"]
    opp = tg[["game_id", "team", "pts", "fga", "fg3m", "fta", "oreb", "dreb", "reb", "ast",
              "tov", "pf", "poss"]].add_prefix("opp_").rename(columns={"opp_game_id": "game_id"})
    m = tg.merge(opp, on="game_id")
    m = m[m["team"] != m["opp_team"]].drop(columns=["opp_team"])
    m["min"] = m["min"].replace(0, 240).fillna(240)
    m["pace"] = 48 * ((m["poss"] + m["opp_poss"]) / 2) / (m["min"] / 5)
    return m.sort_values("game_date", ascending=False).reset_index(drop=True)


# ------------------------------------------------------------------ perfiles de equipo
ALLOWED = {  # columna del rival -> nombre
    "opp_pts": "pts_allowed", "opp_fg3m": "fg3m_allowed", "opp_ast": "ast_allowed",
    "opp_fta": "fta_allowed", "opp_reb": "reb_allowed", "opp_oreb": "oreb_allowed",
    "opp_dreb": "dreb_allowed",
}


def team_profiles(h: History) -> pd.DataFrame:
    """Ritmo, ratings y estadísticas permitidas por equipo con rankings 1-30.

    #1 = más rápido / más permisivo (y #1 en Net Rating = mejor equipo)."""
    tg = h.tg
    if tg.empty:
        return pd.DataFrame()
    cur = tg[tg["season"] == h.season]
    rows = []
    for team, g in tg.groupby("team"):
        gc = cur[cur["team"] == team]
        gp_prev = g[g["season"] == h.prev_season]
        if len(gc) >= 5 or gp_prev.empty:
            src, sample = (gc if len(gc) else g), "actual"
        else:  # inicio de temporada: mezcla actual + cierre de la anterior
            src, sample = pd.concat([gc, gp_prev.head(max(0, 15 - len(gc)))]), "mixta"
        if src.empty:
            continue
        r = {"team": team, "gp": len(gc), "sample": sample}
        r["pace"] = src["pace"].mean()
        r["pace_l10"] = src.head(10)["pace"].mean()
        r["off_rtg"] = 100 * src["pts"].sum() / src["poss"].sum()
        r["def_rtg"] = 100 * src["opp_pts"].sum() / src["opp_poss"].sum()
        r["net_rtg"] = r["off_rtg"] - r["def_rtg"]
        r["pts_for"] = src["pts"].mean()
        r["fta_for"] = src["fta"].mean()
        r["pf_for"] = src["pf"].mean()
        for col, name in ALLOWED.items():
            r[name] = src[col].mean()
            r[name + "_100"] = 100 * src[col].sum() / src["opp_poss"].sum()
        rows.append(r)
    df = pd.DataFrame(rows)
    rank_desc = ["pace", "pace_l10", "def_rtg", "net_rtg", "fta_for", "pf_for"] + list(ALLOWED.values())
    for c in rank_desc:
        df[c + "_rank"] = df[c].rank(ascending=False, method="min").astype(int)
    return df.set_index("team")


def league_avgs(tp: pd.DataFrame) -> dict:
    if tp.empty:
        return {}
    cols = [c for c in tp.columns if c.endswith("_100")] + ["pace", "pts_for"]
    return {c: float(tp[c].mean()) for c in cols}


# ------------------------------------------------------------------ conferencias y altitud
CONFERENCE = {
    "ATL": "Este", "BOS": "Este", "BKN": "Este", "CHA": "Este", "CHI": "Este",
    "CLE": "Este", "DET": "Este", "IND": "Este", "MIA": "Este", "MIL": "Este",
    "NYK": "Este", "ORL": "Este", "PHI": "Este", "TOR": "Este", "WAS": "Este",
    "DAL": "Oeste", "DEN": "Oeste", "GSW": "Oeste", "HOU": "Oeste", "LAC": "Oeste",
    "LAL": "Oeste", "MEM": "Oeste", "MIN": "Oeste", "NOP": "Oeste", "OKC": "Oeste",
    "PHX": "Oeste", "POR": "Oeste", "SAC": "Oeste", "SAS": "Oeste", "UTA": "Oeste",
}
ALTITUDE_VENUES = {"DEN", "UTA"}


# ------------------------------------------------------------------ calendario
def slate(h: History) -> pd.DataFrame:
    s = h.schedule
    return s[s["game_date"] == h.D.isoformat()].copy()


def fatigue(h: History, team: str, game_home: str | None = None) -> dict:
    s = h.schedule
    t_sched = s[(s["home"] == team) | (s["away"] == team)].copy()
    dates = set(pd.to_datetime(t_sched["game_date"]).dt.date) if not t_sched.empty else set()
    D = h.D
    iso = D.isoformat()
    b2b = (D - timedelta(days=1)) in dates
    in4 = sum(1 for k in range(0, 4) if (D - timedelta(days=k)) in dates)

    # Gira larga de visitante (3+ partidos seguidos fuera) y altitud (DEN / UTA)
    road_trip_len = 0
    venue_home = game_home
    if not t_sched.empty:
        up_to = t_sched[t_sched["game_date"] <= iso].sort_values("game_date", ascending=False)
        today_rows = up_to[up_to["game_date"] == iso]
        if venue_home is None and not today_rows.empty:
            venue_home = str(today_rows.iloc[0]["home"])
        for r in up_to.itertuples(index=False):
            if r.away == team:
                road_trip_len += 1
            else:
                break
    elif game_home and game_home != team:
        road_trip_len = 1

    today_is_away = bool(venue_home and venue_home != team)
    altitude = bool(today_is_away and venue_home in ALTITUDE_VENUES)
    return {
        "b2b": b2b,
        "three_in_four": in4 >= 3,
        "road_trip_len": int(road_trip_len),
        "long_road_trip": bool(road_trip_len >= 3),
        "altitude": altitude,
        "altitude_venue": venue_home if altitude else None,
    }


def _summarize_team_slice(g: pd.DataFrame) -> dict | None:
    if g is None or g.empty:
        return None
    diff = (g["pts"] - g["opp_pts"]).to_numpy(dtype=float)
    w = int((diff > 0).sum())
    l_ = int((diff <= 0).sum())
    streak_txt = ""
    if len(diff):
        streak, first = 0, diff[0] > 0
        for d in diff:
            if (d > 0) != first:
                break
            streak += 1
        streak_txt = f"{'G' if first else 'P'}{streak}"
    return {
        "gp": int(len(g)),
        "w": w,
        "l": l_,
        "net": round(float(diff.mean()), 1),
        "pace": round(float(g["pace"].mean()), 1) if "pace" in g.columns and len(g) else None,
        "pts_for": round(float(g["pts"].mean()), 1),
        "pts_against": round(float(g["opp_pts"].mean()), 1),
        "streak": streak_txt,
    }


def team_venue_form(h: History) -> dict:
    """Forma general L10 + rendimiento local en casa y visitante fuera (L10 y temporada).

    Estrictamente con h.tg (game_date < D).
    """
    tg = h.tg
    if tg.empty or "opp_pts" not in tg.columns:
        return {}
    assert (tg["game_date"] < h.D).all()
    cur = tg[tg["season"] == h.season].sort_values("game_date", ascending=False)
    prev = tg[tg["season"] == h.prev_season].sort_values("game_date", ascending=False)
    out: dict = {}
    all_teams = sorted(set(tg["team"].unique()))
    for team in all_teams:
        gt = cur[cur["team"] == team]
        if len(gt) < 3:
            gp_prev = prev[prev["team"] == team]
            gt = pd.concat([gt, gp_prev.head(max(0, 12 - len(gt)))]) if not gp_prev.empty else gt
        if gt.empty:
            continue
        hg = gt[gt["home"] == 1]
        ag = gt[gt["home"] == 0]
        overall = _summarize_team_slice(gt.head(10))
        out[team] = {
            "overall": overall,
            "home_l10": _summarize_team_slice(hg.head(10)),
            "home_season": _summarize_team_slice(hg),
            "away_l10": _summarize_team_slice(ag.head(10)),
            "away_season": _summarize_team_slice(ag),
        }
    return out


def team_h2h(h: History, team_a: str, team_b: str, max_games: int = 8) -> dict:
    """Enfrentamientos directos entre team_a y team_b (temporada actual y anterior, < D)."""
    tg = h.tg
    if tg.empty or "opp_pts" not in tg.columns:
        return {"n": 0, "wins": 0, "losses": 0, "avg_diff": None, "avg_total": None, "avg_pace": None, "recent": []}
    assert (tg["game_date"] < h.D).all()
    sub = tg[(tg["team"] == team_a) & (tg["opp"] == team_b)].sort_values("game_date", ascending=False).head(max_games)
    if sub.empty:
        return {"n": 0, "wins": 0, "losses": 0, "avg_diff": None, "avg_total": None, "avg_pace": None, "recent": []}
    diffs = (sub["pts"] - sub["opp_pts"]).to_numpy(dtype=float)
    totals = (sub["pts"] + sub["opp_pts"]).to_numpy(dtype=float)
    paces = sub["pace"].to_numpy(dtype=float)
    seasons = sub["season"].to_numpy()
    weights = np.array([(1.0 if s == h.season else 0.55) * (0.85 ** i) for i, s in enumerate(seasons)], dtype=float)
    w_sum = max(float(weights.sum()), 1e-9)
    recent = [{
        "date": str(r.game_date),
        "home": bool(r.home),
        "pts": int(round(r.pts)),
        "opp_pts": int(round(r.opp_pts)),
        "total": int(round(r.pts + r.opp_pts)),
        "diff": int(round(r.pts - r.opp_pts)),
        "pace": round(float(r.pace), 1),
    } for r in sub.head(5).itertuples(index=False)]
    return {
        "n": int(len(sub)),
        "wins": int((diffs > 0).sum()),
        "losses": int((diffs < 0).sum()),
        "avg_diff": round(float((diffs * weights).sum() / w_sum), 1),
        "avg_total": round(float((totals * weights).sum() / w_sum), 1),
        "avg_pace": round(float((paces * weights).sum() / w_sum), 1),
        "recent": recent,
    }


def standings(h: History) -> dict[str, dict]:
    """Tabla de posiciones de la temporada actual estrictamente con partidos < D."""
    tg = h.tg
    if tg.empty or "opp_pts" not in tg.columns:
        return {}
    assert (tg["game_date"] < h.D).all()
    cur = tg[tg["season"] == h.season]
    if cur.empty:
        return {}
    rows = []
    for team, g in cur.groupby("team"):
        diff = (g["pts"] - g["opp_pts"]).to_numpy(dtype=float)
        w = int((diff > 0).sum())
        l_ = int((diff <= 0).sum())
        gp = w + l_
        wpct = w / gp if gp else 0.0
        net = 100 * g["pts"].sum() / max(g["poss"].sum(), 1) - 100 * g["opp_pts"].sum() / max(g["opp_poss"].sum(), 1)
        rows.append({
            "team": team,
            "conf": CONFERENCE.get(team, "Oeste"),
            "wins": w,
            "losses": l_,
            "gp": gp,
            "win_pct": round(wpct, 3),
            "net_rtg": round(float(net), 1),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return {}
    df = df.sort_values(["win_pct", "net_rtg"], ascending=[False, False]).reset_index(drop=True)
    df["league_rank"] = range(1, len(df) + 1)
    out: dict[str, dict] = {}
    for conf, cg in df.groupby("conf"):
        cg = cg.sort_values(["win_pct", "net_rtg"], ascending=[False, False]).reset_index(drop=True)
        top_w, top_l = int(cg.iloc[0]["wins"]), int(cg.iloc[0]["losses"])
        if len(cg) >= 10:
            p10_w, p10_l = int(cg.iloc[9]["wins"]), int(cg.iloc[9]["losses"])
        else:
            p10_w, p10_l = int(cg.iloc[-1]["wins"]), int(cg.iloc[-1]["losses"])
        for i, r in cg.iterrows():
            rank = int(i) + 1
            gb = round(((top_w - r.wins) + (r.losses - top_l)) / 2.0, 1)
            gb_playin = 0.0 if rank <= 10 else round(((p10_w - r.wins) + (r.losses - p10_l)) / 2.0, 1)
            out[str(r.team)] = {
                "team": str(r.team),
                "conf": conf,
                "wins": int(r.wins),
                "losses": int(r.losses),
                "gp": int(r.gp),
                "win_pct": float(r.win_pct),
                "net_rtg": float(r.net_rtg),
                "conf_rank": rank,
                "league_rank": int(r.league_rank),
                "gb": max(0.0, gb),
                "gb_playin": max(0.0, gb_playin),
            }
    return out


def game_importance(st_home: dict | None, st_away: dict | None) -> dict:
    """Evalúa importancia competitiva del partido y riesgo de rotación corta / descansos."""
    rest_risk: dict[str, bool] = {}
    if not st_home and not st_away:
        return {"level": "Media", "label": "Temporada regular (sin tabla suficiente)", "rest_risk": rest_risk}
    for st in (st_home, st_away):
        if not st:
            continue
        gp = st["gp"]
        late = gp >= 55
        eliminated = late and st["conf_rank"] >= 13 and st["win_pct"] < 0.35
        locked_top = late and st["conf_rank"] == 1 and st["gp"] >= 70 and st["win_pct"] >= 0.72
        rest_risk[st["team"]] = bool(eliminated or locked_top)
    same_conf = bool(st_home and st_away and st_home["conf"] == st_away["conf"])
    ranks = [s["conf_rank"] for s in (st_home, st_away) if s]
    any_rest = any(rest_risk.values())
    if any_rest and all(rest_risk.values()):
        return {"level": "Baja", "label": "Riesgo alto de rotación corta / descansos", "rest_risk": rest_risk}
    if any_rest:
        return {"level": "Media", "label": "Riesgo de rotación en uno de los equipos", "rest_risk": rest_risk}
    if same_conf and len(ranks) == 2 and all(4 <= r <= 12 for r in ranks):
        return {"level": "Alta", "label": "Pelea directa Playoffs / Play-In", "rest_risk": rest_risk}
    if len(ranks) == 2 and all(r <= 6 for r in ranks):
        return {"level": "Alta", "label": "Duelo directo entre contendientes", "rest_risk": rest_risk}
    if any(r <= 10 for r in ranks):
        return {"level": "Media", "label": "Temporada regular · lucha por clasificación", "rest_risk": rest_risk}
    return {"level": "Baja", "label": "Duelo de parte baja de conferencia", "rest_risk": rest_risk}


# ------------------------------------------------------------------ jugadores
def current_rosters(h: History, active_days: int) -> pd.DataFrame:
    """Último equipo de cada jugador (maneja cambios) + actividad reciente."""
    pg = h.pg
    if pg.empty:
        return pd.DataFrame()
    last = pg.groupby("player_id").first()[["player_name", "team", "game_date"]]
    last["days_since"] = [(h.D - d).days for d in last["game_date"]]
    last["active"] = last["days_since"] <= active_days
    return last.reset_index()


def team_game_ids(h: History, team: str, season: str) -> list[str]:
    tg = h.tg
    return tg[(tg["team"] == team) & (tg["season"] == season)]["game_id"].tolist()


def season_avgs(h: History) -> pd.DataFrame:
    cur = h.pg[h.pg["season"] == h.season]
    if cur.empty:
        return pd.DataFrame()
    agg = cur.groupby("player_id").agg(gp=("game_id", "count"), min=("min", "mean"),
                                       fga=("fga", "mean"), pts=("pts", "mean"))
    return agg


def safe_mean(x) -> float:
    x = np.asarray(x, dtype=float)
    return float(np.nanmean(x)) if x.size else float("nan")


def pos_bucket(pos: str | None) -> str | None:
    """Agrupa posiciones en G / F / C para Defense vs Position (DvP)."""
    s = str(pos or "").strip().upper()
    if not s:
        return None
    if s.startswith("C"):
        return "C"
    if s.startswith(("PF", "SF", "F")):
        return "F"
    if s.startswith(("PG", "SG", "G")):
        return "G"
    return None


def dvp_profiles(h: History, pos_map: dict[int, str]) -> dict[tuple[str, str], dict]:
    """Defensa rival por posición (DvP) por cada 36 min, estrictamente con game_date < D."""
    pg = h.pg
    if pg.empty or not pos_map:
        return {}
    assert (pg["game_date"] < h.D).all()
    bucket_map = {int(pid): pos_bucket(pos) for pid, pos in pos_map.items()}
    df = pg[pg["season"] == h.season].copy()
    if df.empty or df["game_id"].nunique() < 30:
        df = pg.copy()
    df["role"] = df["player_id"].astype(int).map(bucket_map)
    df = df[df["role"].notna() & (df["min"] > 0)]
    if df.empty:
        return {}
    stats = ("pts", "reb", "ast", "fg3m")
    # Promedio de liga por posición (por 36 minutos)
    lg_grp = df.groupby("role")[["min", *stats]].sum()
    lg_rate: dict[tuple[str, str], float] = {}
    for role, row in lg_grp.iterrows():
        m_tot = max(float(row["min"]), 1.0)
        for st in stats:
            lg_rate[(str(role), st)] = 36.0 * float(row[st]) / m_tot

    out: dict[tuple[str, str], dict] = {}
    grp = df.groupby(["opp", "role"])[["min", *stats]].sum()
    gp_cnt = df.groupby(["opp", "role"])["game_id"].nunique()
    for (opp, role), row in grp.iterrows():
        m_tot = max(float(row["min"]), 1.0)
        gp_r = int(gp_cnt.loc[(opp, role)])
        w = gp_r / (gp_r + 25.0)
        entry: dict = {"n": gp_r}
        for st in stats:
            lg_r = lg_rate.get((str(role), st), 0.0)
            if lg_r <= 0.05:
                entry[st] = 1.0
                continue
            tm_r = 36.0 * float(row[st]) / m_tot
            raw_ratio = tm_r / lg_r
            factor = 1.0 + w * (raw_ratio - 1.0)
            entry[st] = round(float(max(0.93, min(1.07, factor))), 4)
        out[(str(opp), str(role))] = entry
    return out


def opening_lines(date_iso: str) -> dict:
    """Primera línea capturada del día por (jugador, estadística): mediana de las casas en la
    primera descarga. Sirve para medir cuánto movieron la línea los libros."""
    from .. import storage
    hist = storage.query("SELECT player_norm, market, line, fetched_at FROM prop_lines_history WHERE date = ?",
                         (date_iso,))
    if hist.empty:
        return {}
    first = hist.groupby(["player_norm", "market"])["fetched_at"].transform("min")
    hist = hist[hist["fetched_at"] == first]
    return {k: float(v) for k, v in hist.groupby(["player_norm", "market"])["line"].median().items()}
