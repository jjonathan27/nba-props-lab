"""Genera una base de DEMOSTRACIÓN con datos sintéticos (para probar la app sin internet).

Uso:  python scripts/make_demo_data.py            -> data/demo.sqlite
      NBA_PROPS_DB=data/demo.sqlite python run.py
"""
from __future__ import annotations

import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("NBA_PROPS_DB", str(ROOT / "data" / "demo.sqlite"))
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from backend import storage  # noqa: E402
from backend.common import TEAMS, iso_now, norm_name, season_for  # noqa: E402

FIRST = ["Jalen", "Marcus", "Tyrese", "Devin", "Anthony", "Jaylen", "Luka", "Trae", "Donovan", "Zion",
         "Paolo", "Scottie", "Evan", "Alperen", "Cade", "Franz", "Desmond", "Mikal", "Tyler", "Bam"]
LAST = ["Ramírez", "Okafor", "Bennett", "Holloway", "Castillo", "Mendoza", "Vargas", "Thompson",
        "Whitfield", "Navarro", "Brooks", "Salazar", "Ortega", "Fuentes", "Carter", "Morales",
        "Ibarra", "Lindqvist", "Adebayo", "Kovacs", "Durand", "Petrov", "Nakamura", "Silva"]
POS = ["G", "G", "F", "F", "C", "G-F", "F-C", "G", "F", "C", "G", "F", "F"]


def main(D: date | None = None):
    rng = np.random.default_rng(7)
    random.seed(7)
    D = D or date.today()
    season = season_for(D)
    start = date(int(season[:4]), 10, 21)
    if os.path.exists(storage.DB_PATH):
        os.remove(storage.DB_PATH)
    storage.init_db()
    teams = list(TEAMS)
    team_strength = {t: rng.normal(0, 4) for t in teams}
    team_pace = {t: rng.normal(99.5, 2.5) for t in teams}

    roster, pid = {}, 1000
    names = [f"{a} {b}" for a in FIRST for b in LAST]
    random.shuffle(names)
    for t in teams:
        roster[t] = []
        for i in range(13):
            usage = max(0.25, 1.6 - i * 0.12 + rng.normal(0, 0.1))
            roster[t].append({
                "player_id": pid, "player_name": names.pop(),
                "pos": POS[i], "usage": usage, "min": max(8, 36 - i * 2.3 + rng.normal(0, 1.5)),
                "reb_r": rng.uniform(0.12, 0.35) * (1.6 if "C" in POS[i] else 1.0),
                "ast_r": rng.uniform(0.05, 0.28) * (1.6 if POS[i] == "G" else 1.0),
                "three_r": rng.uniform(0.05, 0.45) * (0.3 if POS[i] == "C" else 1.0),
            })
            pid += 1

    # agenda: cada día ~ 7 partidos con equipos al azar
    sched, d, gid = [], start, 1
    while d <= D + timedelta(days=3):
        ts = teams[:]
        random.shuffle(ts)
        for k in range(0, 14, 2):
            sched.append({"game_id": f"002{int(season[2:4]):02d}{gid:05d}", "game_date": d.isoformat(),
                          "season": season, "home": ts[k], "away": ts[k + 1],
                          "status": 3 if d < D else 1, "status_text": "Final" if d < D else "8:00 pm ET",
                          "start_utc": f"{d.isoformat()}T23:30:00Z"})
            gid += 1
        d += timedelta(days=1)
    storage.upsert_df("schedule", pd.DataFrame(sched))
    storage.upsert_df("players", pd.DataFrame([{"player_id": p["player_id"], "position": p["pos"]}
                                               for t in teams for p in roster[t]]))

    prow, trow = [], []
    for g in sched:
        if g["game_date"] >= D.isoformat():
            continue
        for team, opp, home in ((g["home"], g["away"], 1), (g["away"], g["home"], 0)):
            pace = (team_pace[team] + team_pace[opp]) / 2 + rng.normal(0, 2)
            tot = {"pts": 0, "fga": 0, "fg3m": 0, "fta": 0, "oreb": 0, "dreb": 0, "reb": 0, "ast": 0, "tov": 0, "pf": 0}
            for pl in roster[team]:
                if rng.random() < 0.06:
                    continue  # no jugó
                mins = max(4, rng.normal(pl["min"], 4))
                k = mins / 36 * pace / 99
                fga = max(0, rng.poisson(pl["usage"] * 11 * k))
                fg3a = rng.binomial(fga, min(0.8, pl["three_r"] * 1.4))
                fg3m = rng.binomial(fg3a, 0.36)
                fg2m = rng.binomial(fga - fg3a, 0.53 + team_strength[team] / 200 - team_strength[opp] / 300)
                fta = rng.poisson(pl["usage"] * 2.5 * k)
                ftm = rng.binomial(fta, 0.78)
                reb = rng.poisson(pl["reb_r"] * 30 * k)
                oreb = rng.binomial(reb, 0.25)
                ast = rng.poisson(pl["ast_r"] * 26 * k)
                pts = 2 * fg2m + 3 * fg3m + ftm
                row = {"game_id": g["game_id"], "player_id": pl["player_id"], "player_name": pl["player_name"],
                       "team": team, "opp": opp, "game_date": g["game_date"], "season": season, "home": home,
                       "min": round(mins, 1), "fga": fga, "fg3a": fg3a, "fg3m": fg3m, "fta": fta,
                       "pf": rng.poisson(2.2), "pts": pts, "reb": reb, "oreb": oreb, "dreb": reb - oreb,
                       "ast": ast, "tov": rng.poisson(1.4 * k), "source": "demo"}
                prow.append(row)
                for c in tot:
                    tot[c] += row[c]
            trow.append({"game_id": g["game_id"], "team": team, "opp": opp, "game_date": g["game_date"],
                         "season": season, "home": home, "min": 240, **tot, "source": "demo"})
    storage.upsert_df("player_games", pd.DataFrame(prow))
    storage.upsert_df("team_games", pd.DataFrame(trow))

    today = [g for g in sched if g["game_date"] == D.isoformat()]
    gl = [{"date": D.isoformat(), "home": g["home"], "away": g["away"],
           "spread_home": round(rng.normal(-2, 6) * 2) / 2, "total": round(rng.normal(226, 6) * 2) / 2,
           "provider": "DEMO", "source": "demo", "fetched_at": iso_now()} for g in today]
    storage.upsert_df("game_lines", pd.DataFrame(gl))
    inj = []
    for g in today[:4]:
        star = roster[g["home"]][0]
        inj.append({"date": D.isoformat(), "team": g["home"], "player_name": star["player_name"],
                    "player_norm": norm_name(star["player_name"]), "status": "OUT",
                    "comment": "Left Ankle; Sprain", "source": "demo", "fetched_at": iso_now()})
        q = roster[g["away"]][2]
        inj.append({"date": D.isoformat(), "team": g["away"], "player_name": q["player_name"],
                    "player_norm": norm_name(q["player_name"]), "status": "GTD",
                    "comment": "Illness", "source": "demo", "fetched_at": iso_now()})
    storage.replace_injuries(D.isoformat(), pd.DataFrame(inj))
    # líneas "reales" de muestra para 3 partidos (estándar + alternas bajas 1.30–1.55)
    pg = pd.DataFrame(prow)
    lines = []
    alt_lines = []
    for g in today[:3]:
        for team in (g["home"], g["away"]):
            for pl in roster[team][:6]:
                hist = pg[pg.player_id == pl["player_id"]].tail(10)
                for mk, col in (("PTS", "pts"), ("REB", "reb"), ("AST", "ast")):
                    ln = float(np.floor(hist[col].mean()) + 0.5)
                    low_ln = max(0.5, ln - (3.0 if mk == "PTS" else 1.0))
                    for book in ("draftkings", "fanduel"):
                        ov = round(rng.uniform(1.8, 1.98), 3)
                        un = round(rng.uniform(1.8, 1.98), 3)
                        lines.append({"date": D.isoformat(), "home": g["home"], "away": g["away"],
                                      "player_name": pl["player_name"], "player_norm": norm_name(pl["player_name"]),
                                      "market": mk, "line": ln, "over_dec": ov,
                                      "under_dec": un, "book": book,
                                      "source": "demo", "fetched_at": iso_now()})
                        alt_lines.append({"date": D.isoformat(), "home": g["home"], "away": g["away"],
                                          "player_name": pl["player_name"], "player_norm": norm_name(pl["player_name"]),
                                          "market": mk, "line": low_ln,
                                          "over_dec": round(rng.uniform(1.32, 1.56), 3),
                                          "under_dec": round(rng.uniform(2.35, 3.10), 3),
                                          "book": book, "source": "demo", "fetched_at": iso_now()})
    storage.upsert_df("prop_lines", pd.DataFrame(lines))  # demo: sin la regla de partidos empezados
    storage.upsert_df("prop_alt_lines", pd.DataFrame(alt_lines))
    # ternas arbitrales de demostración (incluye una terna estricta en el juego 0)
    import json
    demo_crews = [
        ["Scott Foster", "Tony Brothers", "Sean Wright"],
        ["Mark Lindsay", "Kevin Cutler", "Matt Boland"],
        ["Zach Zarba", "Bill Kennedy", "Pat Fraher"],
    ]
    ref_rows = []
    for idx, g in enumerate(today[:3]):
        ref_rows.append({"date": D.isoformat(), "home": g["home"], "away": g["away"],
                         "officials": json.dumps(demo_crews[idx % len(demo_crews)]),
                         "fetched_at": iso_now()})
    storage.upsert_df("game_referees", pd.DataFrame(ref_rows))
    storage.set_meta("history_updated", iso_now())
    storage.set_meta(f"day_refreshed_{D.isoformat()}", {"at": iso_now(), "injury_source": "DEMO"})
    print(f"Base demo creada en {storage.DB_PATH}: {len(prow)} filas de jugador, {len(today)} partidos el {D}")


if __name__ == "__main__":
    main(date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
