"""Historial completo desde ESPN (respaldo cuando la NBA bloquea tu conexión).

- Agenda de la temporada: scoreboard por rangos de fechas (pocas llamadas).
- Box score por partido: endpoint `summary` (1 llamada por partido, caché permanente,
  descargas en paralelo).
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from ..common import SourceBlocked, cached_json, http_get, season_for, team_tri

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
ET = ZoneInfo("America/New_York")
VALID_TYPES = {2, 3, 5, 6}  # regular, playoffs, play-in, final Copa NBA (no pretemporada ni All-Star)


def _season_bounds(season: str) -> tuple[date, date]:
    y = int(season[:4])
    return date(y, 10, 1), date(y + 1, 6, 30)


def _et_date(iso: str) -> str:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(ET).date().isoformat()


def _day(d: date, today: date) -> dict:
    """Scoreboard de un día. Se guarda para siempre solo si ya pasó y todos sus partidos terminaron;
    si no, se vuelve a pedir a las 3 h (así un día guardado a medias nunca se queda viejo)."""
    key = f"espn_day_{d:%Y%m%d}"
    fetch = lambda: http_get(SCOREBOARD, params={"dates": d.strftime("%Y%m%d")}, retries=2)  # noqa: E731
    if d < today - timedelta(days=1):  # día pasado: guardado para siempre si ya terminaron todos
        data = cached_json(key, fetch, None)
        if not _all_final(data):
            data = cached_json(key, fetch, 0)
        return data
    return cached_json(key, fetch, 3 * 3600)


def _all_final(data: dict) -> bool:
    for ev in data.get("events", []):
        st = ((ev.get("competitions") or [{}])[0].get("status") or ev.get("status") or {}).get("type", {})
        if not st.get("completed") and st.get("state") != "post" and "postponed" not in str(st.get("name", "")).lower():
            return False
    return True


def fetch_schedule(season: str, today: date, progress=None, since: date | None = None) -> pd.DataFrame:
    start, end = _season_bounds(season)
    if since is not None and since > start:
        start = since
    end = min(end, today + timedelta(days=7))
    days = [start + timedelta(days=i) for i in range(max(0, (end - start).days + 1))]
    results, failed, done = [], [], 0
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(_day, d, today): d for d in days}
        for f in as_completed(futs):
            done += 1
            if progress and done % 40 == 0:
                progress(f"Agenda {season}: {done}/{len(days)} días")
            try:
                results.append(f.result())
            except Exception as exc:  # noqa: BLE001
                failed.append((futs[f], exc))
    still = []
    for d, prev_exc in failed:  # segundo intento, uno por uno (sin insistir si está bloqueado)
        if isinstance(prev_exc, SourceBlocked):
            still.append((d, prev_exc))
            continue
        try:
            time.sleep(0.5)
            results.append(_day(d, today))
        except Exception as exc:  # noqa: BLE001
            still.append((d, exc))
    fetch_schedule.errors = still
    if still and progress:
        d, exc = still[0]
        progress(f"⚠ {len(still)} días de la agenda no se pudieron descargar (ej. {d}): {type(exc).__name__}: {str(exc)[:160]}")
    rows = []
    for data in results:
        for ev in data.get("events", []):
            stype = ((ev.get("season") or {}).get("type"))
            if stype is not None and int(stype) not in VALID_TYPES:
                continue
            comp = ev["competitions"][0]
            teams = {c["homeAway"]: team_tri(c["team"]["abbreviation"]) for c in comp["competitors"]}
            if not teams.get("home") or not teams.get("away"):
                continue
            st = (comp.get("status") or ev.get("status") or {}).get("type", {})
            gd = _et_date(ev["date"])
            rows.append({
                "game_id": f"E{ev['id']}", "game_date": gd, "season": season_for(date.fromisoformat(gd)),
                "home": teams["home"], "away": teams["away"],
                "status": 3 if st.get("completed") else 1, "status_text": st.get("shortDetail", ""),
                "start_utc": ev["date"],
            })
    return pd.DataFrame(rows).drop_duplicates("game_id") if rows else pd.DataFrame()


# ------------------------------------------------------------------ box score
def _num(v) -> float:
    try:
        return float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return 0.0


def _made_att(v) -> tuple[float, float]:
    s = str(v)
    if "-" in s:
        m, a = s.split("-", 1)
        return _num(m), _num(a)
    return 0.0, 0.0


LABEL_ALIASES = {
    "MIN": ("MIN", "minutes"), "FG": ("FG", "fieldGoalsMade-fieldGoalsAttempted"),
    "3PT": ("3PT", "threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
    "FT": ("FT", "freeThrowsMade-freeThrowsAttempted"), "OREB": ("OREB", "offensiveRebounds"),
    "DREB": ("DREB", "defensiveRebounds"), "REB": ("REB", "rebounds"), "AST": ("AST", "assists"),
    "TO": ("TO", "turnovers"), "PF": ("PF", "fouls"), "PTS": ("PTS", "points"),
}


def parse_summary(data: dict, game_id: str, game_date: str, season: str,
                  home: str, away: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Devuelve (player_games, team_games, posiciones) de un summary de ESPN."""
    p_rows, pos_rows = [], []
    for block in (data.get("boxscore") or {}).get("players", []):
        team = team_tri((block.get("team") or {}).get("abbreviation"))
        if team not in (home, away):
            continue
        opp = away if team == home else home
        for st in block.get("statistics", [])[:1]:
            labels = st.get("labels") or st.get("names") or []
            keys = st.get("keys") or []
            idx = {}
            for k, al in LABEL_ALIASES.items():
                for a in al:
                    if a in labels:
                        idx[k] = labels.index(a)
                        break
                    if a in keys:
                        idx[k] = keys.index(a)
                        break
            for ath in st.get("athletes", []):
                vals = ath.get("stats") or []
                if ath.get("didNotPlay") or not vals or "MIN" not in idx:
                    continue
                g = lambda k: vals[idx[k]] if k in idx and idx[k] < len(vals) else 0  # noqa: E731
                mins = _num(g("MIN"))
                if mins <= 0:
                    continue
                fgm, fga = _made_att(g("FG"))
                tpm, tpa = _made_att(g("3PT"))
                ftm, fta = _made_att(g("FT"))
                a = ath.get("athlete") or {}
                pid = int(a.get("id", 0))
                p_rows.append({
                    "game_id": game_id, "player_id": pid, "player_name": a.get("displayName", ""),
                    "team": team, "opp": opp, "game_date": game_date, "season": season,
                    "home": 1 if team == home else 0, "min": mins, "fga": fga, "fg3a": tpa, "fg3m": tpm,
                    "fta": fta, "pf": _num(g("PF")), "pts": _num(g("PTS")), "reb": _num(g("REB")),
                    "oreb": _num(g("OREB")), "dreb": _num(g("DREB")), "ast": _num(g("AST")),
                    "tov": _num(g("TO")), "source": "espn",
                })
                pos = ((a.get("position") or {}).get("abbreviation")) or ""
                if pid and pos:
                    pos_rows.append({"player_id": pid, "position": pos})
    p = pd.DataFrame(p_rows)
    if p.empty:
        return p, pd.DataFrame(), pd.DataFrame()
    agg = p.groupby(["team", "opp", "home"], as_index=False)[
        ["min", "pts", "fga", "fg3m", "fta", "oreb", "dreb", "reb", "ast", "tov", "pf"]].sum()
    agg["min"] = (agg["min"] / 5).round().clip(lower=240)
    agg.insert(0, "game_id", game_id)
    agg["game_date"], agg["season"], agg["source"] = game_date, season, "espn"
    t = agg[["game_id", "team", "opp", "game_date", "season", "home", "min", "pts", "fga", "fg3m",
             "fta", "oreb", "dreb", "reb", "ast", "tov", "pf", "source"]]
    return p, t, pd.DataFrame(pos_rows).drop_duplicates("player_id") if pos_rows else pd.DataFrame()


def _one(row) -> tuple:
    eid = row["game_id"][1:]
    data = cached_json(f"espn_summary_{eid}", lambda: http_get(SUMMARY, params={"event": eid}, retries=2), None)
    return parse_summary(data, row["game_id"], row["game_date"], row["season"], row["home"], row["away"])


def fetch_boxscores(games: pd.DataFrame, progress=None, workers: int = 3):
    """Descarga en paralelo; devuelve (players, teams, positions, n_ok, n_err)."""
    P, T, POS, ok, err = [], [], [], 0, 0
    rows = games.to_dict("records")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_one, r): r for r in rows}
        for i, f in enumerate(as_completed(futs), 1):
            try:
                p, t, pos = f.result()
                if not p.empty:
                    P.append(p)
                    T.append(t)
                    ok += 1
                if not pos.empty:
                    POS.append(pos)
            except Exception as exc:  # noqa: BLE001
                err += 1
                if err == 1 and progress:
                    r = futs[f]
                    progress(f"⚠ box score {r.get('game_date')} {r.get('away')}@{r.get('home')}: "
                             f"{type(exc).__name__}: {str(exc)[:160]}")
            if progress and (i % 25 == 0 or i == len(rows)):
                progress(f"Box scores ESPN {i}/{len(rows)}")
    cat = lambda xs: pd.concat(xs, ignore_index=True) if xs else pd.DataFrame()  # noqa: E731
    return cat(P), cat(T), cat(POS), ok, err


def refresh_near(today: date) -> pd.DataFrame:
    """Agenda fresca de hoy y mañana (partidos agregados tarde, como la Copa NBA)."""
    rows = []
    for d in (today, today + timedelta(days=1)):
        data = cached_json(f"espn_day_{d:%Y%m%d}", lambda d=d: http_get(
            SCOREBOARD, params={"dates": d.strftime("%Y%m%d")}, retries=2), 20 * 60)
        for ev in data.get("events", []):
            stype = ((ev.get("season") or {}).get("type"))
            if stype is not None and int(stype) not in VALID_TYPES:
                continue
            comp = ev["competitions"][0]
            teams = {c["homeAway"]: team_tri(c["team"]["abbreviation"]) for c in comp["competitors"]}
            if not teams.get("home") or not teams.get("away"):
                continue
            st = (comp.get("status") or ev.get("status") or {}).get("type", {})
            gd = _et_date(ev["date"])
            rows.append({"game_id": f"E{ev['id']}", "game_date": gd, "season": season_for(date.fromisoformat(gd)),
                         "home": teams["home"], "away": teams["away"],
                         "status": 3 if st.get("completed") else 1, "status_text": st.get("shortDetail", ""),
                         "start_utc": ev["date"]})
    return pd.DataFrame(rows).drop_duplicates("game_id") if rows else pd.DataFrame()
