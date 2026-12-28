"""Asignaciones arbitrales oficiales de la NBA y métricas de tendencia por terna."""
from __future__ import annotations

import html as html_lib
import re
from datetime import date, datetime

import pandas as pd

from ..common import ET, cached_json, http_get, iso_now, norm_name, team_tri
from ..config import DB_PATH

OFFICIAL_URL = "https://official.nba.com/referee-assignments/"

LEAGUE_FOULS_PG = 40.5
LEAGUE_FTA_PG = 44.0
LEAGUE_OVER_PCT = 50.0

# Métricas históricas aproximadas por árbitro (faltas/juego, TL/juego, % Over)
# Árbitros no listados usan el promedio de liga de forma segura.
_RAW_TENDENCIES: dict[str, tuple[float, float, float]] = {
    "Scott Foster": (42.8, 46.8, 51.8),
    "Tony Brothers": (43.1, 47.4, 52.1),
    "Zach Zarba": (42.4, 46.0, 51.4),
    "Marc Davis": (42.0, 45.6, 51.2),
    "Kane Fitzgerald": (42.6, 46.5, 51.6),
    "Josh Tiven": (41.4, 45.0, 50.8),
    "Ben Taylor": (41.6, 45.2, 50.5),
    "James Capers": (40.9, 44.4, 50.2),
    "Curtis Blair": (41.2, 44.9, 50.6),
    "Eric Lewis": (40.2, 43.6, 49.8),
    "Bill Kennedy": (40.8, 44.3, 50.4),
    "Sean Wright": (41.9, 45.8, 51.0),
    "Rodney Mott": (42.2, 46.1, 51.1),
    "Kevin Scott": (40.1, 43.5, 49.6),
    "Ed Malloy": (41.3, 44.8, 50.9),
    "Courtney Kirkland": (41.0, 44.5, 50.1),
    "Pat Fraher": (40.4, 43.9, 49.9),
    "Tre Maddox": (42.3, 46.4, 51.5),
    "Jacyn Goble": (41.7, 45.3, 50.7),
    "Karl Lane": (42.1, 46.0, 51.2),
    "Mitchell Ervin": (40.6, 44.2, 50.0),
    "Brian Forte": (40.0, 43.2, 49.4),
    "Tyler Ford": (41.8, 45.5, 51.0),
    "Nick Buchert": (40.5, 44.1, 50.2),
    "Sean Corbin": (39.6, 42.8, 49.1),
    "Tom Washington": (39.4, 42.5, 48.9),
    "David Guthrie": (40.3, 43.8, 49.7),
    "John Goble": (41.5, 45.1, 50.6),
    "James Williams": (41.2, 44.7, 50.3),
    "Gediminas Petraitis": (39.8, 43.0, 49.5),
    "Brent Barnaky": (39.2, 42.4, 48.8),
    "Mark Lindsay": (38.7, 41.8, 48.5),
    "Kevin Cutler": (38.6, 41.7, 48.6),
    "Dedric Taylor": (38.9, 42.1, 48.7),
    "Marat Kogut": (41.1, 44.6, 50.4),
    "Justin Van Duyne": (39.9, 43.3, 49.3),
    "Jason Goldenberg": (40.7, 44.2, 50.1),
    "Matt Boland": (38.5, 41.6, 48.4),
    "Michael Smith": (39.3, 42.6, 49.0),
    "Ray Acosta": (39.7, 42.9, 49.4),
    "Phenizee Ransom": (40.8, 44.4, 50.2),
    "Natalie Sago": (40.6, 44.0, 50.0),
    "Jenna Schroeder": (41.0, 44.6, 50.5),
    "Lauren Holtkamp": (40.9, 44.5, 50.4),
    "J.B. DeRosa": (39.5, 42.7, 49.2),
}

REF_TENDENCIES: dict[str, dict] = {
    norm_name(name): {"name": name, "fouls_pg": f, "fta_pg": fta, "over_pct": ov}
    for name, (f, fta, ov) in _RAW_TENDENCIES.items()
}


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _clean_cell(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = html_lib.unescape(txt)
    txt = re.sub(r"\(\#\d+\)", "", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_page_date(page_html: str) -> date | None:
    """Intenta leer la fecha publicada en official.nba.com/referee-assignments/."""
    m = re.search(r"([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})", re.sub(r"<[^>]+>", " ", page_html))
    if not m:
        return None
    for fmt in ("%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date()
        except ValueError:
            continue
    return None


_CITY_TO_TRI: dict[str, str] = {
    "atlanta": "ATL", "boston": "BOS", "brooklyn": "BKN", "charlotte": "CHA",
    "chicago": "CHI", "cleveland": "CLE", "dallas": "DAL", "denver": "DEN",
    "detroit": "DET", "golden state": "GSW", "houston": "HOU", "indiana": "IND",
    "l.a. clippers": "LAC", "la clippers": "LAC", "los angeles clippers": "LAC",
    "l.a. lakers": "LAL", "la lakers": "LAL", "los angeles lakers": "LAL",
    "memphis": "MEM", "miami": "MIA", "milwaukee": "MIL", "minnesota": "MIN",
    "new orleans": "NOP", "new york": "NYK", "oklahoma city": "OKC",
    "orlando": "ORL", "philadelphia": "PHI", "phoenix": "PHX", "portland": "POR",
    "sacramento": "SAC", "san antonio": "SAS", "toronto": "TOR", "utah": "UTA",
    "washington": "WAS",
}


def _nba_team_from_cell(txt: str) -> str | None:
    key = re.sub(r"\s+", " ", str(txt or "")).strip().lower()
    if key in _CITY_TO_TRI:
        return _CITY_TO_TRI[key]
    return team_tri(txt)


def parse_assignments_html(page_html: str) -> list[dict]:
    """Parser puro de las tablas de official.nba.com/referee-assignments/ (solo juegos NBA)."""
    if not page_html:
        return []
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", page_html, flags=re.S | re.I):
        cells = [_clean_cell(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row_html, flags=re.S | re.I)]
        if len(cells) < 3:
            continue
        matchup = cells[0]
        m = re.match(r"(.+?)\s*@\s*(.+)", matchup)
        if not m:
            continue
        away = _nba_team_from_cell(m.group(1).strip())
        home = _nba_team_from_cell(m.group(2).strip())
        if not away or not home or away == home or (away, home) in seen:
            continue
        seen.add((away, home))
        crew_chief = cells[1] if len(cells) > 1 else ""
        referee = cells[2] if len(cells) > 2 else ""
        umpire = cells[3] if len(cells) > 3 else ""
        officials = [x for x in (crew_chief, referee, umpire) if x and x.lower() not in ("n/a", "-", "tbd")]
        if not officials:
            continue
        out.append({
            "away": away,
            "home": home,
            "crew_chief": crew_chief,
            "referee": referee,
            "umpire": umpire,
            "officials": officials,
        })
    return out


def fetch_referees(d: date) -> pd.DataFrame:
    """Descarga asignaciones diarias oficiales de la NBA con caché y degradación silenciosa."""
    if "demo" in DB_PATH.name:
        return pd.DataFrame()
    try:
        cached = cached_json(
            f"nba_refs_{d.isoformat()}",
            lambda: {"html": http_get(OFFICIAL_URL, as_json=False, timeout=10, retries=1).text},
            max_age_s=1800,
        )
        page_html = cached.get("html", "") if isinstance(cached, dict) else ""
        if not page_html:
            return pd.DataFrame()
        pub_date = _extract_page_date(page_html)
        today_et = datetime.now(ET).date()
        # Solo aceptamos si la página coincide con la fecha pedida (o si pedimos hoy y no trae fecha legible)
        if pub_date is not None and pub_date != d:
            return pd.DataFrame()
        if pub_date is None and d != today_et:
            return pd.DataFrame()
        parsed = parse_assignments_html(page_html)
        if not parsed:
            return pd.DataFrame()
        import json
        rows = [{
            "date": d.isoformat(),
            "home": r["home"],
            "away": r["away"],
            "officials": json.dumps(r["officials"], ensure_ascii=False),
            "fetched_at": iso_now(),
        } for r in parsed]
        return pd.DataFrame(rows)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def crew_metrics(officials: list[str] | None) -> dict | None:
    """Métricas agregadas de una terna arbitral (promedio de árbitros conocidos o liga)."""
    if not officials:
        return None
    clean = [str(x).strip() for x in officials if str(x).strip()]
    if not clean:
        return None
    fouls_list, fta_list, over_list = [], [], []
    known = 0
    for name in clean:
        rec = REF_TENDENCIES.get(norm_name(name))
        if rec:
            fouls_list.append(rec["fouls_pg"])
            fta_list.append(rec["fta_pg"])
            over_list.append(rec["over_pct"])
            known += 1
        else:
            fouls_list.append(LEAGUE_FOULS_PG)
            fta_list.append(LEAGUE_FTA_PG)
            over_list.append(LEAGUE_OVER_PCT)
    f = sum(fouls_list) / len(fouls_list)
    fta = sum(fta_list) / len(fta_list)
    ov = sum(over_list) / len(over_list)
    strict = bool(f >= 42.2 or fta >= 46.2)
    label = "Estricto (más faltas/TL)" if strict else ("Permisivo (menos faltas)" if f <= 38.8 else "Neutral")
    return {
        "officials": clean,
        "known": known,
        "fouls_pg": round(f, 1),
        "fta_pg": round(fta, 1),
        "over_pct": round(ov, 1),
        "foul_factor": round(_clip(f / LEAGUE_FOULS_PG, 0.93, 1.09), 3),
        "total_factor": round(_clip(1 + (ov - LEAGUE_OVER_PCT) * 0.0025, 0.97, 1.03), 3),
        "strict": strict,
        "label": label,
    }
