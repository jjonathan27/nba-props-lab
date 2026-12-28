"""API local (FastAPI). Sirve los datos del análisis y la interfaz compilada."""
from __future__ import annotations

import json
import threading
import traceback
from datetime import datetime, timedelta

import pandas as pd
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ingest, journal, storage, tracker
from .common import TZ, iso_now, norm_name, parse_date, today_local
from .config import DB_PATH, ESPN_PROPS_ENABLED, MARKETS, STATIC_DIR, key, save_keys
from .model import dist
from .model.engine import build_day, calibrate_estimator
from .sources import espn
from .sources import odds_providers as op

app = FastAPI(title="NBA Props Lab", version="1.0")
app.add_middleware(GZipMiddleware, minimum_size=2000)
storage.init_db()

_state = {"version": 0, "cache": {}, "json_cache": {}, "history_job": None, "lines_job": None}
_lock = threading.Lock()
_calc_lock = threading.Lock()


def _clean(o):
    """Convierte NaN/numpy a tipos JSON válidos."""
    import math

    import numpy as np
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else f
    return o


def _bump():
    with _lock:
        _state["version"] += 1
        _state["cache"].clear()
        _state["json_cache"].clear()


def _stale(meta_key: str, hours: float) -> bool:
    v = storage.get_meta(meta_key)
    if not v:
        return True
    try:
        return datetime.fromisoformat(v) < datetime.now(TZ) - timedelta(hours=hours)
    except ValueError:
        return True


def _history_job():
    _state["history_job"] = {"running": True, "started": iso_now()}
    try:
        res = ingest.update_history()
        _state["history_job"] = {"running": False, "finished": iso_now(), "result": res}
    except Exception as exc:  # noqa: BLE001
        _state["history_job"] = {"running": False, "finished": iso_now(), "error": str(exc)}
    _bump()


def _lines_job(D, force=False):
    _state["lines_job"] = {"running": True, "date": D.isoformat(), "started": iso_now()}
    try:
        res = ingest.auto_real_lines(D, force)
        _state["lines_job"] = {"running": False, "date": D.isoformat(), "result": res}
    except Exception as exc:  # noqa: BLE001
        _state["lines_job"] = {"running": False, "date": D.isoformat(), "error": str(exc)}
    _bump()


def _maybe_auto_lines(D):
    """Líneas reales gratuitas en segundo plano cuando toca (ver ingest.lines_due)."""
    if "demo" in DB_PATH.name or D < today_local():
        return
    job = _state["lines_job"]
    if job and job.get("running"):
        return
    due = ingest.lines_due(D)
    if (due["espn"] or due["sgo"]) and _pending_games(D):
        threading.Thread(target=_lines_job, args=(D,), daemon=True).start()


def _pending_games(D) -> bool:
    """¿Queda algún partido de la fecha que todavía no empieza?"""
    sched = storage.query("SELECT home, away FROM schedule WHERE game_date = ?", (D.isoformat(),))
    if sched.empty:
        return False
    started = storage.started_teams(D.isoformat())
    return any(h not in started for h in sched["home"])


def _compute_day_bytes(D) -> bytes:
    """Arma la jornada (con caché en bytes JSON) y guarda la foto de los picks del día."""
    iso = D.isoformat()
    with _calc_lock:
        ck = (iso, _state["version"])
        raw = _state["json_cache"].get(ck)
        if raw is not None:
            return raw
        result = _clean(build_day(D))
        raw = json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        _state["cache"][ck] = result
        _state["json_cache"][ck] = raw
        try:  # diario: guarda la foto de los picks antes de que empiecen los partidos
            journal.log_picks(iso, result["picks"], result.get("parlay_picks"))
            if D >= today_local():
                tracker.snapshot(iso, result["picks"], result.get("parlay_picks"))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        return raw


# ------------------------------------------------------------------ piloto automático
SCHED_EVERY_S = 600  # cada 10 minutos


def _missing_recent(D) -> int:
    """Partidos de los últimos 4 días ya jugados cuyo box score aún no está guardado."""
    return int(storage.query(
        "SELECT COUNT(*) AS n FROM schedule s WHERE s.game_date < ? AND s.game_date >= ? "
        "AND NOT EXISTS (SELECT 1 FROM team_games t WHERE t.game_date = s.game_date AND t.team = s.home)",
        (D.isoformat(), (D - timedelta(days=4)).isoformat()))["n"].iloc[0])


def _autopilot_tick() -> dict:
    """Todo lo que antes dependía de que abrieras la página o picaras un botón."""
    done = []
    now = datetime.now(TZ)
    D = today_local()
    # 1) historial (box scores de ayer): una vez al día después de las 5 a. m. o si tiene > 12 h
    last = storage.get_meta("history_updated")
    try:
        last_dt = datetime.fromisoformat(last) if last else None
    except ValueError:
        last_dt = None
    need_hist = (last_dt is None or last_dt < now - timedelta(hours=12)
                 or (last_dt.date() < D and now.hour >= 5)
                 or (last_dt < now - timedelta(minutes=30)
                     and storage.query("SELECT COUNT(*) AS n FROM team_games")["n"].iloc[0] == 0)  # falló: reintenta
                 or (last_dt < now - timedelta(minutes=60) and _missing_recent(D) > 0))  # faltan partidos recientes
    if need_hist and not (_state["history_job"] or {}).get("running"):
        _history_job()
        done.append("historial")
    # 2) resultados: califica días anteriores y los picks en vivo de hoy
    try:
        n = tracker.grade_past()
        journal.grade()
        if n:
            done.append(f"{n} resultados de días anteriores")
        if storage.started_teams(D.isoformat()):
            tracker.day_status(D.isoformat())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    try:  # partidos agregados tarde (Copa NBA) o agenda incompleta
        before = _pending_games(D)
        ingest.refresh_schedule_near()
        if _pending_games(D) and not before:
            _bump()
            done.append("agenda")
    except Exception as exc:  # noqa: BLE001
        print(f"[automático] agenda de hoy: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
    if not _pending_games(D):  # hoy ya no queda nada: trabaja la jornada de mañana
        D = D + timedelta(days=1)
        if not _pending_games(D):
            return {"at": iso_now(), "done": done}
    # 3) lesionados oficiales + spread/total: cada 30 min
    if ingest._age_min((storage.get_meta(f"day_refreshed_{D.isoformat()}") or {}).get("at")) >= 30:
        ingest.refresh_day(D)
        _bump()
        done.append("lesionados")
    # 4) líneas reales gratis (ESPN cada hora, SportsGameOdds cada 2 h o 45 min si aún no hay)
    due = ingest.lines_due(D)
    if due["sgo"] and now.hour < 8:  # antes de las 8 a. m. casi nunca hay props: no gasta cuota
        due["sgo"] = False
    if (due["espn"] or due["sgo"]) and not (_state["lines_job"] or {}).get("running"):
        _lines_job(D)
        done.append("líneas")
    # 5) recalcula y guarda la foto de los picks (aunque no tengas la página abierta)
    _compute_day_bytes(D)
    return {"at": iso_now(), "done": done}


def _autopilot_loop():
    import time
    time.sleep(15)
    while True:
        try:
            res = _autopilot_tick()
            storage.set_meta("autopilot", res)
            if res["done"]:
                print(f"[automático] {', '.join(res['done'])}", flush=True)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            storage.set_meta("autopilot", {"at": iso_now(), "error": str(exc)})
        time.sleep(SCHED_EVERY_S)


@app.on_event("startup")
def _startup():
    try:  # bases viejas: quita líneas en vivo y recupera la línea previa al partido
        fixed = storage.repair_live_lines()
        if not storage.get_meta("v4_tracker_reset"):
            storage.execute("DELETE FROM top_log WHERE date >= ?", (today_local().isoformat(),))
            storage.set_meta("v4_tracker_reset", True)
        if fixed:
            print(f"[líneas] {fixed} líneas en vivo corregidas", flush=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    if "demo" not in DB_PATH.name:  # la demo no descarga nada
        threading.Thread(target=_autopilot_loop, daemon=True).start()


# ------------------------------------------------------------------ estado
@app.get("/api/status")
def status():
    return {
        "today": today_local().isoformat(), "now": iso_now(),
        "history_updated": storage.get_meta("history_updated"),
        "schedule_updated": storage.get_meta("schedule_updated"),
        "history_job": {**(_state["history_job"] or {}), "progress": ingest.PROGRESS["msg"]} if _state["history_job"] else None,
        "keys": {"sgo": bool(key("SGO_API_KEY")), "oddsapi": bool(key("ODDS_API_KEY")), "espn_props": ESPN_PROPS_ENABLED},
        "lines_job": _state["lines_job"],
        "odds_api_remaining": storage.get_meta("odds_api_remaining"),
        "sgo_last_objects": storage.get_meta("sgo_last_objects"),
        "markets": MARKETS,
        "autopilot": storage.get_meta("autopilot"),
        "lines_today": int(storage.query("SELECT COUNT(*) AS n FROM prop_lines WHERE date = ?",
                                         (today_local().isoformat(),))["n"].iloc[0]),
        "demo": "demo" in DB_PATH.name,
        "history_last": storage.query("SELECT MAX(game_date) AS m FROM team_games")["m"].iloc[0],
    }


@app.post("/api/history/update")
def history_update():
    if _state["history_job"] and _state["history_job"].get("running"):
        return {"started": False, "message": "Ya hay una actualización en curso"}
    threading.Thread(target=_history_job, daemon=True).start()
    return {"started": True}


@app.post("/api/day/refresh")
def day_refresh(date: str = Query(None)):
    D = parse_date(date)
    res = ingest.refresh_day(D)
    _bump()
    return res


@app.get("/api/day")
def day(date: str = Query(None)):
    D = parse_date(date)
    iso = D.isoformat()
    last = (storage.get_meta(f"day_refreshed_{iso}") or {}).get("at")
    try:
        stale = not last or datetime.fromisoformat(last) < datetime.now(TZ) - timedelta(minutes=30)
    except ValueError:
        stale = True
    if ("demo" not in DB_PATH.name and today_local() <= D <= today_local() + timedelta(days=1)
            and storage.query("SELECT COUNT(*) AS n FROM schedule WHERE game_date = ?", (iso,))["n"].iloc[0] == 0):
        try:  # sin partidos guardados para hoy/mañana: revisa ESPN antes de decir "no hay partidos"
            if ingest.refresh_schedule_near():
                _bump()
        except Exception as exc:  # noqa: BLE001
            print(f"[agenda] {type(exc).__name__}: {str(exc)[:160]}", flush=True)
    if D >= today_local() and stale:  # lesionados y Vegas: cada 30 min como máximo
        try:
            ingest.refresh_day(D)  # gratis: ESPN + PDF oficial; nunca APIs de créditos
            _bump()
        except Exception:  # noqa: BLE001
            pass
    _maybe_auto_lines(D)
    try:
        raw = _compute_day_bytes(D)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(500, f"Error construyendo la jornada: {exc}") from exc
    return Response(content=raw, media_type="application/json")


@app.get("/api/diag")
def diag():
    """Prueba rápida de conexión a cada fuente (para soporte)."""
    from .common import http_get
    tests = {
        "espn_agenda_hoy": ("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
                            {"dates": today_local().strftime("%Y%m%d")}),
        "nba_lesionados": ("https://ak-static.cms.nba.com/referee/injury/", None),
        "sportsgameodds": ("https://api.sportsgameodds.com/v2/", None),
    }
    out = {}
    for name, (url, params) in tests.items():
        try:
            r = http_get(url, params=params, as_json=False, timeout=12, retries=0)
            out[name] = f"ok ({r.status_code})"
            if name == "espn_agenda_hoy":
                out[name] += f" · {len(r.json().get('events', []))} partidos hoy"
        except Exception as exc:  # noqa: BLE001
            out[name] = f"{type(exc).__name__}: {str(exc)[:200]}"
    out["agenda_guardada_hoy"] = int(storage.query("SELECT COUNT(*) AS n FROM schedule WHERE game_date = ?",
                                                   (today_local().isoformat(),))["n"].iloc[0])
    return out


# ------------------------------------------------------------------ líneas
@app.get("/api/lines")
def lines(date: str = Query(None)):
    D = parse_date(date)
    df = storage.query("SELECT * FROM prop_lines WHERE date = ?", (D.isoformat(),))
    summary = (df.groupby(["source", "market"]).size().reset_index(name="n").to_dict("records")
               if not df.empty else [])
    return {"date": D.isoformat(), "count": len(df), "summary": summary,
            "fetched": sorted(df["fetched_at"].unique().tolist())[-5:] if not df.empty else []}


@app.get("/api/lines/plan")
def lines_plan(date: str = Query(None), source: str = Query("sgo"), markets: str = Query(""),
               games: str = Query("")):
    """Costo estimado ANTES de descargar (no consume créditos)."""
    D = parse_date(date)
    mk = [m for m in markets.split(",") if m in MARKETS] or MARKETS
    gs = [tuple(g.split("@")[::-1]) for g in games.split(",") if "@" in g]  # "AWAY@HOME" -> (home, away)
    sched = storage.query("SELECT home, away FROM schedule WHERE game_date = ?", (D.isoformat(),))
    n_games = len(gs) if gs else len(sched)
    if source == "oddsapi":
        if not key("ODDS_API_KEY"):
            return {"ok": False, "message": "Configura ODDS_API_KEY en .env"}
        try:
            events = op.odds_api_events(D)  # endpoint gratuito
            if gs:
                events = [e for e in events if (e["home"], e["away"]) in set(gs)]
            n_games = len(events)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"No se pudo listar eventos: {exc}"}
        cost = op.odds_api_cost(n_games, mk)
        return {"ok": True, "source": source, "games": n_games, "markets": mk, "cost": cost,
                "unit": "créditos", "remaining": storage.get_meta("odds_api_remaining"),
                "note": "Costo = partidos × mercados × regiones (1 región: us). Máximo posible."}
    if source == "sgo":
        if not key("SGO_API_KEY"):
            return {"ok": False, "message": "Configura SGO_API_KEY en .env"}
        return {"ok": True, "source": source, "games": n_games, "markets": mk, "cost": n_games,
                "unit": "objetos (de 2,500/mes en el plan gratis)",
                "note": "Cada partido = 1 objeto e incluye todos sus mercados."}
    if source == "espn":
        return {"ok": True, "source": source, "games": n_games, "markets": mk, "cost": 0,
                "unit": "gratis (experimental)", "note": "Lee propBets de ESPN/DraftKings sin llave."}
    raise HTTPException(400, "Fuente desconocida")


@app.post("/api/lines/fetch")
def lines_fetch(payload: dict = Body(...)):
    D = parse_date(payload.get("date"))
    source = payload.get("source", "sgo")
    mk = [m for m in payload.get("markets", []) if m in MARKETS] or MARKETS
    games = [tuple(g) for g in payload.get("games", [])] or None  # [[home, away], ...]
    try:
        if source == "sgo":
            df = op.fetch_sgo(D, mk, games)
        elif source == "oddsapi":
            df = op.fetch_odds_api(D, mk, games)
        elif source == "espn":
            df = espn.fetch_props(D)
            if not df.empty:
                df = df[df["market"].isin(mk)]
                if games:
                    df = df[[(h, a) in set(games) for h, a in zip(df["home"], df["away"])]]
        else:
            raise HTTPException(400, "Fuente desconocida")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Error al descargar de {source}: {exc}") from exc
    n = storage.save_prop_lines(df) if df is not None and not df.empty else 0
    _bump()
    return {"saved": n, "source": source, "remaining": storage.get_meta("odds_api_remaining")}


def _line(v) -> float:
    """'2+' o '12.0+' (formato Draftea/PrizePicks: 'X o más') equivale a 'más de X-0.5'."""
    t = str(v).strip()
    return float(t.rstrip("+")) - 0.5 if t.endswith("+") else float(t)


@app.post("/api/lines/manual")
def lines_manual(payload: dict = Body(...)):
    """Captura manual (p. ej. tu casa mexicana). Momios americanos o decimales."""
    D = parse_date(payload.get("date"))
    fmt = payload.get("format", "american")
    rows = []
    for r in payload.get("rows", []):
        market = str(r.get("market", "")).upper()
        if market not in MARKETS or not r.get("player"):
            continue

        def conv(v):
            if v in (None, "", "-"):
                return None
            v = float(v)
            return round(dist.american_to_decimal(v), 4) if fmt == "american" else v

        rows.append({"date": D.isoformat(), "home": r.get("home"), "away": r.get("away"),
                     "player_name": r["player"], "player_norm": norm_name(r["player"]), "market": market,
                     "line": _line(r["line"]), "over_dec": conv(r.get("over")), "under_dec": conv(r.get("under")),
                     "book": r.get("book") or "manual", "source": "manual", "fetched_at": iso_now()})
    n = storage.save_prop_lines(pd.DataFrame(rows)) if rows else 0
    _bump()
    return {"saved": n}


@app.delete("/api/lines")
def lines_delete(date: str = Query(None), source: str = Query(None)):
    D = parse_date(date)
    if source:
        storage.execute("DELETE FROM prop_lines WHERE date = ? AND source = ?", (D.isoformat(), source))
    else:
        storage.execute("DELETE FROM prop_lines WHERE date = ?", (D.isoformat(),))
    _bump()
    return {"ok": True}


@app.post("/api/lines/auto")
def lines_auto(date: str = Query(None)):
    """Fuerza la descarga gratuita (ESPN + SGO) para la fecha."""
    D = parse_date(date)
    if _state["lines_job"] and _state["lines_job"].get("running"):
        return {"started": False}
    threading.Thread(target=_lines_job, args=(D, True), daemon=True).start()
    return {"started": True}


@app.post("/api/settings/keys")
def settings_keys(payload: dict = Body(...)):
    """Guarda llaves en .env desde la interfaz (funciona igual en Windows, Mac y Linux)."""
    save_keys({k: v for k, v in payload.items() if v not in (None, "")})
    return {"sgo": bool(key("SGO_API_KEY")), "oddsapi": bool(key("ODDS_API_KEY"))}


@app.get("/api/tracker")
def tracker_day(date: str = Query(None), mode: str = Query("all"), scope: str = Query("top")):
    """Picks guardados del día (Derechas y/o Líneas bajas 1.30+) con su estado en vivo."""
    m = None if mode == "all" else mode
    return JSONResponse(_clean(tracker.day_status(parse_date(date).isoformat(), mode=m, scope=scope)))


@app.get("/api/tracker/history")
def tracker_history(days: int = Query(30), mode: str = Query("all"), scope: str = Query("top")):
    try:
        tracker.grade_past()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    m = None if mode == "all" else mode
    return JSONResponse(_clean(tracker.history(days, mode=m, scope=scope)))


@app.get("/api/journal")
def journal_summary(days: int = Query(30)):
    try:
        journal.grade()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    return JSONResponse(_clean(journal.summary(days)))


@app.post("/api/calibrate")
def calibrate():
    res = calibrate_estimator()
    _bump()
    return res


# ------------------------------------------------------------------ interfaz
if (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/")
    def index():  # sin caché: al actualizar la app se ve la versión nueva sin Ctrl+F5
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
