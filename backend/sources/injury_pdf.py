"""Reporte OFICIAL de lesionados de la NBA (PDF publicado cada 15 min en el CDN de la liga)."""
from __future__ import annotations

import io
import re
from datetime import date, datetime, time, timedelta

import pandas as pd

from ..common import ET, TEAMS, http_get, iso_now, norm_name, team_tri

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{d}_{hh}_{mm}{ap}.pdf"
STATUS = {"out": "OUT", "doubtful": "DOUBTFUL", "questionable": "GTD", "probable": "PROBABLE"}
_LEAD = re.compile(r"^(\d{2}/\d{2}/\d{4}\s+)?(\d{2}:\d{2}\s*\(ET\)\s+)?([A-Z]{2,3}@[A-Z]{2,3}\s+)?")
_ROW = re.compile(r"^(?P<name>[^,\d]+(?:,\s*[^,\d]+?)+?)\s+(?P<status>Out|Doubtful|Questionable|Probable|Available)\b\s*(?P<reason>.*)$")
_TEAM_NAMES = sorted(TEAMS.values(), key=len, reverse=True)


def _url_for(dt: datetime) -> str:
    hh = dt.strftime("%I")
    return URL.format(d=dt.strftime("%Y-%m-%d"), hh=hh, mm=dt.strftime("%M"), ap=dt.strftime("%p"))


def _candidates(d: date):
    """Horarios candidatos (ET) del más reciente al más antiguo para la jornada d."""
    now_et = datetime.now(ET)
    end = datetime.combine(d, time(23, 45), tzinfo=ET)
    start = min(now_et, end)
    start = start.replace(minute=(start.minute // 15) * 15, second=0, microsecond=0)
    floor = datetime.combine(d - timedelta(days=1), time(12, 0), tzinfo=ET)
    t = start
    while t >= floor:
        yield t
        t -= timedelta(minutes=15)


def find_latest_pdf(d: date, max_tries: int = 100) -> tuple[str, bytes] | None:
    """El más reciente publicado: de ahora hacia atrás hasta el mediodía del día anterior
    (de madrugada no se publican, así que en la mañana se usa el último de la noche)."""
    errors = []
    for i, t in enumerate(_candidates(d)):
        if i >= max_tries:
            break
        url = _url_for(t)
        r = None
        for _ in range(2):  # un reintento solo si el sitio falla (503); 403/404 = ese horario no existe
            try:
                r = http_get(url, as_json=False, timeout=10, retries=0)
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
                code = getattr(getattr(exc, "response", None), "status_code", None)
                if code is None or code < 500:
                    break
        if r is None:
            exc = last
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code not in (403, 404):
                errors.append(f"{type(exc).__name__}: {str(exc)[:120]}")
                if len(errors) >= 4:  # el sitio no responde: no seguir probando
                    break
            continue
        if r.content[:4] == b"%PDF":
            print(f"[lesionados] reporte oficial NBA de las {t:%I:%M %p} ET ({t:%d/%m})", flush=True)
            return url, r.content
    if errors:
        print(f"[lesionados] reporte oficial NBA: {errors[0]}", flush=True)
    return None


def parse_pdf(content: bytes, d: date, url: str = "") -> pd.DataFrame:
    import pdfplumber

    lines: list[str] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages:
            lines += (page.extract_text() or "").splitlines()
    return parse_lines(lines, d, url)


def parse_lines(lines: list[str], d: date, url: str = "") -> pd.DataFrame:
    rows: list[dict] = []
    team = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("Injury Report:", "Page ", "Game Date")):
            continue
        line = _LEAD.sub("", line).strip()
        for tn in _TEAM_NAMES:
            if line.startswith(tn):
                team = team_tri(tn)
                line = line[len(tn):].strip()
                break
        if not line or "NOT YET SUBMITTED" in line:
            continue
        m = _ROW.match(line)
        if m:
            st = STATUS.get(m.group("status").lower())
            reason = m.group("reason").replace("Injury/Illness - ", "").strip()
            rows.append({"team": team, "player_name": m.group("name").strip(), "status": st,
                         "comment": reason})
        elif rows:
            rows[-1]["comment"] = (rows[-1]["comment"] + " " + line).strip()
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df[df["status"].notna()].copy()
    df["date"] = d.isoformat()
    df["player_norm"] = df["player_name"].map(norm_name)
    df["player_name"] = df["player_name"].map(_first_last)
    df["source"] = "nba-oficial"
    df["fetched_at"] = iso_now()
    df.attrs["url"] = url
    return df.drop_duplicates(["team", "player_norm"], keep="last")


def _first_last(n: str) -> str:
    """'Udeh, Jr., Ernest' -> 'Ernest Udeh Jr.' · 'Brown, Jaylen' -> 'Jaylen Brown'."""
    parts = [x.strip() for x in n.split(",") if x.strip()]
    return " ".join([parts[-1]] + parts[:-1]) if len(parts) > 1 else n.strip()


def fetch_official(d: date) -> tuple[pd.DataFrame, str | None]:
    found = find_latest_pdf(d)
    if not found:
        return pd.DataFrame(), None
    url, content = found
    return parse_pdf(content, d, url), url
