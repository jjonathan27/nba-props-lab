"""Traduce nombres de mercado de cualquier fuente a nuestros 8 códigos."""
from __future__ import annotations

import re


def market_from_text(text: str) -> str | None:
    if not text:
        return None
    t = text.lower().replace("_", " ").replace("-", " ")
    t = re.sub(r"\s+", " ", t)
    if any(x in t for x in ("double", "steal", "block", "turnover", "first", "quarter",
                            "1st", "half", "milestone", "fantasy", "attempt", "free throw",
                            "alternate", "alt ")):
        return None
    has_p = bool(re.search(r"\bpoints?\b|\bpts\b", t))
    has_r = bool(re.search(r"\brebounds?\b|\brebs?\b", t))
    has_a = bool(re.search(r"\bassists?\b|\basts?\b", t))
    if re.search(r"three|\b3 ?p|3pt|3 point|threes", t) and not (has_r or has_a):
        return "3PM"
    if "field goal" in t:
        return None
    if has_p and has_r and has_a:
        return "PRA"
    if has_p and has_r:
        return "PR"
    if has_p and has_a:
        return "PA"
    if has_r and has_a:
        return "RA"
    if has_p:
        return "PTS"
    if has_r:
        return "REB"
    if has_a:
        return "AST"
    return None


ODDS_API_MARKETS = {
    "PTS": "player_points", "REB": "player_rebounds", "AST": "player_assists",
    "3PM": "player_threes", "PRA": "player_points_rebounds_assists",
    "PR": "player_points_rebounds", "PA": "player_points_assists", "RA": "player_rebounds_assists",
}
ODDS_API_MARKETS_REV = {v: k for k, v in ODDS_API_MARKETS.items()}

SGO_STATS = {
    "points": "PTS", "rebounds": "REB", "assists": "AST", "threePointersMade": "3PM",
    "points+rebounds+assists": "PRA", "points+rebounds": "PR", "points+assists": "PA",
    "rebounds+assists": "RA",
}
