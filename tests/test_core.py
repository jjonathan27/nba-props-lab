"""Pruebas: python -m pytest -q   (usan la base demo, no requieren internet)."""
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["NBA_PROPS_DB"] = str(ROOT / "data" / "test_demo.sqlite")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pytest  # noqa: E402

from backend.common import norm_name, season_for, team_tri  # noqa: E402
from backend.model import dist, estimator  # noqa: E402
from backend.sources.markets_text import market_from_text  # noqa: E402

D = date(2026, 11, 28)


@pytest.fixture(scope="module")
def day():
    import make_demo_data
    make_demo_data.main(D)
    from backend.model.engine import build_day
    return build_day(D)


def test_anti_fuga():
    """Ningún dato del día D (ni posterior) entra al modelo."""
    import make_demo_data
    make_demo_data.main(D)
    from backend import storage
    from backend.model.features import load_history
    # inyectamos un partido 'del mismo día' con números absurdos
    storage.execute("INSERT INTO player_games (game_id, player_id, player_name, team, opp, game_date, season, home,"
                    " min, fga, fg3a, fg3m, fta, pf, pts, reb, oreb, dreb, ast, tov, source) VALUES"
                    " ('X1', 1000, 'Fuga', 'ATL', 'BOS', ?, ?, 1, 40, 40, 20, 20, 20, 0, 999, 99, 9, 90, 99, 0, 't')",
                    (D.isoformat(), season_for(D)))
    h = load_history(D)
    assert (h.pg["game_date"] < D).all()
    assert 999 not in h.pg["pts"].tolist()


def test_build_day(day):
    assert day["summary"]["games"] == 7
    picks = day["picks"]
    assert picks
    for p in picks:
        assert 0 <= p["conf"] <= 100
        assert not (p["risk"] == "ALTO" and p["tier"] in ("ÉLITE", "SÓLIDO"))  # regla estricta
        assert 2 <= len(p["reasons"]) <= 4
        assert p["line"] % 1 in (0.0, 0.5)


def test_mal_h2h_nunca_sin_alertas(day):
    for p in day["picks"]:
        a, n = (int(x) for x in p["h2h"].split("/")) if "/" in p["h2h"] else (0, 0)
        if n >= 3 and a / n <= 0.25:
            assert any(r["label"].startswith("Mal historial") for r in p["risks"])


def test_escudo_under(day):
    unders = [p for p in day["picks"] if p["side"] == "UNDER" and p["vacancy"]["outs"]]
    assert unders, "la demo debe tener equipos con bajas"
    for p in unders:
        assert any("compañero" in r["label"].lower() for r in p["risks"])


def test_probs_suman_uno():
    for disc in (True, False):
        for line in (0.5, 3.5, 4.0, 24.5, 25.0):
            o, u, pp = dist.probs(10, 3, line, disc)
            assert abs(o + u + pp - 1) < 1e-6


def test_momios():
    assert abs(dist.american_to_decimal(-110) - 1.909) < 1e-3
    assert dist.decimal_to_american(2.5) == 150
    assert dist.decimal_to_american(1.5) == -200
    nv_o, nv_u = dist.no_vig(1.909, 1.909)
    assert abs(nv_o - 0.5) < 1e-9


def test_estimador_redondeo():
    assert estimator.to_half(24.2) == 24.5
    assert estimator.to_half(0.2) == 0.5


def test_textos():
    assert norm_name("Doncic, Luka") == norm_name("Luka Dončić")
    assert norm_name("Jaren Jackson Jr.") == "jaren jackson"
    assert team_tri("GS") == "GSW" and team_tri("LA Clippers") == "LAC" and team_tri("Trail Blazers") == "POR"
    assert market_from_text("Total Points, Rebounds and Assists") == "PRA"
    assert market_from_text("player_points_assists") == "PA"
    assert market_from_text("Total 3-Point Field Goals Made") == "3PM"
    assert market_from_text("Double Double") is None


def test_parser_pdf_oficial():
    from backend.sources.injury_pdf import parse_lines
    lines = [
        "Injury Report: 04/23/26 08:30 PM", "Page 1 of 2",
        "Game Date Game Time Matchup Team Player Name Current Status Reason",
        "04/23/2026 07:00 (ET) NYK@ATL Atlanta Hawks Landale, Jock Out Injury/Illness - Right High Ankle;",
        "Sprain",
        "Houston Rockets Adams, Steven Out Injury/Illness - Left Ankle; Surgery",
        "Durant, Kevin Questionable Injury/Illness - Left Ankle; Sprain",
        "Shannon Jr., Terrence Questionable Injury/Illness - N/a; Illness",
        "Maxey, Tyrese Available Injury/Illness - Right Finger; Tendon",
        "Portland Trail Blazers NOT YET SUBMITTED",
        "08:00 (ET) LAL@HOU Los Angeles Lakers Doncic, Luka Out Injury/Illness - Left Hamstring; Strain",
    ]
    df = parse_lines(lines, D)
    got = {(r.team, r.player_name, r.status) for r in df.itertuples()}
    assert ("ATL", "Jock Landale", "OUT") in got
    assert ("HOU", "Kevin Durant", "GTD") in got
    assert ("HOU", "Terrence Shannon Jr.", "GTD") in got
    assert ("LAL", "Luka Doncic", "OUT") in got
    assert not any(n == "Tyrese Maxey" for _, n, _ in got)  # Available no cuenta como baja
    assert "Sprain" in df[df.player_name == "Jock Landale"].iloc[0]["comment"]


def test_parser_espn_summary():
    from backend.sources.espn_history import parse_summary
    labels = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF", "+/-"]
    def ath(i, name, vals, dnp=False):
        return {"athlete": {"id": str(i), "displayName": name, "position": {"abbreviation": "G"}},
                "didNotPlay": dnp, "stats": vals}
    data = {"boxscore": {"players": [
        {"team": {"abbreviation": "GS"}, "statistics": [{"labels": labels, "athletes": [
            ath(1, "Stephen Curry", ["35", "31", "10-21", "6-13", "5-5", "5", "7", "3", "1", "0", "1", "4", "2", "+8"]),
            ath(2, "Banca", [], dnp=True)]}]},
        {"team": {"abbreviation": "LAL"}, "statistics": [{"labels": labels, "athletes": [
            ath(3, "LeBron James", ["38", "28", "11-20", "2-5", "4-6", "9", "10", "4", "1", "1", "2", "7", "3", "-8"])]}]},
    ]}}
    p, t, pos = parse_summary(data, "E1", "2026-11-20", "2026-27", "GSW", "LAL")
    cur = p[p.player_name == "Stephen Curry"].iloc[0]
    assert (cur.pts, cur.fga, cur.fg3m, cur.fg3a, cur.fta, cur.reb, cur.oreb, cur.ast, cur.home, cur.opp) == \
        (31, 21, 6, 13, 5, 5, 1, 7, 1, "LAL")
    assert len(p) == 2 and set(t.team) == {"GSW", "LAL"} and len(pos) == 2


def test_baja_de_jugador_traspasado_cuenta():
    """Un jugador clave reportado OUT con su NUEVO equipo cuenta aunque nunca haya jugado ahí."""
    import make_demo_data
    make_demo_data.main(D)
    from backend import storage
    from backend.common import iso_now, norm_name
    from backend.model.engine import build_day
    g = storage.query("SELECT home, away FROM schedule WHERE game_date = ?", (D.isoformat(),)).iloc[5]
    team = g["home"]
    # estrella de OTRO equipo que no juega hoy, reportada OUT con 'team'
    other = storage.query("SELECT player_name, AVG(min) m FROM player_games WHERE team NOT IN (?, ?) "
                          "GROUP BY player_id ORDER BY m DESC LIMIT 1", (g["home"], g["away"])).iloc[0]["player_name"]
    storage.execute("INSERT OR REPLACE INTO injuries VALUES (?, ?, ?, ?, 'OUT', 'Trade', 't', ?)",
                    (D.isoformat(), team, other, norm_name(other), iso_now()))
    day = build_day(D)
    unders = [p for p in day["picks"] if p["team"] == team and p["side"] == "UNDER"]
    assert unders and all(other in p["vacancy"]["outs"] for p in unders)
    assert all(any(other in r["label"] for r in p["risks"]) for p in unders)


def test_diario_y_calibracion():
    """Registra picks, los califica con el box score y arma el resumen."""
    import make_demo_data
    make_demo_data.main(D)
    from backend import journal, storage
    from backend.model.engine import build_day
    day = build_day(D)
    picks = [dict(p, start_utc="2099-01-01T00:00:00Z") for p in day["picks"]]  # aún no empiezan
    n = journal.log_picks(D.isoformat(), picks)
    assert n > 0
    # simula que D-1 ya se jugó: movemos los picks a una fecha con box scores
    prev = storage.query("SELECT MAX(game_date) d FROM player_games").iloc[0]["d"]
    storage.execute("UPDATE pick_log SET date = ?", (prev,))
    graded = journal.grade()
    s = journal.summary(3650)
    assert graded > 0 and s["overall"]["n"] > 0
    assert all(r["result"] in ("WIN", "LOSS", "PUSH") for r in s["recent"])
    # calibración isotónica: monótona
    xs, ys = journal._pav(__import__("numpy").array([.4, .5, .6, .7]), __import__("numpy").array([1, 0, 1, 1]))
    assert all(a <= b for a, b in zip(ys, ys[1:]))


def test_seguimiento_18_picks(monkeypatch):
    """Foto de los 18 picks, congelado y estado con marcador simulado."""
    import make_demo_data
    make_demo_data.main(D)
    import pandas as pd
    from backend import tracker
    from backend.model.engine import build_day
    picks = [dict(p, start_utc="2099-01-01T00:00:00Z", line_source="mercado") for p in build_day(D)["picks"]]
    tracker.snapshot(D.isoformat(), picks)
    st = tracker.day_status.__wrapped__ if hasattr(tracker.day_status, "__wrapped__") else None
    rows = tracker.storage.query("SELECT * FROM top_log WHERE date = ?", (D.isoformat(),))
    assert len(rows) > 0 and rows["pick_id"].is_unique and not rows.duplicated(["player_id", "market"]).any()
    assert set(rows["risk"]) <= {"BAJO", "MEDIO"} and set(rows["tier"]) <= {"ÉLITE", "SÓLIDO"}
    # partido terminado: el jugador #1 hizo 0 de su estadística
    r0 = rows.sort_values("rank").iloc[0]
    games = {t: {"id": "1", "home": r0.team, "away": r0.opp, "state": "post", "detail": "Final"} for t in rows.team}
    box = pd.DataFrame([{"norm": tracker.norm_name(r0.player), "pts": 0, "reb": 0, "ast": 0, "fg3m": 0,
                         "pra": 0, "pr": 0, "pa": 0, "ra": 0}])
    monkeypatch.setattr(tracker, "_games", lambda d: games)
    monkeypatch.setattr(tracker, "_box", lambda g, d: box)
    res = tracker.day_status(D.isoformat())
    first = res["rows"][0]
    assert first["result"] == ("LOSS" if first["side"] == "OVER" else "WIN")
    assert res["counts"]["ganados"] + res["counts"]["perdidos"] + res["counts"]["empates"] == len(rows)
    h = tracker.history(3650)
    assert h["overall"]["n"] >= 1 and "Nivel" in h["by"]


def test_nunca_lineas_en_vivo_y_cordura():
    import make_demo_data
    make_demo_data.main(D)
    import pandas as pd
    from backend import storage
    from backend.common import iso_now
    from backend.model.engine import _sane_lines
    g = storage.query("SELECT home, away FROM schedule WHERE game_date = ?", (D.isoformat(),)).iloc[0]
    storage.execute("UPDATE schedule SET start_utc = '2000-01-01T00:00:00Z' WHERE home = ? AND game_date = ?",
                    (g["home"], D.isoformat()))
    df = pd.DataFrame([{"date": D.isoformat(), "home": g["home"], "away": g["away"], "player_name": "X Y",
                        "player_norm": "x y", "market": "PTS", "line": 8.5, "over_dec": 5.0, "under_dec": 1.15,
                        "book": "caesars", "source": "sgo", "fetched_at": iso_now()}])
    assert storage.save_prop_lines(df) == 0  # partido ya empezado: se rechaza
    rows = pd.DataFrame([{"line": 8.5, "over_dec": 5.0, "under_dec": 1.15},
                         {"line": 18.5, "over_dec": 1.9, "under_dec": 1.9}])
    ok = _sane_lines(rows, 19.0, 6.0)
    assert list(ok["line"]) == [18.5]  # el +400 a 8.5 de un jugador de 19 pts se descarta


def test_bajas_con_datos_reales():
    """Si el jugador ya jugó partidos sin el compañero, se usa esa evidencia."""
    import make_demo_data
    make_demo_data.main(D)
    from backend import storage
    from backend.common import iso_now, norm_name
    from backend.model.engine import build_day
    g = storage.query("SELECT home FROM schedule WHERE game_date = ?", (D.isoformat(),)).iloc[2]
    team = g["home"]
    star = storage.query("SELECT player_id, player_name, AVG(min) m FROM player_games WHERE team = ? "
                         "GROUP BY player_id ORDER BY m DESC LIMIT 1", (team,)).iloc[0]
    last6 = storage.query("SELECT game_id FROM team_games WHERE team = ? ORDER BY game_date DESC LIMIT 12", (team,))
    for gid in last6["game_id"][6:]:  # la estrella faltó a 6 partidos (no los más recientes)
        storage.execute("DELETE FROM player_games WHERE game_id = ? AND player_id = ?", (gid, int(star.player_id)))
    storage.execute("INSERT OR REPLACE INTO injuries VALUES (?, ?, ?, ?, 'OUT', 'x', 't', ?)",
                    (D.isoformat(), team, star.player_name, norm_name(star.player_name), iso_now()))
    picks = [p for p in build_day(D)["picks"] if p["team"] == team and p["player_id"] != int(star.player_id)]
    assert any(p["vac_evidence"] for p in picks)


def test_linea_inflada():
    import make_demo_data
    make_demo_data.main(D)
    from backend import storage
    from backend.model.engine import build_day
    r = storage.query("SELECT * FROM prop_lines WHERE market = 'PTS' LIMIT 1").iloc[0]
    import numpy as np
    pid = int(storage.query("SELECT player_id FROM player_games WHERE player_name = ? LIMIT 1",
                            (r.player_name,)).iloc[0, 0])
    last = storage.query("SELECT game_id, pts FROM player_games WHERE player_id = ? ORDER BY game_date DESC",
                         (pid,))
    med = float(np.median(last["pts"]))
    storage.execute("UPDATE player_games SET pts = ? WHERE player_id = ? AND game_id = ?",
                    (med * 2 + 10, pid, last.iloc[0]["game_id"]))  # partidazo anoche
    storage.execute("UPDATE prop_lines SET line = ? WHERE player_norm = ? AND market = 'PTS'",
                    (float(int(med * 1.3)) + 0.5, r.player_norm))
    p = [x for x in build_day(D)["picks"] if x["player_id"] == pid and x["market"] == "PTS"]
    over = [x for x in p if x["side"] == "OVER"][0]
    assert over["inflated"] and any(k["label"].startswith("Línea inflada") for k in over["risks"])


def test_orden_por_probabilidad_de_cobrar(day):
    """La lista sale ordenada por rank_score y expone forma, simulador y curvas compartidas."""
    picks = day["picks"]
    scores = [p["rank_score"] for p in picks]
    assert scores == sorted(scores, reverse=True)
    assert all("venue_hit" in p and "form" in p for p in picks)
    assert all("sim_p15" in p and "sim_p20" in p and "sim_p50" in p and "sim_p80" in p for p in picks)
    for p in picks[:20]:
        pl = day["players"][str(p["player_id"])]
        assert p["market"] in pl["sim_curves"] and len(pl["sim_curves"][p["market"]]) >= 3
        assert "tech" in pl


def test_seguimiento_solo_lineas_reales(day):
    from backend import tracker
    est = [dict(p, line_source="estimada") for p in day["picks"]]
    assert tracker.select_top(est) == []


def test_lineas_automaticas_reintentan_si_no_habia(monkeypatch):
    from backend import ingest, storage
    from backend.common import iso_now
    monkeypatch.setattr(ingest, "key", lambda k: "x")
    d = date(2030, 1, 1)
    storage.set_meta(f"sgo_state_{d.isoformat()}", {"at": iso_now(), "n": 0, "zeros": 1})
    assert ingest.lines_due(d)["sgo"] is False  # recién consultado
    from datetime import datetime, timedelta
    from backend.common import TZ
    old = (datetime.now(TZ) - timedelta(minutes=50)).isoformat()
    storage.set_meta(f"sgo_state_{d.isoformat()}", {"at": old, "n": 0, "zeros": 1})
    assert ingest.lines_due(d)["sgo"] is True   # sin props hace 50 min: reintenta
    storage.set_meta(f"sgo_state_{d.isoformat()}", {"at": old, "n": 120, "zeros": 1})
    assert ingest.lines_due(d)["sgo"] is False  # ya había props: espera 2 h


def test_sin_casinazo_ni_veto_pra(day):
    """Casinazo eliminado y sin vetos rígidos en config ni payload."""
    from backend.config import PARAMS
    from backend.model import engine
    assert not hasattr(engine, "casino_risk")
    assert not hasattr(PARAMS, "no_recommend_markets")
    assert not hasattr(PARAMS, "strict_markets")
    assert not hasattr(PARAMS, "elite_markets")
    assert not any(k.startswith("casino_") for k in PARAMS.__dataclass_fields__)
    for p in day["picks"]:
        assert "casino" not in p and "casino_detail" not in p
        pl = day["players"][str(p["player_id"])]
        tech = pl["tech"]
        assert {"shooting_volume", "pace", "rebounds_allowed"} <= set(tech.keys())
        ra = tech["rebounds_allowed"]
        assert ra["oreb"] is not None and ra["dreb"] is not None
        assert 1 <= ra["oreb_rank"] <= 30 and 1 <= ra["dreb_rank"] <= 30


def test_simulador_montecarlo_reproducible_y_coherente():
    """El simulador es reproducible por (fecha, player_id) y suma combinadas exactamente."""
    import numpy as np
    import pandas as pd
    from backend.model import sim

    cur = pd.DataFrame({
        "min": [34.0, 32.0, 36.0, 33.0, 35.0, 31.0, 34.0, 33.0],
        "fga": [18, 16, 20, 17, 19, 15, 18, 16],
        "fg3a": [7, 6, 8, 5, 7, 6, 8, 6],
        "fg3m": [3, 2, 4, 2, 3, 2, 3, 2],
        "fta": [5, 4, 6, 5, 4, 3, 6, 5],
        "pts": [25, 22, 29, 24, 26, 20, 27, 23],
        "reb": [6, 5, 7, 8, 6, 5, 7, 6],
        "ast": [7, 6, 8, 5, 7, 6, 9, 6],
    })
    kw = dict(
        date_iso="2026-11-28", player_id=42, cur=cur, prev=None,
        proj_by_stat={"pts": 24.5, "reb": 6.2, "ast": 6.8, "fg3m": 2.6},
        min_s=33.5, min_l5=34.0, min_l10=33.5, min_sd=2.5,
        spread_abs=12.0, pf_s=3.4, opp_fta_rank=5, ref_foul_factor=1.06, n_sims=5000,
    )
    r1 = sim.simulate_player(**kw)
    r2 = sim.simulate_player(**kw)
    assert r1["n_sims"] >= 5000
    assert np.array_equal(r1["draws"]["PTS"], r2["draws"]["PTS"])
    assert np.array_equal(r1["draws"]["PRA"], r1["draws"]["PTS"] + r1["draws"]["REB"] + r1["draws"]["AST"])
    assert np.array_equal(r1["draws"]["PR"], r1["draws"]["PTS"] + r1["draws"]["REB"])
    assert np.array_equal(r1["draws"]["PA"], r1["draws"]["PTS"] + r1["draws"]["AST"])
    assert np.array_equal(r1["draws"]["RA"], r1["draws"]["REB"] + r1["draws"]["AST"])
    s = sim.summarize_draws(r1["draws"]["PTS"])
    assert s["p15"] <= s["p20"] <= s["p50"] <= s["p80"]
    curve = sim.build_sim_curve(r1["draws"]["PTS"], 24.5, "PTS")
    assert all(pt["line"] % 1 == 0.5 for pt in curve)


def test_lineas_bajas_130_y_parlay_score(day):
    """Líneas bajas desde 1.30 decimal, parlay_score y Combinada Segura Sugerida."""
    import pandas as pd
    from backend.model.engine import _sane_lines

    rows = pd.DataFrame([
        {"line": 14.5, "over_dec": 1.32, "under_dec": 3.10},
        {"line": 19.5, "over_dec": 1.91, "under_dec": 1.91},
    ])
    ok = _sane_lines(rows, 19.5, 5.0, allow_alt=True)
    assert 14.5 in list(ok["line"]) and 19.5 in list(ok["line"])

    pps = day["parlay_picks"]
    assert pps, "la demo debe producir líneas bajas para parlays"
    for p in pps:
        assert p["market"] in {"PTS", "REB", "AST", "3PM"}
        assert 1.30 <= p["odds_dec"] <= 1.75
        assert 0 <= p["parlay_score"] <= 100
        assert p["tier"] in ("ÉLITE", "SÓLIDO", "JUSTO")
        assert p["side"] == "OVER"
        assert "top_risk" in p and "implied" in p and "prob_edge_pts" in p
    assert any(p["is_real_alt"] for p in pps), "demo incluye alternas reales"
    sp = day["safe_parlay"]
    if sp:
        assert 2 <= len(sp["legs"]) <= 4
        games = {"-".join(sorted((lg["team"], lg["opp"]))) for lg in sp["legs"]}
        assert len(games) == len(sp["legs"]), "patas de partidos distintos"


def test_nuevos_factores_nba_y_antifuga():
    """Forma casa/visita, H2H de equipo, standings, gira larga y altitud respetan < D."""
    import make_demo_data
    make_demo_data.main(D)
    from datetime import timedelta
    from backend import storage
    from backend.model import features

    # Inyecta un partido del día D (no debe entrar en venue_form, team_h2h ni standings)
    storage.execute(
        "INSERT OR REPLACE INTO team_games (game_id, team, opp, game_date, season, home, min, pts, fga, fg3m, fta, oreb, dreb, reb, ast, tov, pf, source) "
        "VALUES ('LEAK1', 'DEN', 'UTA', ?, ?, 1, 240, 200, 90, 20, 20, 10, 30, 40, 30, 10, 20, 't')",
        (D.isoformat(), season_for(D)),
    )
    h = features.load_history(D)
    vf = features.team_venue_form(h)
    assert "DEN" in vf and vf["DEN"]["overall"] is not None
    st = features.standings(h)
    assert len(st) == 30 and all(1 <= v["conf_rank"] <= 15 for v in st.values())
    assert st["DEN"]["wins"] + st["DEN"]["losses"] == st["DEN"]["gp"]
    imp = features.game_importance(st["DEN"], st["UTA"])
    assert imp["level"] in ("Alta", "Media", "Baja")
    # Verifica altitud y gira larga (3 juegos seguidos de visita)
    for k in (2, 1, 0):
        gd = (D - timedelta(days=k)).isoformat()
        storage.execute("DELETE FROM schedule WHERE game_date = ? AND (home = 'MIA' OR away = 'MIA')", (gd,))
        storage.execute(
            "INSERT OR REPLACE INTO schedule VALUES (?, ?, ?, 'DEN', 'MIA', 1, '', ?)",
            (f"RT{k}", gd, season_for(D), f"{gd}T23:00:00Z"),
        )
    h2 = features.load_history(D)
    fat = features.fatigue(h2, "MIA", game_home="DEN")
    assert fat["altitude"] is True and fat["altitude_venue"] == "DEN"
    assert fat["road_trip_len"] >= 3 and fat["long_road_trip"] is True


def test_referees_y_prediction_markets():
    """Parsers puros y métricas de árbitros y Prediction Markets (sin red)."""
    from backend.sources import prediction_markets as pm
    from backend.sources import referees

    sample_html = """
    <table>
      <tr><td>LAL @ BOS</td><td>Scott Foster (#48)</td><td>Tony Brothers (#25)</td><td>Sean Wright (#4)</td></tr>
    </table>
    """
    parsed = referees.parse_assignments_html(sample_html)
    assert parsed and parsed[0]["away"] == "LAL" and parsed[0]["home"] == "BOS"
    cm = referees.crew_metrics(parsed[0]["officials"])
    assert cm["strict"] is True and cm["foul_factor"] > 1.0

    poly_events = [{
        "title": "Celtics vs Lakers",
        "markets": [
            {"question": "Celtics vs Lakers", "outcomes": '["Celtics","Lakers"]', "outcomePrices": '["0.62","0.38"]'},
            {"question": "Jayson Tatum 25+ points", "outcomes": '["Yes","No"]', "outcomePrices": '["0.58","0.42"]'},
        ],
    }]
    games, props = pm.parse_polymarket_events(poly_events)
    assert ("BOS", "LAL") in games and games[("BOS", "LAL")]["team_probs"]["BOS"] == 0.62
    assert ("jayson tatum", "PTS") in props and props[("jayson tatum", "PTS")]["line"] == 24.5


def test_tracker_modos_separados(monkeypatch):
    """El seguimiento guarda Derechas y Líneas bajas (1.30+) con métricas separadas."""
    import make_demo_data
    import pandas as pd
    from backend import tracker
    from backend.model.engine import build_day

    make_demo_data.main(D)
    dres = build_day(D)
    picks = [dict(p, start_utc="2099-01-01T00:00:00Z", line_source="mercado") for p in dres["picks"]]
    parlays = [dict(p, start_utc="2099-01-01T00:00:00Z", parent_line_source="mercado") for p in dres["parlay_picks"]]
    tracker.snapshot(D.isoformat(), picks, parlays)
    rows = tracker.storage.query("SELECT * FROM top_log WHERE date = ?", (D.isoformat(),))
    assert "mode" in rows.columns and "parlay_score" in rows.columns
    assert "derecha" in set(rows["mode"]) and "parlay_baja" in set(rows["mode"])
    st_der = tracker.day_status(D.isoformat(), mode="derecha")
    st_par = tracker.day_status(D.isoformat(), mode="parlay_baja")
    assert st_der["rows"] and all(r["mode"] == "derecha" for r in st_der["rows"])
    assert st_par["rows"] and all(r["mode"] == "parlay_baja" for r in st_par["rows"])
    h = tracker.history(3650, mode="all")
    assert "by_mode" in h and "derecha" in h["by_mode"] and "parlay_baja" in h["by_mode"]
    assert "pending_by_mode" in h and h["pending_by_mode"]["parlay_baja"] > 0

    # Verifica persistencia de calificación desde player_games (sin depender de ESPN)
    past = tracker.storage.query("SELECT MAX(game_date) AS d FROM player_games WHERE game_date < ?", (D.isoformat(),))["d"].iloc[0]
    pg_row = tracker.storage.query("SELECT * FROM player_games WHERE game_date = ? LIMIT 1", (past,)).iloc[0]
    tracker.storage.execute(
        "INSERT OR REPLACE INTO top_log (date, rank, pick_id, player_id, player, team, opp, market, market_label, side, line, line_source, odds_dec, p_model, conf, tier, risk, score, risks, consistent, mode, late, frozen) "
        "VALUES (?, 1, 'test-grade-1', ?, ?, ?, ?, 'PTS', 'Puntos', 'OVER', 0.5, 'mercado', 1.35, 80.0, 80.0, 'SÓLIDO', 'BAJO', 80.0, '[]', 1, 'parlay_baja', 0, 0)",
        (past, int(pg_row.player_id), str(pg_row.player_name), str(pg_row.team), str(pg_row.opp)),
    )
    tracker.day_status(past)
    graded = tracker.storage.query("SELECT result, actual FROM top_log WHERE date = ? AND pick_id = 'test-grade-1'", (past,)).iloc[0]
    assert graded["result"] in ("WIN", "LOSS", "PUSH")
    assert graded["actual"] is not None

    # Múltiples props recomendadas del mismo jugador en distintos mercados se conservan
    dup_der = [
        {"id": "999-PTS-OVER", "player_id": 999, "market": "PTS", "status": "ACTIVO", "risk": "BAJO",
         "tier": "SÓLIDO", "line_source": "mercado", "rank_score": 80.0, "conf": 75.0},
        {"id": "999-REB-OVER", "player_id": 999, "market": "REB", "status": "ACTIVO", "risk": "BAJO",
         "tier": "SÓLIDO", "line_source": "mercado", "rank_score": 78.0, "conf": 73.0},
    ]
    assert len(tracker.select_top(dup_der)) == 2
    dup_par = [
        {"id": "999-PTS-over-baja", "player_id": 999, "market": "PTS", "status": "ACTIVO", "risk": "BAJO",
         "tier": "ÉLITE", "is_real_alt": False, "parent_line_source": "mercado", "parlay_score": 82.0, "p_model": 80.0},
        {"id": "999-REB-over-baja", "player_id": 999, "market": "REB", "status": "ACTIVO", "risk": "BAJO",
         "tier": "SÓLIDO", "is_real_alt": False, "parent_line_source": "mercado", "parlay_score": 76.0, "p_model": 77.0},
    ]
    assert len(tracker.select_parlay_low(dup_par)) == 2


def test_reglas_por_resultados(day):
    """Reglas suaves de sentido común: sin vetos rígidos, pero riesgo ALTO nunca recomendado."""
    picks = day["picks"]
    assert all(p["tier"] == "JUSTO" for p in picks if p["risk"] == "ALTO")
    assert all(p["tier"] == "JUSTO" for p in picks if p["status"] in ("OUT", "DOUBTFUL"))
    # Ningún mercado tiene prohibición artificial en config
    assert any(p["market"] == "PRA" for p in picks)


def test_injury_pdf_sin_espacios_2026():
    """El PDF oficial NBA 2026 pega palabras (x_tolerance < 3); debe asignar team y filtrar fecha."""
    from datetime import date
    from backend.sources import injury_pdf

    lines = [
        "Injury Report: 12/27/26 02:30 PM",
        "GameDate GameTime Matchup Team PlayerName CurrentStatus Reason",
        "12/27/2026 03:30(ET) OKC@HOU OklahomaCityThunder Caruso,Alex Out Injury/Illness-LeftAnkleSoreness",
        "Gilgeous-Alexander,Shai Out Injury/Illness-RightAnkleSprain",
        "Holmgren,Chet Out Injury/Illness-LeftKnee",
        "HoustonRockets SmithJr.,Jabari Available Injury/Illness-RightAnkleSprain",
        "Thornton,Bruce Out GLeague-OnAssignment",
        "12/28/2026 07:30(ET) NOP@TOR NewOrleansPelicans Player,Tomorrow Out Rest",
    ]
    df = injury_pdf.parse_lines(lines, date(2026, 12, 27))
    assert not df.empty
    assert df["team"].notna().all()
    okc = set(df[df["team"] == "OKC"]["player_name"])
    assert {"Alex Caruso", "Shai Gilgeous-Alexander", "Chet Holmgren"} <= okc
    assert set(df[df["team"] == "HOU"]["player_name"]) == {"Bruce Thornton"}
    assert "Tomorrow Player" not in set(df["player_name"])


def test_riesgo_masivo_paliza_y_bloqueo_cuota_108():
    """Spread -17.5 marca riesgo masivo ALTO; _find_parlay_low no pisa líneas reales 1.08."""
    import numpy as np
    from backend.config import PARAMS
    from backend.model import engine, sim

    c = {
        "status": "ACTIVO", "gp": 20, "opp": "OKC", "h2h_hits": {"over": 2, "under": 1}, "h2h_n": 3,
        "b2b": False, "three_in_four": False, "long_road_trip": False, "altitude": False,
        "rest_risk": False, "spread_abs": 17.5, "opp_outs": [{"name": f"P{i}", "min": 28} for i in range(5)],
        "opp_outs_min": 140.0, "min_s": 32.0, "min_l5": 32.0, "min_cv": 0.10, "net_gap": 10.0,
        "pf_s": 2.0, "opp_fta_rank": 15, "market": "REB", "fg3a_l5": 1.0, "fg3a_s": 1.0,
        "fga_l5": 15.0, "fga_s": 15.0,
    }
    risks = engine._risks("over", c, PARAMS)
    lvl, _ = engine._risk_level(risks, "ACTIVO")
    assert lvl == "ALTO"
    assert any("Riesgo masivo de paliza" in r["label"] for r in risks)

    draws = np.array([3, 4, 5, 6, 7, 8, 9, 10] * 625, dtype=float)
    vals = np.array([6, 7, 8, 7, 9, 8, 6, 7, 8, 7, 6, 8], dtype=float)
    ss = sim.summarize_draws(draws)
    # 4.5 tiene cuota real 1.08 y 5.5 tiene 1.20 -> ninguna es elegible y NO debe inventar estimada
    cand = engine._find_parlay_low(
        pid=1, market="REB", std_line=6.5, parent_line_source="mercado",
        alt_rows=None, draws=draws, sim_sum=ss, vals=vals, raw_est=6.8, sd_est=1.8,
        discrete=True, p_over_offset=0.0, min_s=30.0, min_cv=0.10, fga_s=14.0, fg3a_s=2.0,
        spread_abs=3.0, foul_pct=5.0, b2b=False, long_road_trip=False, altitude=False,
        status="ACTIVO", p=PARAMS, prob_fn=lambda L: 0.80, mkt_center=6.8, role_ok=True,
        all_real_over={4.5: (1.08, "fanduel"), 5.5: (1.20, "fanduel")},
    )
    assert cand is None


def test_espn_pausa_y_respaldo_sgo(monkeypatch):
    """Con SGO_API_KEY o ESPN en pausa, no satura ESPN y califica hoy con SGO."""
    from backend import common, ingest, storage, tracker
    from backend.sources import odds_providers as op

    monkeypatch.setattr(ingest, "key", lambda k: "x" if k == "SGO_API_KEY" else "")
    d = date(2030, 1, 2)
    assert ingest.lines_due(d)["espn"] is False

    monkeypatch.setattr(ingest, "key", lambda k: "")
    monkeypatch.setattr(ingest, "is_host_paused", lambda h: h == "site.api.espn.com")
    assert ingest.lines_due(d)["espn"] is False

    # Respaldo SGO para calificar el día actual cuando ESPN está en pausa
    today = common.today_local()
    t_iso = today.isoformat()
    storage.execute("DELETE FROM top_log WHERE date = ?", (t_iso,))
    storage.execute(
        "INSERT OR REPLACE INTO schedule VALUES ('T_SGO', ?, ?, 'HOU', 'OKC', 3, 'Final', '2000-01-01T00:00:00Z')",
        (t_iso, season_for(today)),
    )
    storage.execute(
        "INSERT OR REPLACE INTO top_log (date, rank, pick_id, player_id, player, team, opp, market, market_label, side, line, line_source, odds_dec, p_model, conf, tier, risk, score, risks, consistent, mode, late, frozen) "
        "VALUES (?, 1, 'sgo-fb-1', 123, 'Demo Star', 'HOU', 'OKC', 'PTS', 'Puntos', 'OVER', 15.5, 'mercado', 1.85, 65.0, 65.0, 'SÓLIDO', 'BAJO', 65.0, '[]', 1, 'derecha', 0, 0)",
        (t_iso,),
    )
    monkeypatch.setattr(tracker, "is_host_paused", lambda h: True)
    monkeypatch.setattr(tracker, "key", lambda k: "x" if k == "SGO_API_KEY" else "")
    monkeypatch.setattr(tracker, "cached_json", lambda k, fn, age: fn())
    monkeypatch.setattr(op, "fetch_sgo_results", lambda a, b: [{
        "id": "E1", "home": "HOU", "away": "OKC", "starts": "2000-01-01T00:00:00Z",
        "players": [{"name": "Demo Star", "team": "HOU", "pts": 22.0, "reb": 5.0, "ast": 4.0, "fg3m": 2.0}],
    }])
    res = tracker.day_status(t_iso)
    assert res["rows"][0]["result"] == "WIN"
    assert res["rows"][0]["actual"] == 22.0


def test_arbitros_ciudades_dvp_coherencia_y_scope():
    """Arbitros NBA por ciudad (sin G-League), DvP anti-fuga, PTS>=3*3PM y Resultados completos."""
    import numpy as np
    import pandas as pd
    from backend import journal, storage, tracker
    from backend.model import features, sim
    from backend.sources import referees

    html = """
    <table>
      <tr><td>New Orleans @ Toronto</td><td>James Capers (#19)</td><td>John Butler (#30)</td><td>Eric Lewis (#42)</td></tr>
      <tr><td>Golden State @ Phoenix</td><td>Tyler Ford (#39)</td><td>Ashley Moyer-Gleich (#13)</td><td>John Conley (#56)</td></tr>
      <tr><td>Windy City @ Greensboro</td><td>Biniam Maru (#45)</td><td>Ajay Gonnelli (#62)</td><td>Shem Rivera (#55)</td></tr>
      <tr><td>Salt Lake City @ Oklahoma City</td><td>Agon Abazi (#7)</td><td>Erica Parker (#49)</td><td>Lars Murray (#35)</td></tr>
    </table>
    """
    parsed = referees.parse_assignments_html(html)
    assert {(r["away"], r["home"]) for r in parsed} == {("NOP", "TOR"), ("GSW", "PHX")}

    import make_demo_data
    make_demo_data.main(D)
    h = features.load_history(D)
    pos_df = storage.query("SELECT * FROM players")
    pos_map = dict(zip(pos_df["player_id"], pos_df["position"]))
    dvp = features.dvp_profiles(h, pos_map)
    if pos_map:
        assert dvp and all(0.93 <= v["pts"] <= 1.07 for v in dvp.values())

    # Coherencia física del simulador: PTS >= 3 * 3PM en todas las iteraciones
    cur = pd.DataFrame({
        "min": [30.0] * 10, "fga": [15] * 10, "fg3a": [9] * 10, "fg3m": [4] * 10,
        "fta": [2] * 10, "pts": [16] * 10, "reb": [4] * 10, "ast": [3] * 10,
    })
    sr = sim.simulate_player(
        date_iso=D.isoformat(), player_id=77, cur=cur, prev=None,
        proj_by_stat={"pts": 15.0, "reb": 4.0, "ast": 3.0, "fg3m": 4.0},
        min_s=30.0, min_l5=30.0, min_l10=30.0, min_sd=2.0, n_sims=5000,
    )
    assert np.all(sr["draws"]["PTS"] >= 3.0 * sr["draws"]["3PM"])

    # Scope 'all' y 'other' devuelven JUSTO desde pick_log junto con top_log
    t_iso = D.isoformat()
    storage.execute("DELETE FROM pick_log WHERE date = ?", (t_iso,))
    storage.execute("DELETE FROM top_log WHERE date = ?", (t_iso,))
    storage.execute(
        "INSERT OR REPLACE INTO pick_log (date, pick_id, player_id, player, team, opp, market, side, line, odds_dec, book, p_model, p_precal, p_market, conf, tier, risk, consistent, logged_at, mode, parlay_score, is_real_alt, start_utc, result, actual) "
        "VALUES (?, 'pl-justo-1', 501, 'Bench Guy', 'LAL', 'BOS', 'PTS', 'OVER', 10.5, 1.9, 'draftkings', 51.0, 51.0, 50.0, 48.0, 'JUSTO', 'BAJO', 0, '2026-12-28', 'derecha', NULL, NULL, '2099-01-01T00:00:00Z', 'WIN', 12.0)",
        (t_iso,),
    )
    h_all = tracker.history(3650, mode="all", scope="all")
    h_oth = tracker.history(3650, mode="all", scope="other")
    assert h_all["overall"]["n"] >= 1 and h_all["by_scope"]["other"]["n"] >= 1
    assert h_oth["overall"]["n"] >= 1
    st_oth = tracker.day_status(t_iso, mode="all", scope="other")
    assert any(r["pick_id"] == "pl-justo-1" for r in st_oth["rows"])
