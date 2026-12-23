"""Seguimiento de los 18 picks de "Mejores apuestas": foto antes de los partidos,
estado en vivo (pendiente / en juego / ganó / perdió) y estadísticas por nivel y riesgo."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import storage
from .common import cached_json, http_get, iso_now, norm_name, season_for, team_tri, today_local
from .sources.espn import scoreboard
from .sources.espn_history import SUMMARY, parse_summary

STAT = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "PRA": "pra", "PR": "pr", "PA": "pa", "RA": "ra"}
RISK_ORDER = {"BAJO": 0, "MEDIO": 1, "ALTO": 2}


# ------------------------------------------------------------------ foto del día
def select_top(picks: list[dict], n: int | None = None) -> list[dict]:
    """Los picks RECOMENDADOS que ves en pantalla (Muy recomendables + Recomendables):
    mejor lado por jugador, uno por jugador, sin OUT ni riesgo alto, línea real si la hay."""
    if not picks:
        return []
    df = pd.DataFrame(picks)
    df = df[(df["status"] != "OUT") & (df["risk"] != "ALTO") & (df["tier"].isin(["ÉLITE", "SÓLIDO"]))]
    df = df[df["line_source"] == "mercado"]  # solo líneas reales: lo estimado nunca se califica
    if "rank_score" not in df.columns:
        df["rank_score"] = df["conf"]
    df = df.sort_values(["rank_score", "conf"], ascending=False)
    df = df.drop_duplicates(["player_id", "market"]).drop_duplicates("player_id")
    return (df.head(n) if n else df).to_dict("records")


def snapshot(date_iso: str, picks: list[dict]) -> None:
    """Guarda los picks recomendados del día. Cada partido se CONGELA al empezar:
    lo que se registró antes del inicio ya no cambia, se juegue o no."""
    started = storage.started_teams(date_iso)
    existing = storage.query("SELECT * FROM top_log WHERE date = ?", (date_iso,))
    frozen = existing[existing["team"].isin(started)] if not existing.empty else existing
    frozen_teams = set(frozen["team"]) | set(frozen["opp"]) if not frozen.empty else set()
    # partidos ya empezados: se respeta lo guardado; si nunca se guardó nada de ese partido,
    # se guarda ahora (las líneas y lesionados ya están congelados al inicio, así que es la foto previa)
    new = [p for p in select_top(picks) if p["team"] not in frozen_teams]
    rows = frozen.to_dict("records") if not frozen.empty else []
    now = iso_now()
    for p in new:
        rows.append({
            "date": date_iso, "rank": 0, "pick_id": p["id"], "player_id": p["player_id"], "player": p["player"],
            "team": p["team"], "opp": p["opp"], "market": p["market"], "market_label": p["market_label"],
            "side": p["side"], "line": p["line"], "line_source": p["line_source"], "odds_dec": p["odds_dec"],
            "book": p["book"], "p_model": p["p_model"], "conf": p["conf"], "tier": p["tier"], "risk": p["risk"],
            "score": p.get("rank_score", p["conf"]),
            "risks": json.dumps([r["label"] for r in p["risks"][:3]], ensure_ascii=False),
            "consistent": int(bool(p.get("consistent"))), "start_utc": p.get("start_utc"),
            "inflated": int(bool(p.get("inflated"))), "floor_pick": int(bool(p.get("floor_pick"))),
            "created_at": now, "late": int(p["team"] in started), "frozen": int(p["team"] in started),
            "result": None, "actual": None, "graded_at": None,
        })
    storage.execute("DELETE FROM top_log WHERE date = ?", (date_iso,))
    if not rows:
        return
    df = pd.DataFrame(rows)
    if "score" not in df.columns:
        df["score"] = df["conf"]
    df["score"] = df["score"].fillna(df["conf"])
    df = df.sort_values("score", ascending=False)
    df["rank"] = range(1, len(df) + 1)
    storage.upsert_df("top_log", df)


# ------------------------------------------------------------------ estado en vivo
def _box(ev: dict, d: date) -> pd.DataFrame:
    """Estadísticas (en vivo o finales) de un partido desde ESPN."""
    eid = ev["id"]
    final = ev["state"] == "post"
    data = cached_json(f"espn_live_{eid}_{'f' if final else 'l'}",
                       lambda: http_get(SUMMARY, params={"event": eid}, retries=1), None if final else 45)
    p, _, _ = parse_summary(data, f"E{eid}", d.isoformat(), season_for(d), ev["home"], ev["away"])
    if p.empty:
        return p
    p["pra"], p["pr"] = p.pts + p.reb + p.ast, p.pts + p.reb
    p["pa"], p["ra"] = p.pts + p.ast, p.reb + p.ast
    p["norm"] = p["player_name"].map(norm_name)
    return p


def _games(d: date) -> dict:
    data = scoreboard(d, max_age_s=45)
    out = {}
    for e in data.get("events", []):
        comp = e["competitions"][0]
        teams = {c["homeAway"]: team_tri(c["team"]["abbreviation"]) for c in comp["competitors"]}
        st = (comp.get("status") or e.get("status") or {}).get("type", {})
        g = {"id": e["id"], "home": teams.get("home"), "away": teams.get("away"),
             "state": st.get("state", "pre"), "detail": st.get("shortDetail", "")}
        out[g["home"]] = out[g["away"]] = g
    return out


def _decide(side: str, line: float, actual: float, final: bool) -> str:
    over = side == "OVER"
    if final:
        if actual == line:
            return "PUSH"
        return "WIN" if (actual > line) == over else "LOSS"
    if over and actual > line:
        return "WIN"   # ya lo superó: ganada aunque siga el partido
    if not over and actual > line:
        return "LOSS"  # ya se pasó: perdida aunque siga el partido
    return "LIVE"


def day_status(date_iso: str) -> dict:
    rows = storage.query("SELECT * FROM top_log WHERE date = ? ORDER BY rank", (date_iso,))
    if rows.empty:
        return {"date": date_iso, "rows": [], "counts": {}}
    d = date.fromisoformat(date_iso)
    pending = rows["result"].isna().any()
    games, boxes, errors = {}, {}, []
    saved = None
    if pending:
        try:
            games = _games(d)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"marcador ESPN: {exc}")
    out, updates = [], []
    for r in rows.to_dict("records"):
        for k in ("result", "actual"):  # pandas devuelve NaN en vez de None
            if isinstance(r[k], float) and np.isnan(r[k]):
                r[k] = None
        r["risks"] = json.loads(r["risks"] or "[]")
        r["state"], r["detail"] = ("final", "") if r["result"] else ("pre", "")
        if r["result"] is None:
            g = games.get(r["team"])
            if not g and d < today_local():  # ESPN no respondió: califica con el historial guardado
                if saved is None:
                    saved = storage.query("SELECT * FROM player_games WHERE game_date = ?", (date_iso,))
                    if not saved.empty:
                        saved["norm"] = saved["player_name"].map(norm_name)
                        saved["pra"], saved["pr"] = saved.pts + saved.reb + saved.ast, saved.pts + saved.reb
                        saved["pa"], saved["ra"] = saved.pts + saved.ast, saved.reb + saved.ast
                me = saved[saved["norm"] == norm_name(r["player"])] if not saved.empty else saved
                if not me.empty:
                    r["actual"] = float(me.iloc[0][STAT[r["market"]]])
                    r["result"] = _decide(r["side"], r["line"], r["actual"], True)
                    r["state"] = "final"
                elif not saved.empty and (saved["team"] == r["team"]).any():
                    r["result"], r["state"] = "VOID", "final"  # su equipo jugó y él no aparece
            if g:
                r["detail"] = g["detail"]
                r["state"] = {"pre": "pre", "in": "in", "post": "final"}.get(g["state"], "pre")
                if g["state"] in ("in", "post"):
                    try:
                        if g["id"] not in boxes:
                            boxes[g["id"]] = _box(g, d)
                        b = boxes[g["id"]]
                        me = b[b["norm"] == norm_name(r["player"])] if not b.empty else b
                        if me.empty:
                            if g["state"] == "post":
                                r["result"] = "VOID"
                        else:
                            r["actual"] = float(me.iloc[0][STAT[r["market"]]])
                            dec = _decide(r["side"], r["line"], r["actual"], g["state"] == "post")
                            r["live_result"] = dec
                            if g["state"] == "post":
                                r["result"] = dec
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"box score {r['team']}: {exc}")
                if r["result"]:
                    updates.append((r["result"], r["actual"], iso_now(), date_iso, r["pick_id"]))
        out.append(r)
    if updates:
        with storage.connect() as con:
            con.executemany("UPDATE top_log SET result = ?, actual = ?, graded_at = ? WHERE date = ? AND pick_id = ?",
                            updates)
    st = [x.get("result") or ("LIVE_" + x["live_result"] if x.get("live_result") else x["state"]) for x in out]
    counts = {
        "ganados": sum(s in ("WIN", "LIVE_WIN") for s in st),
        "perdidos": sum(s in ("LOSS", "LIVE_LOSS") for s in st),
        "en_juego": sum(s == "LIVE_LIVE" or s == "in" for s in st),
        "pendientes": sum(s == "pre" for s in st),
        "empates": sum(s in ("PUSH", "VOID") for s in st),
    }
    return {"date": date_iso, "rows": out, "counts": counts, "errors": errors,
            "late": bool(rows["late"].max()), "frozen": bool(rows["frozen"].max())}


def grade_past() -> int:
    """Califica con el historial guardado los días anteriores que quedaron pendientes."""
    pend = storage.query("SELECT DISTINCT date FROM top_log WHERE result IS NULL AND date < ?",
                         (today_local().isoformat(),))
    n = 0
    for d in pend["date"]:
        try:
            res = day_status(d)
            n += sum(1 for r in res["rows"] if r.get("result"))
        except Exception:  # noqa: BLE001
            continue
    return n


# ------------------------------------------------------------------ historial de rendimiento
def _agg(g: pd.DataFrame) -> dict:
    w, l_ = int((g.result == "WIN").sum()), int((g.result == "LOSS").sum())
    profit = float(np.where(g.result == "WIN", g.odds_dec - 1, np.where(g.result == "LOSS", -1.0, 0.0)).sum())
    return {"n": len(g), "wins": w, "losses": l_, "hit": round(100 * w / (w + l_), 1) if w + l_ else None,
            "expected": round(float(g.p_model.mean()), 1) if len(g) else None,
            "profit": round(profit, 2)}


def history(days: int = 30) -> dict:
    since = (today_local() - timedelta(days=days)).isoformat()
    df = storage.query("SELECT * FROM top_log WHERE date >= ? ORDER BY date DESC, rank", (since,))
    g = df[df["result"].isin(["WIN", "LOSS", "PUSH"])] if not df.empty else df
    out = {"days": days, "overall": _agg(g) if not g.empty else None, "by": {}, "daily": []}
    for d, x in (df.groupby("date", sort=False) if not df.empty else []):
        out["daily"].append({"date": d, **_agg(x[x["result"].isin(["WIN", "LOSS", "PUSH"])]),
                             "pending": int(x["result"].isna().sum())})
    if g.empty:
        return out
    g = g.assign(rank_group=pd.cut(g["rank"], [0, 3, 6, 1000], labels=["Top 1-3", "4-6", "7 en adelante"]).astype(str),
                 consistent=g["consistent"].map({1: "Consistentes", 0: "No consistentes"}),
                 inflated=g["inflated"].fillna(0).map({1: "Con línea inflada", 0: "Línea normal"}),
                 floor_pick=g["floor_pick"].fillna(0).map({1: "Picks de piso", 0: "Otros"}),
                 side=g["side"].map({"OVER": "Más de", "UNDER": "Menos de"}))
    for col, label in (("tier", "Nivel"), ("risk", "Riesgo"), ("rank_group", "Posición en la lista"),
                       ("consistent", "Consistencia"), ("floor_pick", "Pick de piso"), ("inflated", "Línea inflada"),
                       ("side", "Tipo"), ("market_label", "Estadística")):
        items = [{"key": str(k), **_agg(x)} for k, x in g.groupby(col)]
        if col == "rank_group":
            order = {"Top 1-3": 0, "4-6": 1, "7 en adelante": 2}
            items.sort(key=lambda it: order.get(it["key"], 9))
        out["by"][label] = items
    return out
