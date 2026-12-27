"""Proveedores de líneas de player props con llave: SportsGameOdds (gratis) y The Odds API (créditos).

Ninguna función de este módulo se llama automáticamente: solo desde el botón
"Descargar líneas" de la interfaz, después de mostrar el costo estimado.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import numpy as np
import pandas as pd

from .. import storage
from ..common import http_get, iso_now, norm_name, team_tri
from ..config import key
from .markets_text import ODDS_API_MARKETS, ODDS_API_MARKETS_REV, SGO_STATS


def _window(d: date) -> tuple[str, str]:
    start = datetime.combine(d, time(10, 0), tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")


def _american_to_dec(v) -> float | None:
    try:
        a = float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if a == 0:
        return None
    return round(1 + (a / 100 if a > 0 else 100 / abs(a)), 4)


def _pair(rows: list[dict], source: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    keys = ["date", "home", "away", "player_name", "player_norm", "market", "line", "book"]
    o = df[df.side == "over"].groupby(keys, as_index=False)["dec"].first().rename(columns={"dec": "over_dec"})
    u = df[df.side == "under"].groupby(keys, as_index=False)["dec"].first().rename(columns={"dec": "under_dec"})
    m = o.merge(u, on=keys, how="outer")
    m["source"] = source
    m["fetched_at"] = iso_now()
    return m


# ------------------------------------------------------------------ SportsGameOdds
SGO_URL = "https://api.sportsgameodds.com/v2/events"


def sgo_events_count(d: date) -> int:
    """Costo en 'objetos' = número de partidos del día (cada evento trae todos sus mercados)."""
    df = storage.query("SELECT COUNT(*) n FROM schedule WHERE game_date = ?", (d.isoformat(),))
    return int(df.iloc[0]["n"]) if not df.empty else 0


def _to_float(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(str(v).replace("+", "").strip())
    except (TypeError, ValueError):
        return None


def _extract_sgo_game_lines(events: list[dict], d: date) -> pd.DataFrame:
    """Extrae spread_home y total de los partidos previos al inicio desde eventos SGO."""
    rows = []
    now_iso = iso_now()
    for ev in events:
        st = ev.get("status") or {}
        if st.get("started") or st.get("live") or st.get("ended") or st.get("completed"):
            continue
        teams = ev.get("teams", {})
        home = team_tri(((teams.get("home") or {}).get("names") or {}).get("short"))
        away = team_tri(((teams.get("away") or {}).get("names") or {}).get("short"))
        if not home or not away:
            continue
        sp_home_vals: list[float] = []
        sp_away_vals: list[float] = []
        tot_vals: list[float] = []
        for odd in (ev.get("odds") or {}).values():
            if odd.get("periodID") != "game" or odd.get("statID") != "points":
                continue
            bt = odd.get("betTypeID")
            ent = odd.get("statEntityID")
            side = odd.get("sideID")
            if bt == "sp" and ent == "home" and side == "home":
                for bo in (odd.get("byBookmaker") or {}).values():
                    if bo.get("available") is False:
                        continue
                    v = _to_float(bo.get("spread"))
                    if v is not None:
                        sp_home_vals.append(v)
                if not sp_home_vals:
                    v = _to_float(odd.get("bookSpread") or odd.get("fairSpread"))
                    if v is not None:
                        sp_home_vals.append(v)
            elif bt == "sp" and ent == "away" and side == "away":
                for bo in (odd.get("byBookmaker") or {}).values():
                    if bo.get("available") is False:
                        continue
                    v = _to_float(bo.get("spread"))
                    if v is not None:
                        sp_away_vals.append(-v)
                if not sp_away_vals:
                    v = _to_float(odd.get("bookSpread") or odd.get("fairSpread"))
                    if v is not None:
                        sp_away_vals.append(-v)
            elif bt == "ou" and ent == "all":
                for bo in (odd.get("byBookmaker") or {}).values():
                    if bo.get("available") is False:
                        continue
                    v = _to_float(bo.get("overUnder"))
                    if v is not None:
                        tot_vals.append(v)
                if not tot_vals:
                    v = _to_float(odd.get("bookOverUnder") or odd.get("fairOverUnder"))
                    if v is not None:
                        tot_vals.append(v)
        sp_vals = sp_home_vals or sp_away_vals
        if not sp_vals and not tot_vals:
            continue
        rows.append({
            "date": d.isoformat(),
            "home": home,
            "away": away,
            "spread_home": round(float(np.median(sp_vals)), 1) if sp_vals else None,
            "total": round(float(np.median(tot_vals)), 1) if tot_vals else None,
            "provider": "SportsGameOdds",
            "source": "sgo",
            "fetched_at": now_iso,
        })
    return pd.DataFrame(rows)


def fetch_sgo_game_lines(d: date) -> pd.DataFrame:
    """Descarga spread/total del día desde SportsGameOdds (respaldo cuando ESPN falla)."""
    if not key("SGO_API_KEY"):
        return pd.DataFrame()
    start, end = _window(d)
    params = {"leagueID": "NBA", "oddsAvailable": "true", "startsAfter": start,
              "startsBefore": end, "limit": 50}
    events, cursor = [], None
    for _ in range(5):
        if cursor:
            params["cursor"] = cursor
        data = http_get(SGO_URL, params=params, headers={"x-api-key": key("SGO_API_KEY")})
        events += data.get("data", [])
        cursor = data.get("nextCursor")
        if not cursor:
            break
    return _extract_sgo_game_lines(events, d)


def fetch_sgo(d: date, markets: list[str], games: list[tuple[str, str]] | None = None) -> pd.DataFrame:
    if not key("SGO_API_KEY"):
        raise RuntimeError("Falta SGO_API_KEY en el archivo .env")
    start, end = _window(d)
    params = {"leagueID": "NBA", "oddsAvailable": "true", "includeAltLines": "true",
              "startsAfter": start, "startsBefore": end, "limit": 50}
    events, cursor = [], None
    for _ in range(5):
        if cursor:
            params["cursor"] = cursor
        data = http_get(SGO_URL, params=params, headers={"x-api-key": key("SGO_API_KEY")})
        events += data.get("data", [])
        cursor = data.get("nextCursor")
        if not cursor:
            break
    try:  # guarda spread/total reales sin gastar llamadas adicionales
        gl_df = _extract_sgo_game_lines(events, d)
        if not gl_df.empty:
            started = storage.started_teams(d.isoformat())
            if started:
                gl_df = gl_df[~(gl_df["home"].isin(started) | gl_df["away"].isin(started))]
            if not gl_df.empty:
                storage.upsert_df("game_lines", gl_df)
    except Exception:  # noqa: BLE001
        pass
    wanted_games = {tuple(g) for g in games} if games else None
    rows = []
    for ev in events:
        teams = ev.get("teams", {})
        home = team_tri(((teams.get("home") or {}).get("names") or {}).get("short"))
        away = team_tri(((teams.get("away") or {}).get("names") or {}).get("short"))
        if wanted_games and (home, away) not in wanted_games:
            continue
        st = ev.get("status") or {}
        if st.get("started") or st.get("live") or st.get("ended") or st.get("completed"):
            continue  # nunca líneas en vivo: solo antes del partido
        players = ev.get("players", {}) or {}
        for odd in (ev.get("odds") or {}).values():
            market = SGO_STATS.get(odd.get("statID"))
            pid = odd.get("playerID") or odd.get("statEntityID")
            if (not market or market not in markets or odd.get("periodID") != "game"
                    or odd.get("betTypeID") != "ou" or pid in (None, "all", "home", "away")):
                continue
            pinfo = players.get(pid, {})
            name = pinfo.get("name") or " ".join(filter(None, [pinfo.get("firstName"), pinfo.get("lastName")]))
            if not name:
                continue
            side = odd.get("sideID")
            books = odd.get("byBookmaker") or {}
            for book, bo in books.items():
                if bo.get("available") is False or bo.get("overUnder") in (None, ""):
                    continue
                rows.append({"date": d.isoformat(), "home": home, "away": away, "player_name": name,
                             "player_norm": norm_name(name), "market": market,
                             "line": float(bo["overUnder"]), "side": side,
                             "dec": _american_to_dec(bo.get("odds")), "book": book})
                for alt in (bo.get("altLines") or []):
                    if alt.get("available") is False or alt.get("overUnder") in (None, ""):
                        continue
                    alt_dec = _american_to_dec(alt.get("odds"))
                    if alt_dec is None or not (1.04 <= alt_dec <= 3.60):
                        continue
                    rows.append({"date": d.isoformat(), "home": home, "away": away, "player_name": name,
                                 "player_norm": norm_name(name), "market": market,
                                 "line": float(alt["overUnder"]), "side": side,
                                 "dec": alt_dec, "book": book})
    storage.set_meta("sgo_last_objects", len(events))
    return _pair(rows, "sgo")


def fetch_sgo_schedule(d: date) -> pd.DataFrame:
    """Partidos del día según SportsGameOdds (respaldo si ESPN no responde). 1 objeto por partido."""
    if not key("SGO_API_KEY"):
        return pd.DataFrame()
    start, end = _window(d)
    data = http_get(SGO_URL, params={"leagueID": "NBA", "startsAfter": start, "startsBefore": end, "limit": 50},
                    headers={"x-api-key": key("SGO_API_KEY")})
    rows = []
    for ev in data.get("data", []):
        teams = ev.get("teams", {})
        home = team_tri(((teams.get("home") or {}).get("names") or {}).get("short"))
        away = team_tri(((teams.get("away") or {}).get("names") or {}).get("short"))
        st = ev.get("status") or {}
        starts = st.get("startsAt") or ev.get("startsAt")
        if not home or not away or not starts:
            continue
        rows.append({"game_id": f"S{ev.get('eventID')}", "game_date": d.isoformat(), "season": None,
                     "home": home, "away": away, "status": 3 if st.get("completed") or st.get("ended") else 1,
                     "status_text": "", "start_utc": str(starts).replace(".000", "")})
    return pd.DataFrame(rows)


SGO_BOX = {"min": "minutesPlayed", "fga": "fieldGoalsAttempted", "fg3a": "threePointersAttempted",
           "fg3m": "threePointersMade", "fta": "freeThrowsAttempted", "pf": "fouls", "pts": "points",
           "reb": "rebounds", "oreb": "offensiveRebounds", "dreb": "defensiveRebounds", "ast": "assists",
           "tov": "turnovers"}


def fetch_sgo_results(start: date, end: date) -> list[dict]:
    """Partidos terminados entre start y end (inclusive) con sus estadísticas por jugador.
    Respaldo de los box scores cuando ESPN no responde. 1 objeto por partido."""
    if not key("SGO_API_KEY"):
        return []
    a, _ = _window(start)
    _, b = _window(end)
    params = {"leagueID": "NBA", "startsAfter": a, "startsBefore": b, "limit": 50}
    out, cursor = [], None
    for _ in range(10):
        if cursor:
            params["cursor"] = cursor
        data = http_get(SGO_URL, params=params, headers={"x-api-key": key("SGO_API_KEY")})
        for ev in data.get("data", []):
            st = ev.get("status") or {}
            if not (st.get("ended") or st.get("completed") or st.get("finalized")):
                continue
            teams = ev.get("teams", {})
            th = teams.get("home") or {}
            ta = teams.get("away") or {}
            home = team_tri((th.get("names") or {}).get("short"))
            away = team_tri((ta.get("names") or {}).get("short"))
            res = (ev.get("results") or {}).get("game") or {}
            if not home or not away or not res:
                continue
            players = []
            for pid, info in (ev.get("players") or {}).items():
                stats = res.get(pid)
                if not stats:
                    continue
                tid = info.get("teamID")
                team = home if tid == th.get("teamID") else away if tid == ta.get("teamID") else None
                name = info.get("name") or " ".join(filter(None, [info.get("firstName"), info.get("lastName")]))
                if not team or not name:
                    continue
                row = {k: float(stats.get(v) or 0) for k, v in SGO_BOX.items()}
                if row["min"] <= 0:
                    continue
                players.append({"name": name, "team": team, **row})
            starts = st.get("startsAt") or ev.get("startsAt")
            out.append({"id": ev.get("eventID"), "home": home, "away": away, "starts": starts, "players": players})
        cursor = data.get("nextCursor")
        if not cursor:
            break
    storage.set_meta("sgo_last_objects", len(out))
    return out


# ------------------------------------------------------------------ The Odds API
ODDS_BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"


def odds_api_events(d: date) -> list[dict]:
    """El endpoint /events es gratis (no consume créditos)."""
    if not key("ODDS_API_KEY"):
        raise RuntimeError("Falta ODDS_API_KEY en el archivo .env")
    start, end = _window(d)
    r = http_get(f"{ODDS_BASE}/events", params={"apiKey": key("ODDS_API_KEY"), "commenceTimeFrom": start,
                                                "commenceTimeTo": end, "dateFormat": "iso"})
    out = []
    for e in r:
        out.append({"id": e["id"], "home": team_tri(e["home_team"]), "away": team_tri(e["away_team"]),
                    "commence": e["commence_time"]})
    return out


def odds_api_cost(n_events: int, markets: list[str], regions: int = 1) -> int:
    return n_events * len(markets) * regions


def fetch_odds_api(d: date, markets: list[str], games: list[tuple[str, str]] | None = None,
                   regions: str = "us") -> pd.DataFrame:
    events = odds_api_events(d)
    if games:
        wanted = {tuple(g) for g in games}
        events = [e for e in events if (e["home"], e["away"]) in wanted]
    mk = ",".join(ODDS_API_MARKETS[m] for m in markets)
    rows = []
    remaining = None
    for e in events:
        r = http_get(f"{ODDS_BASE}/events/{e['id']}/odds", as_json=False,
                     params={"apiKey": key("ODDS_API_KEY"), "regions": regions, "markets": mk,
                             "oddsFormat": "decimal"})
        remaining = r.headers.get("x-requests-remaining", remaining)
        data = r.json()
        for bk in data.get("bookmakers", []):
            for mkt in bk.get("markets", []):
                market = ODDS_API_MARKETS_REV.get(mkt["key"])
                if not market:
                    continue
                for oc in mkt.get("outcomes", []):
                    name = oc.get("description", "")
                    side = str(oc.get("name", "")).lower()
                    if side not in ("over", "under") or oc.get("point") is None:
                        continue
                    rows.append({"date": d.isoformat(), "home": e["home"], "away": e["away"],
                                 "player_name": name, "player_norm": norm_name(name), "market": market,
                                 "line": float(oc["point"]), "side": side,
                                 "dec": float(oc["price"]), "book": bk.get("key", "?")})
    if remaining is not None:
        storage.set_meta("odds_api_remaining", remaining)
    return _pair(rows, "oddsapi")
