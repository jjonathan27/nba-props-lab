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


# ------------------------------------------------------------------ calendario
def slate(h: History) -> pd.DataFrame:
    s = h.schedule
    return s[s["game_date"] == h.D.isoformat()].copy()


def fatigue(h: History, team: str) -> dict:
    s = h.schedule
    dates = set(pd.to_datetime(s[(s["home"] == team) | (s["away"] == team)]["game_date"]).dt.date)
    D = h.D
    b2b = (D - timedelta(days=1)) in dates
    in4 = sum(1 for k in range(0, 4) if (D - timedelta(days=k)) in dates)
    return {"b2b": b2b, "three_in_four": in4 >= 3}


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
