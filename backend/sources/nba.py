"""Fuentes NBA: stats.nba.com (game logs masivos) y cdn.nba.com (agenda y box scores).

En despliegue local (IP residencial) stats.nba.com responde bien y permite
descargar TODA una temporada de game logs con 1 sola llamada por temporada.
Si falla, el respaldo es cdn.nba.com (box score por partido, con caché permanente).
"""
from __future__ import annotations

import re
import time

import pandas as pd

from ..common import cached_json, http_get, season_for, team_tri

STATS_URL = "https://stats.nba.com/stats/leaguegamelog"
STATS_HEADERS = {
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "Accept-Language": "en-US,en;q=0.9",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
}
SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
BOXSCORE_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{gid}.json"
VALID_PREFIX = ("002", "004", "005", "006")  # regular, playoffs, play-in, final Copa NBA


# ------------------------------------------------------------------ stats.nba.com
def probe_stats(timeout: int = 8) -> bool:
    """¿stats.nba.com responde desde esta conexión? (prueba rápida)."""
    try:
        http_get(STATS_URL, params={"Counter": 0, "Direction": "ASC", "LeagueID": "00", "PlayerOrTeam": "T",
                                    "Season": "2024-25", "SeasonType": "Regular Season", "Sorter": "DATE",
                                    "DateFrom": "04/13/2025", "DateTo": "04/13/2025"},
                 headers=STATS_HEADERS, timeout=timeout, retries=0)
        return True
    except Exception:  # noqa: BLE001
        return False


def _leaguegamelog(season: str, kind: str, season_type: str) -> pd.DataFrame:
    params = {
        "Counter": 0, "DateFrom": "", "DateTo": "", "Direction": "ASC", "LeagueID": "00",
        "PlayerOrTeam": kind, "Season": season, "SeasonType": season_type, "Sorter": "DATE",
    }
    data = http_get(STATS_URL, params=params, headers=STATS_HEADERS, timeout=20, retries=1)
    rs = data["resultSets"][0]
    return pd.DataFrame(rs["rowSet"], columns=rs["headers"])


def fetch_season_logs(season: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Devuelve (player_games, team_games) de una temporada desde stats.nba.com."""
    p_frames, t_frames = [], []
    for st in ("Regular Season", "PlayIn", "Playoffs"):
        try:
            p = _leaguegamelog(season, "P", st)
            time.sleep(0.8)
            t = _leaguegamelog(season, "T", st)
            time.sleep(0.8)
        except Exception:
            if st == "Regular Season":
                raise
            continue
        if not p.empty:
            p_frames.append(p)
        if not t.empty:
            t_frames.append(t)
    if not p_frames:
        return pd.DataFrame(), pd.DataFrame()
    return _shape_players(pd.concat(p_frames), season), _shape_teams(pd.concat(t_frames), season)


def _matchup(m: str) -> tuple[int, str]:
    # "LAL vs. BOS" -> local ; "LAL @ BOS" -> visita
    home = 1 if " vs" in m else 0
    opp = re.split(r" vs\. | @ | vs ", m)[-1].strip()
    return home, team_tri(opp) or opp


def _shape_players(p: pd.DataFrame, season: str) -> pd.DataFrame:
    hm = p["MATCHUP"].map(_matchup)
    out = pd.DataFrame({
        "game_id": p["GAME_ID"].astype(str),
        "player_id": p["PLAYER_ID"].astype(int),
        "player_name": p["PLAYER_NAME"],
        "team": p["TEAM_ABBREVIATION"].map(lambda x: team_tri(x) or x),
        "opp": hm.map(lambda x: x[1]),
        "game_date": p["GAME_DATE"].astype(str).str[:10],
        "season": season,
        "home": hm.map(lambda x: x[0]),
        "min": pd.to_numeric(p["MIN"], errors="coerce"),
        "fga": p["FGA"], "fg3a": p["FG3A"], "fg3m": p["FG3M"], "fta": p["FTA"],
        "pf": p["PF"], "pts": p["PTS"], "reb": p["REB"], "oreb": p["OREB"],
        "dreb": p["DREB"], "ast": p["AST"], "tov": p["TOV"],
        "source": "stats.nba.com",
    })
    return out[out["game_id"].str.startswith(VALID_PREFIX)]


def _shape_teams(t: pd.DataFrame, season: str) -> pd.DataFrame:
    hm = t["MATCHUP"].map(_matchup)
    out = pd.DataFrame({
        "game_id": t["GAME_ID"].astype(str),
        "team": t["TEAM_ABBREVIATION"].map(lambda x: team_tri(x) or x),
        "opp": hm.map(lambda x: x[1]),
        "game_date": t["GAME_DATE"].astype(str).str[:10],
        "season": season,
        "home": hm.map(lambda x: x[0]),
        "min": pd.to_numeric(t["MIN"], errors="coerce"),
        "pts": t["PTS"], "fga": t["FGA"], "fg3m": t["FG3M"], "fta": t["FTA"],
        "oreb": t["OREB"], "dreb": t["DREB"], "reb": t["REB"], "ast": t["AST"],
        "tov": t["TOV"], "pf": t["PF"], "source": "stats.nba.com",
    })
    return out[out["game_id"].str.startswith(VALID_PREFIX)]


def fetch_player_index(season: str) -> pd.DataFrame:
    """Posición de cada jugador (1 llamada por temporada)."""
    data = http_get("https://stats.nba.com/stats/playerindex",
                    params={"LeagueID": "00", "Season": season, "Historical": 0},
                    headers=STATS_HEADERS, timeout=45)
    rs = data["resultSets"][0]
    df = pd.DataFrame(rs["rowSet"], columns=rs["headers"])
    return pd.DataFrame({"player_id": df["PERSON_ID"].astype(int),
                         "position": df.get("POSITION", pd.Series([""] * len(df))).fillna("")})


# ------------------------------------------------------------------ cdn.nba.com
def fetch_schedule(max_age_s: int = 6 * 3600) -> pd.DataFrame:
    data = cached_json("schedule_v2", lambda: http_get(SCHEDULE_URL, headers={
        "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com"}), max_age_s)
    ls = data["leagueSchedule"]
    rows = []
    for gd in ls.get("gameDates", []):
        for g in gd.get("games", []):
            gid = str(g.get("gameId", ""))
            if not gid.startswith(VALID_PREFIX):
                continue
            est = (g.get("gameDateEst") or g.get("gameDateTimeEst") or "")[:10]
            if not est:
                mm, dd, yy = gd["gameDate"][:10].split("/")
                est = f"{yy}-{mm}-{dd}"
            home = team_tri(g["homeTeam"].get("teamTricode"))
            away = team_tri(g["awayTeam"].get("teamTricode"))
            if not home or not away:
                continue  # rivales por definir (Copa NBA / playoffs)
            rows.append({
                "game_id": gid, "game_date": est, "season": season_for(pd.Timestamp(est).date()),
                "home": home, "away": away, "status": int(g.get("gameStatus") or 1),
                "status_text": g.get("gameStatusText", ""),
                "start_utc": g.get("gameDateTimeUTC") or "",
            })
    return pd.DataFrame(rows)


def _iso_minutes(v) -> float:
    if v is None:
        return 0.0
    m = re.match(r"PT(\d+)M([\d.]+)S", str(v))
    if m:
        return int(m.group(1)) + float(m.group(2)) / 60
    try:
        return float(v)
    except ValueError:
        return 0.0


def fetch_boxscore(game_id: str, game_date: str, season: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Box score de un partido terminado (inmutable -> caché permanente)."""
    data = cached_json(f"box_{game_id}", lambda: http_get(BOXSCORE_URL.format(gid=game_id)), None)
    g = data["game"]
    p_rows, t_rows = [], []
    for side, other, is_home in (("homeTeam", "awayTeam", 1), ("awayTeam", "homeTeam", 0)):
        team = team_tri(g[side]["teamTricode"])
        opp = team_tri(g[other]["teamTricode"])
        for pl in g[side].get("players", []):
            s = pl.get("statistics", {})
            mins = _iso_minutes(s.get("minutes") or s.get("minutesCalculated"))
            if str(pl.get("played", "1")) != "1" or mins <= 0:
                continue
            p_rows.append({
                "game_id": game_id, "player_id": int(pl["personId"]),
                "player_name": pl.get("name") or f"{pl.get('firstName','')} {pl.get('familyName','')}",
                "team": team, "opp": opp, "game_date": game_date, "season": season,
                "home": is_home, "min": round(mins, 2),
                "fga": s.get("fieldGoalsAttempted", 0), "fg3a": s.get("threePointersAttempted", 0),
                "fg3m": s.get("threePointersMade", 0), "fta": s.get("freeThrowsAttempted", 0),
                "pf": s.get("foulsPersonal", 0), "pts": s.get("points", 0),
                "reb": s.get("reboundsTotal", 0), "oreb": s.get("reboundsOffensive", 0),
                "dreb": s.get("reboundsDefensive", 0), "ast": s.get("assists", 0),
                "tov": s.get("turnovers", 0), "source": "cdn.nba.com",
            })
        ts = g[side].get("statistics", {})
        t_rows.append({
            "game_id": game_id, "team": team, "opp": opp, "game_date": game_date,
            "season": season, "home": is_home,
            "min": _iso_minutes(ts.get("minutes")) or 240.0,
            "pts": ts.get("points", 0), "fga": ts.get("fieldGoalsAttempted", 0),
            "fg3m": ts.get("threePointersMade", 0), "fta": ts.get("freeThrowsAttempted", 0),
            "oreb": ts.get("reboundsOffensive", 0), "dreb": ts.get("reboundsDefensive", 0),
            "reb": ts.get("reboundsTotal", 0), "ast": ts.get("assists", 0),
            "tov": ts.get("turnovers", ts.get("turnoversTotal", 0)), "pf": ts.get("foulsPersonal", 0),
            "source": "cdn.nba.com",
        })
    return pd.DataFrame(p_rows), pd.DataFrame(t_rows)
