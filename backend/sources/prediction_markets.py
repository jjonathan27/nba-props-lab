"""Mercados de predicción públicos (Polymarket / Kalshi) como termómetro sin vig.

Solo lectura, timeout corto, caché en disco y fallo silencioso: nunca debe romper la app.
"""
from __future__ import annotations

import json
import re
from datetime import date

from ..common import TEAMS, cached_json, http_get, iso_now, norm_name, team_tri
from ..config import DB_PATH

POLY_URL = "https://gamma-api.polymarket.com/events"
KALSHI_URL = "https://api.elections.kalshi.com/trade-api/v2/markets"

_NICK_PAT = re.compile(
    r"\b(" + "|".join(sorted({v.split()[-1] for v in TEAMS.values()} | {"76ers", "Blazers"}, key=len, reverse=True)) + r")\b",
    re.I,
)
_TRI_PAT = re.compile(r"\b(" + "|".join(sorted(TEAMS.keys())) + r")\b")

_PROP_PAT = re.compile(
    r"([A-Za-zÀ-ÿ.'\- ]{4,40}?)\s+(?:to\s+score|to\s+record|over|o/u)?\s*(\d+(?:\.\d+)?)\+?\s*"
    r"(points?|pts|rebounds?|rebs?|assists?|asts?|three[- ]pointers?|threes|3[- ]pointers?|3pm)\b",
    re.I,
)
_TOTAL_PAT = re.compile(r"(?:o/u|over/under|total)\s*[:\-]?\s*(\d{3}(?:\.\d+)?)", re.I)


def _empty() -> dict:
    return {"games": {}, "props": {}, "sources": [], "fetched_at": None}


def _stat_code(word: str) -> str | None:
    w = word.lower()
    if "point" in w or w == "pts":
        return "PTS"
    if "rebound" in w or w.startswith("reb"):
        return "REB"
    if "assist" in w or w.startswith("ast"):
        return "AST"
    if "three" in w or "3" in w:
        return "3PM"
    return None


def _parse_line_val(raw_title: str, num_str: str) -> float:
    val = float(num_str)
    # "25+" significa 25 o más -> línea .5 equivalente = 24.5
    if re.search(rf"\b{re.escape(num_str)}\+", raw_title):
        return max(0.5, val - 0.5)
    return val


def _find_two_teams(text: str) -> tuple[str, str] | None:
    found: list[str] = []
    for m in _NICK_PAT.finditer(text or ""):
        tri = team_tri(m.group(1))
        if tri and tri not in found:
            found.append(tri)
        if len(found) == 2:
            return found[0], found[1]
    for m in _TRI_PAT.finditer((text or "").upper()):
        tri = team_tri(m.group(1))
        if tri and tri not in found:
            found.append(tri)
        if len(found) == 2:
            return found[0], found[1]
    return None


def _parse_json_list(val) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            x = json.loads(val)
            return x if isinstance(x, list) else []
        except (ValueError, TypeError):
            return []
    return []


def _valid_prob(x) -> float | None:
    try:
        p = float(x)
    except (TypeError, ValueError):
        return None
    if p > 1.0 and p <= 100.0:
        p /= 100.0
    if 0.02 <= p <= 0.98:
        return p
    return None


def parse_polymarket_events(events: list[dict]) -> tuple[dict, dict]:
    """Parser puro de eventos de Polymarket Gamma API."""
    games: dict[tuple[str, str], dict] = {}
    props: dict[tuple[str, str], dict] = {}
    for ev in events or []:
        ev_title = str(ev.get("title") or ev.get("slug") or "")
        for mkt in (ev.get("markets") or []):
            question = str(mkt.get("question") or ev_title)
            outcomes = _parse_json_list(mkt.get("outcomes"))
            prices = _parse_json_list(mkt.get("outcomePrices"))
            if len(prices) < 2:
                continue
            p0 = _valid_prob(prices[0])
            p1 = _valid_prob(prices[1])
            if p0 is None or p1 is None:
                continue
            s = p0 + p1
            p0, p1 = p0 / s, p1 / s

            # 1) Intenta detectar player prop
            pm = _PROP_PAT.search(question)
            if pm:
                player_raw = re.sub(r"^(will\s+|does\s+)", "", pm.group(1).strip(), flags=re.I)
                market_code = _stat_code(pm.group(3))
                if market_code and len(player_raw.split()) >= 2:
                    p_yes = p0
                    if outcomes and str(outcomes[0]).lower().startswith("no"):
                        p_yes = p1
                    if 0.02 <= p_yes <= 0.98:
                        line = _parse_line_val(question, pm.group(2))
                        props[(norm_name(player_raw), market_code)] = {
                            "source": "Polymarket",
                            "line": line,
                            "p_over": round(p_yes, 4),
                            "fair_over_dec": round(1.0 / p_yes, 3),
                            "fair_under_dec": round(1.0 / (1.0 - p_yes), 3),
                            "title": question,
                        }
                        continue

            # 2) Partido: moneyline o total O/U
            pair = _find_two_teams(f"{ev_title} {question}")
            if not pair:
                continue
            key = tuple(sorted(pair))
            entry = games.setdefault(key, {"source": "Polymarket", "team_probs": {}, "title": ev_title})
            tm = _TOTAL_PAT.search(question)
            if tm:
                entry["total"] = float(tm.group(1))
                entry["total_over_prob"] = round(p0, 4)
            elif len(outcomes) >= 2:
                t0 = team_tri(str(outcomes[0]))
                t1 = team_tri(str(outcomes[1]))
                if t0 and t1 and t0 != t1:
                    entry["team_probs"] = {t0: round(p0, 4), t1: round(p1, 4)}
                else:
                    entry["team_probs"] = {pair[0]: round(p0, 4), pair[1]: round(p1, 4)}
    return games, props


def parse_kalshi_markets(markets: list[dict]) -> tuple[dict, dict]:
    """Parser puro de mercados públicos de Kalshi."""
    games: dict[tuple[str, str], dict] = {}
    props: dict[tuple[str, str], dict] = {}
    for m in markets or []:
        title = str(m.get("title") or m.get("subtitle") or "")
        # Precio yes en Kalshi suele venir en centavos (1..99) o probabilidad en dólares (0.01..0.99)
        raw_bid = m.get("yes_bid")
        raw_ask = m.get("yes_ask")
        raw_last = m.get("last_price")
        p_yes = None
        if raw_bid not in (None, "") and raw_ask not in (None, ""):
            pb, pa = _valid_prob(raw_bid), _valid_prob(raw_ask)
            if pb is not None and pa is not None:
                p_yes = (pb + pa) / 2
        if p_yes is None:
            p_yes = _valid_prob(raw_last)
        if p_yes is None:
            continue

        pm = _PROP_PAT.search(title)
        if pm:
            player_raw = re.sub(r"^(will\s+)", "", pm.group(1).strip(), flags=re.I)
            market_code = _stat_code(pm.group(3))
            if market_code and len(player_raw.split()) >= 2:
                line = _parse_line_val(title, pm.group(2))
                props[(norm_name(player_raw), market_code)] = {
                    "source": "Kalshi",
                    "line": line,
                    "p_over": round(p_yes, 4),
                    "fair_over_dec": round(1.0 / p_yes, 3),
                    "fair_under_dec": round(1.0 / (1.0 - p_yes), 3),
                    "title": title,
                }
                continue

        pair = _find_two_teams(title)
        if not pair:
            continue
        key = tuple(sorted(pair))
        entry = games.setdefault(key, {"source": "Kalshi", "team_probs": {}, "title": title})
        tm = _TOTAL_PAT.search(title)
        if tm:
            entry["total"] = float(tm.group(1))
            entry["total_over_prob"] = round(p_yes, 4)
        else:
            entry["team_probs"].setdefault(pair[0], round(p_yes, 4))
            entry["team_probs"].setdefault(pair[1], round(1.0 - p_yes, 4))
    return games, props


def fetch_nba_pm(d: date) -> dict:
    """Consulta mercados públicos de predicción (Polymarket/Kalshi) con fallo silencioso."""
    if "demo" in DB_PATH.name:
        return _empty()
    games: dict = {}
    props: dict = {}
    sources: list[str] = []

    try:
        poly_events = cached_json(
            f"pm_poly_{d.isoformat()}",
            lambda: http_get(
                POLY_URL,
                params={"active": "true", "closed": "false", "tag_slug": "nba", "limit": 50},
                timeout=5, retries=0,
            ),
            max_age_s=900,
        )
        if isinstance(poly_events, list):
            g, pr = parse_polymarket_events(poly_events)
            games.update(g)
            props.update(pr)
            if g or pr:
                sources.append("Polymarket")
    except Exception:  # noqa: BLE001
        pass

    try:
        kalshi_data = cached_json(
            f"pm_kalshi_{d.isoformat()}",
            lambda: http_get(
                KALSHI_URL,
                params={"status": "open", "series_ticker": "KXNBAGAME", "limit": 100},
                timeout=5, retries=0,
            ),
            max_age_s=900,
        )
        mkts = kalshi_data.get("markets", []) if isinstance(kalshi_data, dict) else []
        g, pr = parse_kalshi_markets(mkts)
        for k, v in g.items():
            games.setdefault(k, v)
        for k, v in pr.items():
            props.setdefault(k, v)
        if g or pr:
            sources.append("Kalshi")
    except Exception:  # noqa: BLE001
        pass

    return {"games": games, "props": props, "sources": sources, "fetched_at": iso_now() if sources else None}
