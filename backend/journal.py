"""Diario de resultados: guarda los picks del modelo, los califica con los box scores
y recalibra las probabilidades con lo que realmente pasó."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import storage
from .common import iso_now, today_local
from .config import DB_PATH

PROB_CAL_PATH = DB_PATH.parent / f"{DB_PATH.stem}_prob_calibration.json"  # una curva por base de datos
STAT = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "PRA": "pra", "PR": "pr", "PA": "pa", "RA": "ra"}
MIN_CAL_SAMPLES = 2000


# ------------------------------------------------------------------ registrar
def log_picks(date_iso: str, picks: list[dict], parlay_picks: list[dict] | None = None) -> int:
    """Guarda el lado favorito del modelo para cada jugador-mercado real (Derechas + Líneas bajas).

    Se sobrescribe mientras el partido no empieza (queda la última foto antes del juego)
    y nunca se toca una vez calificado.
    """
    now = datetime.now(timezone.utc)

    def started(s):
        try:
            return datetime.fromisoformat(str(s).replace("Z", "+00:00")) <= now
        except ValueError:
            return False

    locked = storage.query("SELECT pick_id FROM pick_log WHERE date = ? AND result IS NOT NULL", (date_iso,))
    locked_ids = set(locked["pick_id"]) if not locked.empty else set()
    parts: list[pd.DataFrame] = []

    if picks:
        df = pd.DataFrame(picks)
        df = df[df["line_source"] == "mercado"]
        if not df.empty:
            df = df.sort_values("p_model", ascending=False).drop_duplicates(["player_id", "market"])
            df = df[~df["start_utc"].map(started)]
            if locked_ids:
                df = df[~df["id"].isin(locked_ids)]
            if not df.empty:
                parts.append(pd.DataFrame({
                    "date": date_iso, "pick_id": df["id"], "player_id": df["player_id"], "player": df["player"],
                    "team": df["team"], "opp": df["opp"], "market": df["market"], "side": df["side"],
                    "line": df["line"], "odds_dec": df["odds_dec"], "book": df["book"], "p_model": df["p_model"],
                    "p_precal": df["p_precal"], "p_market": df["p_market"], "conf": df["conf"], "tier": df["tier"],
                    "risk": df["risk"], "consistent": df["consistent"].astype(int), "logged_at": iso_now(),
                    "mode": "derecha", "parlay_score": None, "is_real_alt": None, "start_utc": df["start_utc"],
                    "result": None, "actual": None, "graded_at": None,
                }))

    if parlay_picks:
        pdf = pd.DataFrame(parlay_picks)
        if not pdf.empty:
            has_real = "is_real_alt" in pdf.columns and pdf["is_real_alt"].fillna(False).astype(bool).any()
            if has_real:
                pdf = pdf[pdf["is_real_alt"].fillna(False).astype(bool)]
            elif "parent_line_source" in pdf.columns:
                pdf = pdf[pdf["parent_line_source"] == "mercado"]
            pdf = pdf[pdf["status"] != "OUT"]
            if not pdf.empty:
                pdf = pdf.sort_values(["p_model", "parlay_score"], ascending=False).drop_duplicates(["player_id", "market"])
                pdf = pdf[~pdf["start_utc"].map(started)]
                if locked_ids:
                    pdf = pdf[~pdf["id"].isin(locked_ids)]
                if not pdf.empty:
                    parts.append(pd.DataFrame({
                        "date": date_iso, "pick_id": pdf["id"], "player_id": pdf["player_id"], "player": pdf["player"],
                        "team": pdf["team"], "opp": pdf["opp"], "market": pdf["market"], "side": pdf["side"],
                        "line": pdf["line"], "odds_dec": pdf["odds_dec"], "book": pdf["book"], "p_model": pdf["p_model"],
                        "p_precal": None, "p_market": None, "conf": pdf["parlay_score"], "tier": pdf["tier"],
                        "risk": pdf["risk"], "consistent": (pdf["tier"] != "JUSTO").astype(int), "logged_at": iso_now(),
                        "mode": "parlay_baja", "parlay_score": pdf["parlay_score"],
                        "is_real_alt": pdf["is_real_alt"].fillna(False).astype(int) if "is_real_alt" in pdf.columns else 0,
                        "start_utc": pdf["start_utc"],
                        "result": None, "actual": None, "graded_at": None,
                    }))

    if not parts:
        return 0
    out = pd.concat(parts, ignore_index=True)
    return storage.upsert_df("pick_log", out)


# ------------------------------------------------------------------ calificar
def grade() -> int:
    """Califica los picks pendientes de partidos ya jugados."""
    pend = storage.query("SELECT * FROM pick_log WHERE result IS NULL AND date < ?",
                         ((today_local() + timedelta(days=1)).isoformat(),))
    if pend.empty:
        return 0
    n = 0
    for d, grp in pend.groupby("date"):
        pg = storage.query("SELECT player_id, team, pts, reb, ast, fg3m FROM player_games WHERE game_date = ?", (d,))
        teams_done = set(storage.query("SELECT team FROM team_games WHERE game_date = ?", (d,))["team"])
        if not pg.empty:
            pg["pra"], pg["pr"] = pg.pts + pg.reb + pg.ast, pg.pts + pg.reb
            pg["pa"], pg["ra"] = pg.pts + pg.ast, pg.reb + pg.ast
        by_pid = {int(r.player_id): r for r in pg.itertuples(index=False)}
        rows = []
        for r in grp.itertuples(index=False):
            if r.team not in teams_done:
                continue  # el partido aún no está en el historial
            pr = by_pid.get(int(r.player_id))
            if pr is None:
                res, actual = "VOID", None  # no jugó: la apuesta se anula
            else:
                actual = float(getattr(pr, STAT[r.market]))
                if actual == r.line:
                    res = "PUSH"
                elif (actual > r.line) == (r.side == "OVER"):
                    res = "WIN"
                else:
                    res = "LOSS"
            rows.append((res, actual, iso_now(), r.date, r.pick_id))
        if rows:
            with storage.connect() as con:
                con.executemany("UPDATE pick_log SET result = ?, actual = ?, graded_at = ? "
                                "WHERE date = ? AND pick_id = ?", rows)
            n += len(rows)
    if n:
        fit_calibration()
    return n


# ------------------------------------------------------------------ calibración
def _pav(x: np.ndarray, y: np.ndarray) -> tuple[list, list]:
    """Regresión isotónica (pool-adjacent-violators) sobre datos ordenados por x."""
    order = np.argsort(x)
    x, y = x[order], y[order].astype(float)
    blocks = [[y[i], 1.0, x[i], x[i]] for i in range(len(x))]  # media, peso, xmin, xmax
    i = 0
    while i < len(blocks) - 1:
        if blocks[i][0] > blocks[i + 1][0]:
            a, b = blocks[i], blocks[i + 1]
            w = a[1] + b[1]
            blocks[i] = [(a[0] * a[1] + b[0] * b[1]) / w, w, a[2], b[3]]
            del blocks[i + 1]
            i = max(i - 1, 0)
        else:
            i += 1
    xs = [(b[2] + b[3]) / 2 for b in blocks]
    ys = [b[0] for b in blocks]
    return xs, ys


def fit_calibration() -> dict:
    df = storage.query("SELECT p_precal, result FROM pick_log WHERE result IN ('WIN', 'LOSS') "
                       "AND p_precal IS NOT NULL AND COALESCE(mode, 'derecha') = 'derecha'")
    n = len(df)
    if n < MIN_CAL_SAMPLES:
        info = {"n": n, "active": False}
        PROB_CAL_PATH.write_text(json.dumps(info))
        return info
    xs, ys = _pav(df["p_precal"].to_numpy() / 100, (df["result"] == "WIN").to_numpy())
    info = {"n": n, "active": True, "x": xs, "y": ys, "fitted_at": iso_now()}
    PROB_CAL_PATH.write_text(json.dumps(info))
    return info


def load_calibration() -> dict:
    try:
        return json.loads(PROB_CAL_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"active": False, "n": 0}


def apply_calibration(p: float, cal: dict) -> float:
    """Mapea la probabilidad con lo observado, limitando el ajuste para evitar sobreajuste en extremos."""
    if not cal.get("active"):
        return p
    q = float(np.interp(p, cal["x"], cal["y"]))
    # Limita el ajuste isotónico a ±4.5 puntos para evitar saltos extremos (ej. 71% -> 100% o 43% -> 33%)
    q = min(min(0.95, p + 0.045), max(max(0.05, p - 0.045), q))
    w = cal["n"] / (cal["n"] + 3000)
    return min(0.97, max(0.03, w * q + (1 - w) * p))


# ------------------------------------------------------------------ resumen
def _agg(df: pd.DataFrame) -> dict:
    d = df[df["result"].isin(["WIN", "LOSS", "PUSH"])]
    wins, losses = int((d.result == "WIN").sum()), int((d.result == "LOSS").sum())
    profit = float(np.where(d.result == "WIN", d.odds_dec - 1, np.where(d.result == "LOSS", -1.0, 0.0)).sum())
    decided = wins + losses
    return {"n": len(d), "wins": wins, "losses": losses, "pushes": int((d.result == "PUSH").sum()),
            "hit": round(100 * wins / decided, 1) if decided else None,
            "expected": round(float(d.loc[d.result != "PUSH", "p_model"].mean()), 1) if decided else None,
            "profit": round(profit, 2), "roi": round(100 * profit / len(d), 1) if len(d) else None}


def summary(days: int = 30) -> dict:
    since = (today_local() - timedelta(days=days)).isoformat()
    df = storage.query("SELECT * FROM pick_log WHERE date >= ? ORDER BY date DESC, conf DESC", (since,))
    graded = df[df["result"].isin(["WIN", "LOSS", "PUSH"])] if not df.empty else df
    out = {"days": days, "logged": len(df), "pending": int(df["result"].isna().sum()) if not df.empty else 0,
           "overall": _agg(graded) if not graded.empty else _agg(pd.DataFrame(columns=["result", "odds_dec", "p_model"])),
           "calibration": load_calibration(), "groups": {}, "bins": [], "recent": []}
    if graded.empty:
        return out
    rec = graded[graded["tier"].isin(["ÉLITE", "SÓLIDO"])]
    out["recommended"] = _agg(rec)
    for col, label in (("tier", "Nivel"), ("market", "Estadística"), ("side", "Tipo"), ("consistent", "Consistente")):
        out["groups"][label] = [{"key": str(k), **_agg(g)} for k, g in graded.groupby(col)]
    dec = graded[graded["result"] != "PUSH"].copy()
    dec["bin"] = pd.cut(dec["p_model"], bins=[0, 45, 50, 55, 60, 65, 70, 75, 100])
    for b, g in dec.groupby("bin", observed=True):
        out["bins"].append({"bin": str(b), "predicted": round(float(g.p_model.mean()), 1),
                            "actual": round(100 * float((g.result == "WIN").mean()), 1), "n": len(g)})
    cols = ["date", "player", "team", "opp", "market", "side", "line", "actual", "result", "p_model", "tier",
            "odds_dec", "book"]
    out["recent"] = graded[cols].head(60).to_dict("records")
    return out
