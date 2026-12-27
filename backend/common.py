"""Utilidades comunes: zona horaria, temporadas, nombres, equipos y HTTP con caché."""
from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from .config import CACHE_DIR, TIMEZONE

TZ = ZoneInfo(TIMEZONE)
ET = ZoneInfo("America/New_York")

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------- fechas
def today_local() -> date:
    """'Hoy' según la hora del centro de México."""
    return datetime.now(TZ).date()


def parse_date(value: str | date | None) -> date:
    if value is None or value == "":
        return today_local()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def season_for(d: date) -> str:
    """Temporada NBA (formato 2026-27) a la que pertenece la fecha."""
    start = d.year if d.month >= 8 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def previous_season(season: str) -> str:
    start = int(season[:4]) - 1
    return f"{start}-{(start + 1) % 100:02d}"


# ---------------------------------------------------------------- nombres
_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b\.?", re.I)


def norm_name(name: str) -> str:
    """Normaliza nombres para cruzar fuentes (acentos, sufijos, puntuación)."""
    if not name:
        return ""
    if "," in name:  # formato 'Apellido, Nombre' del PDF oficial
        last, first = [p.strip() for p in name.split(",", 1)]
        name = f"{first} {last}"
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = s.lower().replace(".", " ").replace("'", "").replace("-", " ")
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- equipos
TEAMS = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "LA Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}
TEAM_ALIASES = {
    "GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS",
    "PHO": "PHX", "BRK": "BKN", "CHO": "CHA", "NOR": "NOP",
    "LOS ANGELES CLIPPERS": "LAC",
}
_NAME_TO_TRI = {v.upper(): k for k, v in TEAMS.items()}
_NICK_TO_TRI = {v.split()[-1].upper(): k for k, v in TEAMS.items()}
_NICK_TO_TRI["BLAZERS"] = "POR"
_NICK_TO_TRI["76ERS"] = "PHI"


def team_tri(value: str | None) -> str | None:
    """Convierte abreviaturas o nombres de cualquier fuente al tricode NBA."""
    if not value:
        return None
    v = str(value).strip().upper()
    if v in TEAMS:
        return v
    if v in TEAM_ALIASES:
        return TEAM_ALIASES[v]
    if v in _NAME_TO_TRI:
        return _NAME_TO_TRI[v]
    last = v.split()[-1] if v.split() else v
    return _NICK_TO_TRI.get(last)


# ---------------------------------------------------------------- HTTP
try:  # usa los certificados del sistema (Windows/Mac): evita fallas de SSL con antivirus o redes que revisan HTTPS
    import truststore
    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass
_session = requests.Session()
_session.headers.update({"User-Agent": BROWSER_UA, "Accept": "application/json, text/plain, */*"})


_pause_until: dict[str, float] = {}  # sitio -> hora hasta la que no se le vuelve a pedir nada


class SourceBlocked(RuntimeError):
    """El sitio rechazó la conexión (403/429): se respeta y se espera antes de volver a pedir."""


def is_host_paused(host: str) -> bool:
    """Indica si un host está en periodo de enfriamiento tras un 403/429."""
    return _pause_until.get(host, 0) > time.time()


def http_get(url: str, *, params: dict | None = None, headers: dict | None = None,
             timeout: int = 30, retries: int = 2, as_json: bool = True):
    host = url.split("/")[2] if "//" in url else url
    if _pause_until.get(host, 0) > time.time():
        mins = int((_pause_until[host] - time.time()) / 60) + 1
        raise SourceBlocked(f"{host} rechazó la conexión (403); se reintenta en {mins} min")
    last_exc = None
    for attempt in range(retries + 1):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code in (403, 429) and "espn.com" in host:  # bloqueo de ESPN: enfriar 2 h
                _pause_until[host] = time.time() + 120 * 60
                raise SourceBlocked(f"{host} rechazó la conexión ({r.status_code}); se reintenta en 2 h")
            r.raise_for_status()
            return r.json() if as_json else r
        except SourceBlocked:
            raise
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def cached_json(key: str, fetch, max_age_s: int | None) -> dict:
    """Caché en disco: max_age_s=None significa 'para siempre' (datos inmutables)."""
    h = hashlib.sha1(key.encode()).hexdigest()[:20]
    path: Path = CACHE_DIR / f"{h}.json"
    if path.exists():
        age = time.time() - path.stat().st_mtime
        if max_age_s is None or age < max_age_s:
            try:
                return json.loads(path.read_text())
            except json.JSONDecodeError:
                pass
    data = fetch()
    path.write_text(json.dumps(data))
    return data


def iso_now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)
