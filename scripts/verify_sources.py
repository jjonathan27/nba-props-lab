"""FASE 0 · Verifica cada fuente de datos desde TU computadora (no gasta créditos).

Uso:  python scripts/verify_sources.py
Guarda muestras crudas en data/debug/ para ajustar parsers si alguna fuente cambió.
"""
from __future__ import annotations

import json
import sys
import traceback
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.common import season_for, today_local  # noqa: E402
from backend.config import key  # noqa: E402
from backend.sources import espn, injury_pdf, nba  # noqa: E402
from backend.sources import odds_providers as op  # noqa: E402

DEBUG = ROOT / "data" / "debug"
DEBUG.mkdir(parents=True, exist_ok=True)
results = []


def check(name, fn):
    try:
        msg = fn()
        results.append((True, name, msg))
        print(f"  ✔ {name}: {msg}")
    except Exception as exc:  # noqa: BLE001
        results.append((False, name, str(exc)))
        print(f"  ✖ {name}: {exc}")
        (DEBUG / f"error_{name.split()[0].lower()}.txt").write_text(traceback.format_exc())


D = today_local()
season = season_for(D)
print(f"\nVerificando fuentes para {D} (temporada {season})\n")


def t_stats():
    p, t = nba.fetch_season_logs(season)
    return f"{len(p)} filas de jugador, {t['game_id'].nunique() if len(t) else 0} partidos"


def t_sched():
    s = nba.fetch_schedule(max_age_s=0)
    hoy = s[s.game_date == D.isoformat()]
    return f"{len(s)} partidos en la temporada, {len(hoy)} hoy"


def t_box():
    s = nba.fetch_schedule()
    done = s[(s.status == 3) & (s.game_date < D.isoformat())].sort_values("game_date")
    if done.empty:
        return "sin partidos terminados todavía"
    g = done.iloc[-1]
    p, t = nba.fetch_boxscore(g.game_id, g.game_date, g.season)
    return f"{g.away}@{g.home} {g.game_date}: {len(p)} jugadores"


def t_prev_box():
    prev = f"{int(season[:4]) - 1}"
    gid = f"002{prev[2:]}00001"  # primer partido de la temporada pasada
    p, _ = nba.fetch_boxscore(gid, "2000-01-01", "x")
    return f"box score de temporada pasada disponible ({len(p)} jugadores)"


def t_espn_lines():
    df = espn.fetch_game_lines(D)
    return f"{len(df)} partidos con spread/total" + (f" · ej. {df.iloc[0].to_dict()}" if len(df) else "")


def t_espn_inj():
    df = espn.fetch_injuries(D)
    return f"{len(df)} jugadores reportados"


def t_pdf():
    df, url = injury_pdf.fetch_official(D)
    if url is None:
        df, url = injury_pdf.fetch_official(D - timedelta(days=1))
    return f"{len(df)} filas · {url}"


def t_espn_props():
    sink = []
    df = espn.fetch_props(D, debug_sink=sink)
    (DEBUG / "espn_props_sample.json").write_text(json.dumps(sink, indent=2)[:200000])
    mk = sorted(df["market"].unique()) if len(df) else []
    return f"{len(df)} líneas · mercados {mk} (muestra en data/debug/espn_props_sample.json)"


def t_sgo():
    if not key("SGO_API_KEY"):
        return "omitido (sin SGO_API_KEY)"
    df = op.fetch_sgo(D, ["PTS", "REB", "AST", "3PM", "PRA", "PR", "PA", "RA"])
    mk = sorted(df["market"].unique()) if len(df) else []
    books = sorted(df["book"].unique()) if len(df) else []
    return f"{len(df)} líneas · mercados {mk} · casas {books}"


def t_oddsapi():
    if not key("ODDS_API_KEY"):
        return "omitido (sin ODDS_API_KEY)"
    ev = op.odds_api_events(D)
    return f"{len(ev)} eventos (endpoint gratuito, 0 créditos)"


for name, fn in [
    ("stats.nba.com game logs", t_stats), ("cdn.nba.com agenda", t_sched), ("cdn.nba.com box score", t_box),
    ("cdn.nba.com temporada pasada", t_prev_box), ("ESPN spread/total", t_espn_lines),
    ("ESPN lesionados", t_espn_inj), ("PDF oficial lesionados", t_pdf), ("ESPN props (experimental)", t_espn_props),
    ("SportsGameOdds", t_sgo), ("The Odds API (eventos)", t_oddsapi),
]:
    check(name, fn)

ok = sum(1 for r in results if r[0])
print(f"\n{ok}/{len(results)} fuentes OK. Errores detallados en data/debug/.\n")
