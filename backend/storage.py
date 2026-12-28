"""Persistencia local en SQLite (historial, agenda, lesionados y líneas por fecha)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

import pandas as pd

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS player_games (
    game_id TEXT, player_id INTEGER, player_name TEXT, team TEXT, opp TEXT,
    game_date TEXT, season TEXT, home INTEGER, min REAL, fga REAL, fg3a REAL,
    fg3m REAL, fta REAL, pf REAL, pts REAL, reb REAL, oreb REAL, dreb REAL,
    ast REAL, tov REAL, source TEXT,
    PRIMARY KEY (game_id, player_id)
);
CREATE INDEX IF NOT EXISTS ix_pg_date ON player_games(game_date);
CREATE INDEX IF NOT EXISTS ix_pg_player ON player_games(player_id);

CREATE TABLE IF NOT EXISTS team_games (
    game_id TEXT, team TEXT, opp TEXT, game_date TEXT, season TEXT, home INTEGER,
    min REAL, pts REAL, fga REAL, fg3m REAL, fta REAL, oreb REAL, dreb REAL,
    reb REAL, ast REAL, tov REAL, pf REAL, source TEXT,
    PRIMARY KEY (game_id, team)
);
CREATE INDEX IF NOT EXISTS ix_tg_date ON team_games(game_date);

CREATE TABLE IF NOT EXISTS schedule (
    game_id TEXT PRIMARY KEY, game_date TEXT, season TEXT, home TEXT, away TEXT,
    status INTEGER, status_text TEXT, start_utc TEXT
);
CREATE INDEX IF NOT EXISTS ix_sched_date ON schedule(game_date);

CREATE TABLE IF NOT EXISTS injuries (
    date TEXT, team TEXT, player_name TEXT, player_norm TEXT, status TEXT,
    comment TEXT, source TEXT, fetched_at TEXT,
    PRIMARY KEY (date, team, player_norm)
);

CREATE TABLE IF NOT EXISTS game_lines (
    date TEXT, home TEXT, away TEXT, spread_home REAL, total REAL,
    provider TEXT, source TEXT, fetched_at TEXT,
    PRIMARY KEY (date, home, away)
);

CREATE TABLE IF NOT EXISTS prop_lines (
    date TEXT, home TEXT, away TEXT, player_name TEXT, player_norm TEXT,
    market TEXT, line REAL, over_dec REAL, under_dec REAL, book TEXT,
    source TEXT, fetched_at TEXT,
    PRIMARY KEY (date, player_norm, market, book, source)
);
CREATE TABLE IF NOT EXISTS prop_lines_history (
    date TEXT, player_norm TEXT, market TEXT, line REAL, over_dec REAL,
    under_dec REAL, book TEXT, source TEXT, fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS estimator_pairs (
    date TEXT, player_norm TEXT, market TEXT, raw_est REAL, line REAL,
    PRIMARY KEY (date, player_norm, market)
);

CREATE TABLE IF NOT EXISTS pick_log (
    date TEXT, pick_id TEXT, player_id INTEGER, player TEXT, team TEXT, opp TEXT, market TEXT,
    side TEXT, line REAL, odds_dec REAL, book TEXT, p_model REAL, p_precal REAL, p_market REAL,
    conf REAL, tier TEXT, risk TEXT, consistent INTEGER, logged_at TEXT,
    result TEXT, actual REAL, graded_at TEXT,
    PRIMARY KEY (date, pick_id)
);

CREATE TABLE IF NOT EXISTS top_log (
    date TEXT, rank INTEGER, pick_id TEXT, player_id INTEGER, player TEXT, team TEXT, opp TEXT,
    market TEXT, market_label TEXT, side TEXT, line REAL, line_source TEXT, odds_dec REAL, book TEXT,
    p_model REAL, conf REAL, tier TEXT, risk TEXT, risks TEXT, consistent INTEGER, start_utc TEXT,
    created_at TEXT, late INTEGER, frozen INTEGER, result TEXT, actual REAL, graded_at TEXT,
    PRIMARY KEY (date, pick_id)
);

CREATE TABLE IF NOT EXISTS prop_alt_lines (
    date TEXT, home TEXT, away TEXT, player_name TEXT, player_norm TEXT,
    market TEXT, line REAL, over_dec REAL, under_dec REAL, book TEXT,
    source TEXT, fetched_at TEXT,
    PRIMARY KEY (date, player_norm, market, line, book, source)
);
CREATE INDEX IF NOT EXISTS ix_alt_date ON prop_alt_lines(date);

CREATE TABLE IF NOT EXISTS game_referees (
    date TEXT, home TEXT, away TEXT, officials TEXT, fetched_at TEXT,
    PRIMARY KEY (date, home, away)
);

CREATE TABLE IF NOT EXISTS players (player_id INTEGER PRIMARY KEY, position TEXT);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH, timeout=60)  # el piloto automático y la página escriben a la vez
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db() -> None:
    with connect() as con:
        con.executescript(SCHEMA)
        for table, col in (
            ("top_log", "inflated INTEGER"),
            ("top_log", "floor_pick INTEGER"),
            ("top_log", "score REAL"),
            ("top_log", "mode TEXT DEFAULT 'derecha'"),
            ("top_log", "parlay_score REAL"),
            ("pick_log", "mode TEXT DEFAULT 'derecha'"),
            ("pick_log", "parlay_score REAL"),
            ("pick_log", "is_real_alt INTEGER"),
            ("pick_log", "start_utc TEXT"),
        ):
            try:  # migración segura de bases viejas (sin borrar datos)
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
            except Exception:  # noqa: BLE001
                pass


def upsert_df(table: str, df: pd.DataFrame) -> int:
    if df is None or df.empty:
        return 0
    cols = list(df.columns)
    sql = (f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) "
           f"VALUES ({','.join('?' * len(cols))})")
    rows = [tuple(None if (isinstance(v, float) and pd.isna(v)) else v for v in r)
            for r in df.itertuples(index=False, name=None)]
    with connect() as con:
        con.executemany(sql, rows)
    return len(rows)


def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    with connect() as con:
        return pd.read_sql_query(sql, con, params=params)


def execute(sql: str, params: tuple = ()) -> None:
    with connect() as con:
        con.execute(sql, params)


def set_meta(key: str, value) -> None:
    execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def get_meta(key: str, default=None):
    df = query("SELECT value FROM meta WHERE key = ?", (key,))
    if df.empty:
        return default
    try:
        return json.loads(df.iloc[0]["value"])
    except (TypeError, json.JSONDecodeError):
        return default


def repair_live_lines() -> int:
    """Arregla bases viejas: borra líneas descargadas con el partido ya empezado y
    recupera la última línea previa al partido desde el historial de descargas."""
    from datetime import datetime, timezone
    pl = query("SELECT p.*, s.start_utc FROM prop_lines p JOIN schedule s "
               "ON s.game_date = p.date AND s.home = p.home AND s.away = p.away")
    if pl.empty:
        return 0

    def ts(x):
        try:
            return datetime.fromisoformat(str(x).replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            return None
    bad = pl[[(ts(f) is not None and ts(s) is not None and ts(f) >= ts(s)) for f, s in zip(pl.fetched_at, pl.start_utc)]]
    fixed = 0
    for r in bad.itertuples(index=False):
        execute("DELETE FROM prop_lines WHERE date = ? AND player_norm = ? AND market = ? AND book = ? AND source = ?",
                (r.date, r.player_norm, r.market, r.book, r.source))
        hist = query("SELECT * FROM prop_lines_history WHERE date = ? AND player_norm = ? AND market = ? "
                     "AND book = ? AND source = ? ORDER BY fetched_at", (r.date, r.player_norm, r.market, r.book, r.source))
        hist = hist[[ts(f) is not None and ts(f) < ts(r.start_utc) for f in hist.fetched_at]] if not hist.empty else hist
        if not hist.empty:
            h = hist.iloc[-1]
            upsert_df("prop_lines", pd.DataFrame([{
                "date": r.date, "home": r.home, "away": r.away, "player_name": r.player_name,
                "player_norm": r.player_norm, "market": r.market, "line": h.line, "over_dec": h.over_dec,
                "under_dec": h.under_dec, "book": r.book, "source": r.source, "fetched_at": h.fetched_at}]))
        fixed += 1
    return fixed


def replace_injuries(date_iso: str, df: pd.DataFrame) -> int:
    execute("DELETE FROM injuries WHERE date = ?", (date_iso,))
    return upsert_df("injuries", df)


def started_teams(date_iso: str) -> set:
    """Equipos cuyo partido de esa fecha YA empezó (según la hora oficial de inicio)."""
    from datetime import datetime, timezone
    sched = query("SELECT home, away, start_utc FROM schedule WHERE game_date = ?", (date_iso,))
    now = datetime.now(timezone.utc)
    out = set()
    for h, a, s in sched.itertuples(index=False):
        try:
            if s and datetime.fromisoformat(str(s).replace("Z", "+00:00")) <= now:
                out |= {h, a}
        except ValueError:
            continue
    return out


def save_prop_lines(df: pd.DataFrame) -> int:
    """Fusiona descargas parciales del mismo día (upsert) y guarda el histórico.

    Regla de oro: las líneas de un partido que YA EMPEZÓ nunca se guardan
    (serían líneas en vivo). Se conserva la última línea de antes del partido."""
    if df is None or df.empty:
        return 0
    if "home" in df.columns:
        keep = []
        for d, g in df.groupby("date"):
            started = started_teams(d)
            keep.append(g[~(g["home"].isin(started) | g["away"].isin(started))] if started else g)
        df = pd.concat(keep) if keep else df.iloc[0:0]
        if df.empty:
            return 0
    # Conserva todas las líneas (incluyendo alternas) en prop_alt_lines
    alt_cols = ["date", "home", "away", "player_name", "player_norm", "market", "line",
                "over_dec", "under_dec", "book", "source", "fetched_at"]
    alt_df = df[[c for c in alt_cols if c in df.columns]]
    upsert_df("prop_alt_lines", alt_df)
    # En prop_lines (una por jugador/mercado/casa/fuente) se guarda la línea más cercana al par (~1.91)
    main_df = df.copy()
    if len(main_df) > 1:
        main_df["_bal"] = (main_df["over_dec"].fillna(1.91) - 1.91).abs()
        main_df = (main_df.sort_values("_bal")
                   .drop_duplicates(["date", "player_norm", "market", "book", "source"], keep="first")
                   .drop(columns=["_bal"]))
    n = upsert_df("prop_lines", main_df)
    hist = main_df[["date", "player_norm", "market", "line", "over_dec", "under_dec",
                    "book", "source", "fetched_at"]]
    with connect() as con:
        hist.to_sql("prop_lines_history", con, if_exists="append", index=False)
    return n
