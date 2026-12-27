"""Seguimiento de picks por modo ("derecha" vs "parlay_baja"): foto previa al partido,
estado en vivo (pendiente / en juego / ganó / perdió) y métricas separadas."""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import storage
from .common import cached_json, http_get, is_host_paused, iso_now, norm_name, season_for, team_tri, today_local
from .config import key
from .sources import odds_providers as op
from .sources.espn import scoreboard
from .sources.espn_history import SUMMARY, parse_summary

STAT = {"PTS": "pts", "REB": "reb", "AST": "ast", "3PM": "fg3m", "PRA": "pra", "PR": "pr", "PA": "pa", "RA": "ra"}
RISK_ORDER = {"BAJO": 0, "MEDIO": 1, "ALTO": 2}
MODES = ("derecha", "parlay_baja")
MODE_LABELS = {"derecha": "Derechas", "parlay_baja": "Líneas bajas (1.30+)"}


# ------------------------------------------------------------------ selección
def select_top(picks: list[dict], n: int | None = None) -> list[dict]:
    """Los picks RECOMENDADOS de Derechas (ÉLITE + SÓLIDO) con línea real."""
    if not picks:
        return []
    df = pd.DataFrame(picks)
    df = df[(df["status"] != "OUT") & (df["risk"] != "ALTO") & (df["tier"].isin(["ÉLITE", "SÓLIDO"]))]
    df = df[df["line_source"] == "mercado"]  # solo líneas reales: lo estimado nunca se califica
    if df.empty:
        return []
    if "rank_score" not in df.columns:
        df["rank_score"] = df["conf"]
    df = df.sort_values(["rank_score", "conf"], ascending=False)
    df = df.drop_duplicates(["player_id", "market"])
    return (df.head(n) if n else df).to_dict("records")


def select_parlay_low(parlay_picks: list[dict] | None, n: int = 25) -> list[dict]:
    """Top líneas bajas (1.30+) recomendadas para seguimiento independiente."""
    if not parlay_picks:
        return []
    df = pd.DataFrame(parlay_picks)
    df = df[(df["status"] != "OUT") & (df["risk"] != "ALTO")]
    if "parlay_score" not in df.columns:
        return []
    if "tier" in df.columns:
        df = df[df["tier"].isin(["ÉLITE", "SÓLIDO"])]
    else:
        df = df[(df["parlay_score"] >= 65.0) & (df["p_model"] >= 72.0)]
    # Cuando hay alternas reales en la jornada, solo guarda líneas reales de casas
    if "is_real_alt" in df.columns and df["is_real_alt"].fillna(False).astype(bool).any():
        df = df[df["is_real_alt"].fillna(False).astype(bool)]
    elif "is_real_alt" in df.columns and "parent_line_source" in df.columns:
        df = df[df["is_real_alt"].fillna(False).astype(bool) | (df["parent_line_source"] == "mercado")]
    elif "line_source" in df.columns:
        df = df[df["line_source"] == "mercado"]
    if df.empty:
        return []
    df = df.sort_values(["p_model", "parlay_score"], ascending=False)
    df = df.drop_duplicates(["player_id", "market"])
    return df.head(n).to_dict("records")


def _row_from_pick(date_iso: str, p: dict, mode: str, started: set, now: str) -> dict:
    pid_str = str(p["id"])
    if mode == "parlay_baja" and not pid_str.endswith("-baja"):
        pid_str = f"{pid_str}-baja"
    line_src = p.get("line_source") or ("mercado" if p.get("is_real_alt") else "estimada")
    return {
        "date": date_iso,
        "rank": 0,
        "pick_id": pid_str,
        "player_id": p["player_id"],
        "player": p["player"],
        "team": p["team"],
        "opp": p["opp"],
        "market": p["market"],
        "market_label": p["market_label"],
        "side": p["side"],
        "line": p["line"],
        "line_source": line_src,
        "odds_dec": p["odds_dec"],
        "book": p.get("book"),
        "p_model": p["p_model"],
        "conf": p.get("conf", p.get("parlay_score", 0.0)),
        "tier": p.get("tier", "SÓLIDO"),
        "risk": p["risk"],
        "score": p.get("parlay_score", p.get("rank_score", p.get("conf", 0.0))) if mode == "parlay_baja" else p.get("rank_score", p.get("conf", 0.0)),
        "risks": json.dumps(
            [r["label"] for r in p.get("risks", [])[:3]] if p.get("risks") else ([p["top_risk"]] if p.get("top_risk") else []),
            ensure_ascii=False,
        ),
        "consistent": int(bool(p.get("consistent", mode == "parlay_baja"))),
        "start_utc": p.get("start_utc"),
        "inflated": int(bool(p.get("inflated", False))),
        "floor_pick": int(bool(p.get("floor_pick", mode == "parlay_baja"))),
        "mode": mode,
        "parlay_score": p.get("parlay_score"),
        "created_at": now,
        "late": int(p["team"] in started),
        "frozen": int(p["team"] in started),
        "result": None,
        "actual": None,
        "graded_at": None,
    }


def snapshot(date_iso: str, picks: list[dict], parlay_picks: list[dict] | None = None) -> None:
    """Guarda los picks recomendados del día (Derechas + Líneas bajas) congelando al inicio."""
    started = storage.started_teams(date_iso)
    existing = storage.query("SELECT * FROM top_log WHERE date = ?", (date_iso,))
    if not existing.empty:
        if "mode" not in existing.columns:
            existing["mode"] = "derecha"
        existing["mode"] = existing["mode"].fillna("derecha")
        frozen = existing[existing["team"].isin(started)]
    else:
        frozen = existing
    frozen_keys = (set(zip(frozen["team"], frozen["mode"])) | set(zip(frozen["opp"], frozen["mode"]))) if not frozen.empty else set()

    rows = frozen.to_dict("records") if not frozen.empty else []
    now = iso_now()

    for p in select_top(picks):
        if (p["team"], "derecha") not in frozen_keys:
            rows.append(_row_from_pick(date_iso, p, "derecha", started, now))

    for p in select_parlay_low(parlay_picks):
        if (p["team"], "parlay_baja") not in frozen_keys:
            rows.append(_row_from_pick(date_iso, p, "parlay_baja", started, now))

    storage.execute("DELETE FROM top_log WHERE date = ?", (date_iso,))
    if not rows:
        return
    df = pd.DataFrame(rows)
    if "mode" not in df.columns:
        df["mode"] = "derecha"
    df["mode"] = df["mode"].fillna("derecha")
    if "score" not in df.columns:
        df["score"] = df["conf"]
    df["score"] = df["score"].fillna(df["conf"])

    ranked_parts = []
    for _, grp in df.groupby("mode", sort=False):
        grp = grp.sort_values("score", ascending=False).copy()
        grp["rank"] = range(1, len(grp) + 1)
        ranked_parts.append(grp)
    out_df = pd.concat(ranked_parts, ignore_index=True)
    storage.upsert_df("top_log", out_df)


# ------------------------------------------------------------------ estado en vivo
def _box(ev: dict, d: date) -> pd.DataFrame:
    eid = ev["id"]
    final = ev["state"] == "post"
    data = cached_json(
        f"espn_live_{eid}_{'f' if final else 'l'}",
        lambda: http_get(SUMMARY, params={"event": eid}, retries=1),
        None if final else 45,
    )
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
        return "WIN"
    if not over and actual > line:
        return "LOSS"
    return "LIVE"


def _counts_for(items: list[dict]) -> dict:
    st = [x.get("result") or ("LIVE_" + x["live_result"] if x.get("live_result") else x["state"]) for x in items]
    return {
        "ganados": sum(s in ("WIN", "LIVE_WIN") for s in st),
        "perdidos": sum(s in ("LOSS", "LIVE_LOSS") for s in st),
        "en_juego": sum(s == "LIVE_LIVE" or s == "in" for s in st),
        "pendientes": sum(s == "pre" for s in st),
        "empates": sum(s in ("PUSH", "VOID") for s in st),
    }


def day_status(date_iso: str, mode: str | None = None) -> dict:
    rows = storage.query("SELECT * FROM top_log WHERE date = ? ORDER BY mode, rank", (date_iso,))
    empty_counts = {"ganados": 0, "perdidos": 0, "en_juego": 0, "pendientes": 0, "empates": 0}
    if rows.empty:
        return {"date": date_iso, "rows": [], "counts": empty_counts,
                "counts_by_mode": {"derecha": dict(empty_counts), "parlay_baja": dict(empty_counts)}}
    if "mode" not in rows.columns:
        rows["mode"] = "derecha"
    rows["mode"] = rows["mode"].fillna("derecha")

    d = date.fromisoformat(date_iso)
    pending = rows["result"].isna().any()
    games, boxes, errors = {}, {}, []
    saved = None
    sgo_pg = None
    finished_sgo_teams: set = set()
    if pending and d >= today_local():
        if not is_host_paused("site.api.espn.com"):
            try:
                games = _games(d)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"marcador ESPN: {exc}")
        if not games and d == today_local() and key("SGO_API_KEY") and storage.started_teams(date_iso):
            try:
                sgo_evs = cached_json(f"sgo_live_res_{date_iso}", lambda: op.fetch_sgo_results(d, d), 900)
                sgo_rows = []
                for ev in sgo_evs or []:
                    finished_sgo_teams |= {ev.get("home"), ev.get("away")}
                    for pl in ev.get("players") or []:
                        pts, reb, ast = float(pl.get("pts", 0)), float(pl.get("reb", 0)), float(pl.get("ast", 0))
                        sgo_rows.append({
                            "norm": norm_name(pl.get("name", "")),
                            "team": pl.get("team"),
                            "pts": pts, "reb": reb, "ast": ast, "fg3m": float(pl.get("fg3m", 0)),
                            "pra": pts + reb + ast, "pr": pts + reb, "pa": pts + ast, "ra": reb + ast,
                        })
                sgo_pg = pd.DataFrame(sgo_rows) if sgo_rows else pd.DataFrame()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"resultados SGO: {exc}")
    all_out, updates = [], []
    for r in rows.to_dict("records"):
        for k in ("result", "actual", "parlay_score"):
            if k in r and isinstance(r[k], float) and np.isnan(r[k]):
                r[k] = None
        r["mode"] = r.get("mode") or "derecha"
        r["risks"] = json.loads(r["risks"] or "[]")
        r["state"], r["detail"] = ("final", "") if r["result"] else ("pre", "")
        if r["result"] is None:
            if d < today_local():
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
                    r["result"], r["state"] = "VOID", "final"
            if r["result"] is None and r["team"] in finished_sgo_teams and sgo_pg is not None:
                me_s = sgo_pg[sgo_pg["norm"] == norm_name(r["player"])] if not sgo_pg.empty else sgo_pg
                if not me_s.empty:
                    r["actual"] = float(me_s.iloc[0][STAT[r["market"]]])
                    r["result"] = _decide(r["side"], r["line"], r["actual"], True)
                    r["state"] = "final"
                else:
                    r["result"], r["state"] = "VOID", "final"
            if r["result"] is None:
                if not games and d < today_local() and not is_host_paused("site.api.espn.com"):
                    try:
                        games = _games(d)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"marcador ESPN: {exc}")
                g = games.get(r["team"])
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
        all_out.append(r)
    if updates:
        with storage.connect() as con:
            con.executemany(
                "UPDATE top_log SET result = ?, actual = ?, graded_at = ? WHERE date = ? AND pick_id = ?",
                updates,
            )

    counts_by_mode = {m: _counts_for([x for x in all_out if x["mode"] == m]) for m in MODES}
    filtered = [x for x in all_out if x["mode"] == mode] if mode in MODES else all_out
    return {
        "date": date_iso,
        "mode": mode or "all",
        "rows": filtered,
        "counts": _counts_for(filtered),
        "counts_by_mode": counts_by_mode,
        "errors": errors,
        "late": bool(rows["late"].max()),
        "frozen": bool(rows["frozen"].max()),
    }


def grade_past() -> int:
    pend = storage.query(
        "SELECT DISTINCT date FROM top_log WHERE result IS NULL AND date < ?",
        (today_local().isoformat(),),
    )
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
    return {
        "n": len(g),
        "wins": w,
        "losses": l_,
        "hit": round(100 * w / (w + l_), 1) if w + l_ else None,
        "expected": round(float(g.p_model.mean()), 1) if len(g) else None,
        "profit": round(profit, 2),
    }


def history(days: int = 30, mode: str | None = None) -> dict:
    since = (today_local() - timedelta(days=days)).isoformat()
    df_all = storage.query("SELECT * FROM top_log WHERE date >= ? ORDER BY date DESC, rank", (since,))
    if not df_all.empty:
        if "mode" not in df_all.columns:
            df_all["mode"] = "derecha"
        df_all["mode"] = df_all["mode"].fillna("derecha")

    by_mode: dict[str, dict | None] = {}
    pending_by_mode: dict[str, int] = {}
    for m in MODES:
        if df_all.empty:
            by_mode[m] = None
            pending_by_mode[m] = 0
        else:
            sub_m = df_all[df_all["mode"] == m]
            gm = sub_m[sub_m["result"].isin(["WIN", "LOSS", "PUSH"])]
            by_mode[m] = _agg(gm) if not gm.empty else None
            pending_by_mode[m] = int(sub_m["result"].isna().sum())

    df = df_all[df_all["mode"] == mode] if (not df_all.empty and mode in MODES) else df_all
    g = df[df["result"].isin(["WIN", "LOSS", "PUSH"])] if not df.empty else df
    out = {
        "days": days,
        "mode": mode or "all",
        "overall": _agg(g) if not g.empty else None,
        "by_mode": by_mode,
        "pending_by_mode": pending_by_mode,
        "by": {},
        "daily": [],
    }
    for d, x in (df.groupby("date", sort=False) if not df.empty else []):
        out["daily"].append({
            "date": d,
            **_agg(x[x["result"].isin(["WIN", "LOSS", "PUSH"])]),
            "pending": int(x["result"].isna().sum()),
        })
    if g.empty:
        return out
    g = g.assign(
        rank_group=pd.cut(g["rank"], [0, 3, 6, 1000], labels=["Top 1-3", "4-6", "7 en adelante"]).astype(str),
        consistent=g["consistent"].map({1: "Consistentes", 0: "No consistentes"}),
        inflated=g["inflated"].fillna(0).map({1: "Con línea inflada", 0: "Línea normal"}),
        floor_pick=g["floor_pick"].fillna(0).map({1: "Picks de piso", 0: "Otros"}),
        side=g["side"].map({"OVER": "Más de", "UNDER": "Menos de"}),
        mode_label=g["mode"].map(MODE_LABELS).fillna("Derechas"),
    )
    breakdowns = [
        ("tier", "Nivel"),
        ("risk", "Riesgo"),
        ("rank_group", "Posición en la lista"),
        ("consistent", "Consistencia"),
        ("floor_pick", "Pick de piso"),
        ("inflated", "Línea inflada"),
        ("side", "Tipo"),
        ("market_label", "Estadística"),
    ]
    if mode not in MODES:
        breakdowns.insert(0, ("mode_label", "Modo"))
    for col, label in breakdowns:
        items = [{"key": str(k), **_agg(x)} for k, x in g.groupby(col)]
        if col == "rank_group":
            order = {"Top 1-3": 0, "4-6": 1, "7 en adelante": 2}
            items.sort(key=lambda it: order.get(it["key"], 9))
        out["by"][label] = items
    return out
