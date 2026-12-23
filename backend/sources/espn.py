"""ESPN (no oficial, sin llave): spread/total del partido, lesionados de respaldo
y props de jugadores (experimental; DraftKings es el proveedor de momios de ESPN)."""
from __future__ import annotations

import re
from datetime import date

import pandas as pd

from ..common import cached_json, http_get, iso_now, norm_name, team_tri
from .markets_text import market_from_text

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
INJURIES = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"

STATUS_MAP = {
    "out": "OUT", "doubtful": "DOUBTFUL", "questionable": "GTD", "day-to-day": "GTD",
    "game-time decision": "GTD", "gtd": "GTD", "probable": "PROBABLE",
    "suspension": "OUT", "suspended": "OUT",
}


def scoreboard(d: date, max_age_s: int = 900) -> dict:
    key = f"espn_sb_{d.isoformat()}"
    return cached_json(key, lambda: http_get(SCOREBOARD, params={"dates": d.strftime("%Y%m%d")}),
                       max_age_s)


def _parse_spread(details: str, home: str, away: str) -> float | None:
    if not details:
        return None
    if details.strip().upper() in ("EVEN", "PK", "PICK"):
        return 0.0
    m = re.match(r"([A-Za-z]+)\s*([+-]?\d+(?:\.\d+)?)", details.strip())
    if not m:
        return None
    fav = team_tri(m.group(1))
    val = abs(float(m.group(2)))
    if fav == home:
        return -val
    if fav == away:
        return val
    return None


def fetch_game_lines(d: date) -> pd.DataFrame:
    data = scoreboard(d)
    rows = []
    for ev in data.get("events", []):
        comp = ev["competitions"][0]
        teams = {c["homeAway"]: team_tri(c["team"]["abbreviation"]) for c in comp["competitors"]}
        home, away = teams.get("home"), teams.get("away")
        odds = (comp.get("odds") or [{}])[0]
        if not odds:
            continue
        rows.append({
            "date": d.isoformat(), "home": home, "away": away,
            "spread_home": _parse_spread(odds.get("details", ""), home, away),
            "total": odds.get("overUnder"),
            "provider": (odds.get("provider") or {}).get("name", "ESPN"),
            "source": "espn", "fetched_at": iso_now(),
        })
    return pd.DataFrame(rows)


def fetch_injuries(d: date) -> pd.DataFrame:
    data = http_get(INJURIES)
    rows = []
    for team_block in data.get("injuries", []):
        tri = team_tri(team_block.get("displayName") or team_block.get("abbreviation"))
        for inj in team_block.get("injuries", []):
            name = (inj.get("athlete") or {}).get("displayName", "")
            st = STATUS_MAP.get(str(inj.get("status", "")).lower())
            if not st or not name:
                continue
            rows.append({
                "date": d.isoformat(), "team": tri, "player_name": name,
                "player_norm": norm_name(name), "status": st,
                "comment": inj.get("shortComment") or (inj.get("details") or {}).get("type", ""),
                "source": "espn", "fetched_at": iso_now(),
            })
    return pd.DataFrame(rows)


# ------------------------------------------------------------- props (experimental)
def _resolve(ref: str) -> dict:
    ref = ref.replace("http://", "https://")
    return cached_json(f"espn_ref_{ref}", lambda: http_get(ref), None)


def _american_to_dec(v) -> float | None:
    try:
        a = float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if a == 0:
        return None
    return round(1 + (a / 100 if a > 0 else 100 / abs(a)), 4)


def fetch_props(d: date, debug_sink: list | None = None) -> pd.DataFrame:
    """Intenta leer los propBets del proveedor de momios de ESPN para cada partido."""
    data = scoreboard(d)
    rows = []
    for ev in data.get("events", []):
        eid = ev["id"]
        comp = ev["competitions"][0]
        teams = {c["homeAway"]: team_tri(c["team"]["abbreviation"]) for c in comp["competitors"]}
        try:
            odds_index = http_get(f"{CORE}/events/{eid}/competitions/{eid}/odds", retries=1)
        except Exception:  # noqa: BLE001
            continue
        for item in odds_index.get("items", []):
            prov = item.get("provider", {})
            ref = (item.get("propBets") or {}).get("$ref") or \
                f"{CORE}/events/{eid}/competitions/{eid}/odds/{prov.get('id')}/propBets?limit=1000"
            try:
                props = http_get(ref.replace("http://", "https://"))
            except Exception:  # noqa: BLE001
                continue
            if debug_sink is not None:
                debug_sink.append({"event": eid, "provider": prov, "sample": props.get("items", [])[:6]})
            rows += _parse_prop_items(props.get("items", []), d, teams, prov.get("name", "ESPN"))
            if any(r["home"] == teams.get("home") for r in rows):
                break  # con un proveedor por partido basta
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return _pair_sides(df)


def _parse_prop_items(items: list, d: date, teams: dict, provider: str) -> list:
    out = []
    for it in items:
        type_name = (it.get("type") or {}).get("name") or it.get("name") or ""
        market = market_from_text(type_name)
        if not market:
            continue
        athlete_ref = (it.get("athlete") or {}).get("$ref")
        if not athlete_ref:
            continue
        try:
            name = _resolve(athlete_ref).get("displayName", "")
        except Exception:  # noqa: BLE001
            continue
        cur = it.get("current") or it
        target = (cur.get("target") or {})
        line = target.get("value")
        disp = str(target.get("displayValue") or it.get("displayValue") or "").lower()
        side = "over" if disp.startswith("o") else "under" if disp.startswith("u") else None
        if side is None:
            txt = (type_name + " " + str(it.get("name", ""))).lower()
            side = "over" if "over" in txt else "under" if "under" in txt else None
        odds = ((it.get("odds") or {}).get("american") or {}).get("value")
        if line is None or side is None:
            continue
        out.append({"date": d.isoformat(), "home": teams.get("home"), "away": teams.get("away"),
                    "player_name": name, "player_norm": norm_name(name), "market": market,
                    "line": float(line), "side": side, "dec": _american_to_dec(odds),
                    "book": provider})
    return out


def _pair_sides(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["date", "home", "away", "player_name", "player_norm", "market", "line", "book"]
    over = df[df.side == "over"].groupby(keys, as_index=False)["dec"].first().rename(columns={"dec": "over_dec"})
    under = df[df.side == "under"].groupby(keys, as_index=False)["dec"].first().rename(columns={"dec": "under_dec"})
    m = over.merge(under, on=keys, how="outer")
    m["source"] = "espn"
    m["fetched_at"] = iso_now()
    return m
