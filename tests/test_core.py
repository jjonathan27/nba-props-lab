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
    assert len(rows) > 0 and rows["player_id"].is_unique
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
    """La lista sale ordenada por rank_score y los irregulares nunca son recomendados."""
    picks = day["picks"]
    scores = [p["rank_score"] for p in picks]
    assert scores == sorted(scores, reverse=True)
    assert all(p["tier"] == "JUSTO" for p in picks if p["irregular"])
    assert all("venue_hit" in p and "form" in p for p in picks)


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


# ---------------------------------------------------------------- riesgo de casinazo
def _cr(**kw):
    from backend.config import PARAMS
    from backend.model.engine import casino_risk
    base = dict(over=True, market="PTS", line=20.5, open_line=20.5, dec=1.90, real_price=True, season=20.0,
                l5=20.0, l10=20.0, min_s=32.0, min_l5=32.0, vol_s=15.0, vol_l5=15.0, has_outs=False, p=PARAMS)
    base.update(kw)
    return [t["kind"] for t in casino_risk(**base)]


def test_casinazo_ajuste_de_libros():
    assert _cr() == []                                    # sin movimiento ni momio castigado
    assert _cr(dec=1.70) == ["libros"]                    # momio < 1.78
    assert _cr(line=22.5, open_line=20.5) == ["libros"]   # la línea subió 2 en un "Más de"
    assert _cr(market="REB", line=8.5, open_line=7.5, season=8, l5=8, l10=8) == ["libros"]
    assert _cr(over=False, line=18.5, open_line=20.5) == ["libros"]  # "Menos de": la línea bajó
    assert _cr(dec=1.70, real_price=False, open_line=None) == []     # sin momio real no hay etiqueta


def test_casinazo_racha_con_ajuste():
    # racha (L5 25% arriba) + la casa subió la línea -> ambas etiquetas
    assert _cr(l5=25.0, line=22.5, open_line=20.5) == ["libros", "racha"]
    # racha + línea muy por encima de su temporada (sin movimiento intradía)
    assert _cr(l5=25.0, line=23.5, open_line=23.5) == ["racha"]
    # racha sin ajuste de libros: no es casinazo
    assert _cr(l5=25.0) == []
    # racha + salto de minutos sin bajas en su equipo
    assert _cr(l5=25.0, min_l5=40.0) == ["racha"]
    assert _cr(l5=25.0, min_l5=40.0, has_outs=True) == []


def test_casinazo_no_oculta_picks(day):
    """La etiqueta solo advierte: los picks siguen en la lista con su detalle."""
    assert all("casino" in p and "casino_detail" in p for p in day["picks"])


def test_casinazo_flexible_solo_extremos_penalizan():
    from backend.config import PARAMS
    from backend.model.engine import casino_risk
    base = dict(over=True, market="PTS", line=20.5, open_line=20.5, dec=1.90, real_price=True, season=20.0,
                l5=20.0, l10=20.0, min_s=32.0, min_l5=32.0, vol_s=15.0, vol_l5=15.0, has_outs=False, p=PARAMS)
    assert not casino_risk(**{**base, "dec": 1.72})[0]["severe"]      # ajuste normal: solo advierte
    assert casino_risk(**{**base, "dec": 1.55})[0]["severe"]          # momio muy castigado: resta
    assert casino_risk(**{**base, "line": 23.5, "open_line": 20.5})[0]["severe"]  # se movió 3 puntos


def test_reglas_por_resultados(day):
    from backend.config import PARAMS
    picks = day["picks"]
    assert not [p for p in picks if p["market"] in PARAMS.no_recommend_markets and p["tier"] != "JUSTO"]
    assert not [p for p in picks if p["side"] == "OVER" and p["tier"] != "JUSTO" and p["p_model"] < 56 - 0.5]
    for p in picks:
        if p["tier"] == "ÉLITE":
            assert p["floor_pick"] or p["market"] in PARAMS.elite_markets or p["side"] == "UNDER"
