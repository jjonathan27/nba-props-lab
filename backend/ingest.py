"""Orquestación de la ingesta: historial, agenda, líneas de partido y lesionados."""
from __future__ import annotations

import time
import hashlib
from datetime import date

import pandas as pd

from . import storage
from datetime import datetime, timedelta

from .common import TZ, SourceBlocked, is_host_paused, iso_now, norm_name, previous_season, season_for, today_local
from .config import ESPN_PROPS_ENABLED, MARKETS, PARAMS, key
from .sources import espn, espn_history, injury_pdf, nba, referees
from .sources import odds_providers as op


PROGRESS = {"msg": ""}


def log(msg: str) -> None:
    PROGRESS["msg"] = msg
    print(f"[historial] {msg}", flush=True)


def update_schedule() -> int:
    sched = nba.fetch_schedule()
    storage.upsert_df("schedule", sched)
    storage.set_meta("schedule_updated", iso_now())
    return len(sched)


def _fill_from_cdn(season: str, limit: int = 400) -> int:
    """Completa con box scores de cdn.nba.com los partidos terminados que falten."""
    sched = storage.query(
        "SELECT game_id, game_date FROM schedule WHERE season = ? AND game_date < ? "
        "AND game_id NOT IN (SELECT DISTINCT game_id FROM team_games)",
        (season, today_local().isoformat()))
    n, total = 0, min(limit, len(sched))
    log(f"Descargando {total} box scores de cdn.nba.com…")
    for gid, gdate in sched.itertuples(index=False):
        if n >= limit:
            break
        if n % 20 == 0:
            log(f"Box scores {n}/{total}")
        try:
            p, t = nba.fetch_boxscore(gid, gdate, season)
        except Exception:  # noqa: BLE001
            continue
        storage.upsert_df("player_games", p)
        storage.upsert_df("team_games", t)
        n += 1
        time.sleep(0.25)
    return n


def refresh_schedule_near() -> int:
    """Agenda de hoy y mañana: ESPN (cada 20 min); si ESPN no responde, SportsGameOdds (cada hora)."""
    if storage.get_meta("history_source") == "nba":
        return 0  # con stats.nba.com la agenda viene completa de cdn.nba.com
    D = today_local()
    if is_host_paused("site.api.espn.com") and key("SGO_API_KEY"):
        n = 0
        for d in (D, D + timedelta(days=1)):
            try:
                n += _schedule_from_sgo(d, SourceBlocked("site.api.espn.com en pausa temporal"))
            except Exception:  # noqa: BLE001
                pass
        return n
    try:
        df = espn_history.refresh_near(D)
    except Exception as exc:  # noqa: BLE001
        n = 0
        for d in (D, D + timedelta(days=1)):
            try:
                n += _schedule_from_sgo(d, exc)
            except Exception:  # noqa: BLE001
                pass
        if not n and not storage.query("SELECT 1 FROM schedule WHERE game_date IN (?, ?) LIMIT 1",
                                       (D.isoformat(), (D + timedelta(days=1)).isoformat())).shape[0]:
            raise exc
        return n
    if not df.empty:
        storage.upsert_df("schedule", df)
        for d in df["game_date"].unique():  # quita los partidos de respaldo ya cubiertos por ESPN
            storage.execute("DELETE FROM schedule WHERE game_id LIKE 'S%' AND game_date = ?", (d,))
    return len(df)


def _schedule_from_sgo(D, why) -> int:
    from .common import season_for
    st = storage.get_meta(f"sgo_schedule_state_{D.isoformat()}") or {}
    if not key("SGO_API_KEY") or (st.get("date") == D.isoformat() and _age_min(st.get("at")) < 60):
        raise why
    log(f"ESPN no responde ({str(why)[:90]}); agenda de hoy desde SportsGameOdds…")
    df = op.fetch_sgo_schedule(D)
    storage.set_meta(f"sgo_schedule_state_{D.isoformat()}", {"date": D.isoformat(), "at": iso_now(), "n": len(df)})
    if df.empty:
        return 0
    df["season"] = season_for(D)
    have = storage.query("SELECT home FROM schedule WHERE game_date = ?", (D.isoformat(),))
    df = df[~df["home"].isin(set(have["home"]))]
    if not df.empty:
        storage.upsert_df("schedule", df)
    return len(df)


def fill_from_sgo(max_days: int = 14) -> int:
    """Si ESPN no entregó partidos recientes, los completa con los resultados de SportsGameOdds.
    Solo pide los días que faltan, como máximo cada 2 horas."""
    if not key("SGO_API_KEY") or storage.get_meta("history_source") == "nba":
        return 0
    today = today_local()
    st = storage.get_meta("sgo_fill_state") or {}
    if _age_min(st.get("at")) < 120:
        return 0
    have = storage.query("SELECT DISTINCT game_date, team FROM team_games WHERE game_date >= ?",
                         ((today - timedelta(days=max_days)).isoformat(),))
    covered = set(zip(have["game_date"], have["team"]))
    sched = storage.query("SELECT game_date, home FROM schedule WHERE game_date < ? AND game_date >= ?",
                          (today.isoformat(), (today - timedelta(days=max_days)).isoformat()))
    missing = {d for d, h in zip(sched["game_date"], sched["home"]) if (d, h) not in covered}
    last = storage.query("SELECT MAX(game_date) AS m FROM team_games")["m"].iloc[0]
    if last:  # días sin nada guardado (ni agenda) entre el último partido y ayer
        d = date.fromisoformat(last) + timedelta(days=1)
        while d < today:
            if d >= today - timedelta(days=max_days) and not any(x[0] == d.isoformat() for x in covered):
                missing.add(d.isoformat())
            d += timedelta(days=1)
    if not missing:
        return 0
    start, end = date.fromisoformat(min(missing)), today - timedelta(days=1)
    log(f"Completando {len(missing)} días con resultados de SportsGameOdds ({start} a {end})…")
    try:
        events = op.fetch_sgo_results(start, end)
    except Exception as exc:  # noqa: BLE001
        storage.set_meta("sgo_fill_state", {"at": iso_now(), "error": str(exc)[:200]})
        log(f"⚠ SportsGameOdds: {type(exc).__name__}: {str(exc)[:160]}")
        return 0
    known = storage.query("SELECT player_id, player_name, team, game_date FROM player_games "
                          "WHERE season = ? ORDER BY game_date DESC", (season_for(today),))
    ids = {}
    for pid, name in zip(known["player_id"], known["player_name"]):
        ids.setdefault(norm_name(name), int(pid))
    P, T, S = [], [], []
    for ev in events:
        gd = espn_history._et_date(ev["starts"]) if ev.get("starts") else None
        if not gd or (gd, ev["home"]) in covered or not ev["players"]:
            continue
        gid, season = f"S{ev['id']}", season_for(date.fromisoformat(gd))
        for pl in ev["players"]:
            nn = norm_name(pl["name"])
            pid = ids.get(nn) or -(int(hashlib.sha1(nn.encode()).hexdigest()[:7], 16))
            opp = ev["away"] if pl["team"] == ev["home"] else ev["home"]
            P.append({"game_id": gid, "player_id": pid, "player_name": pl["name"], "team": pl["team"], "opp": opp,
                      "game_date": gd, "season": season, "home": int(pl["team"] == ev["home"]),
                      **{k: pl[k] for k in op.SGO_BOX}, "source": "sgo"})
        S.append({"game_id": gid, "game_date": gd, "season": season, "home": ev["home"], "away": ev["away"],
                  "status": 3, "status_text": "Final", "start_utc": ev["starts"]})
    if not P:
        storage.set_meta("sgo_fill_state", {"at": iso_now(), "n": 0})
        log("SportsGameOdds no trajo resultados nuevos")
        return 0
    p = pd.DataFrame(P)
    cols = ["min", "pts", "fga", "fg3m", "fta", "oreb", "dreb", "reb", "ast", "tov", "pf"]
    t = p.groupby(["game_id", "team", "opp", "game_date", "season", "home"], as_index=False)[cols].sum()
    t["min"] = t["min"].clip(lower=240)
    t["source"] = "sgo"
    storage.upsert_df("player_games", p)
    storage.upsert_df("team_games", t)
    sched_have = storage.query("SELECT game_date, home FROM schedule")
    sh = set(zip(sched_have["game_date"], sched_have["home"]))
    s_df = pd.DataFrame([r for r in S if (r["game_date"], r["home"]) not in sh])
    if not s_df.empty:
        storage.upsert_df("schedule", s_df)
    n = t["game_id"].nunique()
    storage.set_meta("sgo_fill_state", {"at": iso_now(), "n": int(n)})
    log(f"{n} partidos completados con SportsGameOdds")
    return int(n)


def _drop_sgo_duplicates() -> None:
    """Cuando ESPN ya entregó un partido, borra la copia de respaldo de SportsGameOdds."""
    for tbl in ("player_games", "team_games"):
        storage.execute(
            f"DELETE FROM {tbl} WHERE game_id LIKE 'S%' AND EXISTS (SELECT 1 FROM team_games e "
            f"WHERE e.game_id LIKE 'E%' AND e.game_date = {tbl}.game_date AND e.team = {tbl}.team)")


def update_history(include_previous: bool = True) -> dict:
    """Historial: stats.nba.com si responde; si la NBA bloquea tu conexión, ESPN completo.

    La fuente elegida se fija la primera vez (meta 'history_source') para no mezclar
    identificadores de dos proveedores en la misma base.
    """
    storage.init_db()
    out = {"source": None, "schedule_games": 0, "seasons": {}, "errors": []}
    current = season_for(today_local())
    prev = previous_season(current)
    source = storage.get_meta("history_source")
    if source is None:
        log("Probando stats.nba.com (8 s)…")
        source = "nba" if nba.probe_stats() else "espn"
        storage.set_meta("history_source", source)
    out["source"] = source
    log(f"Fuente de historial: {'NBA (stats.nba.com)' if source == 'nba' else 'ESPN'}")
    if source == "espn":
        _history_espn(current, prev, include_previous, out)
    else:
        _history_nba(current, prev, include_previous, out)
    try:  # respaldo: partidos recientes que ESPN no entregó
        _drop_sgo_duplicates()
        if source == "espn":
            fill_from_sgo()
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"respaldo SportsGameOdds: {exc}")
    storage.set_meta("history_updated", iso_now())
    storage.set_meta("schedule_updated", iso_now())
    try:
        from . import journal
        out["graded"] = journal.grade()  # califica los picks de días anteriores
        from . import tracker
        tracker.grade_past()
        log(f"Picks calificados: {out['graded']}")
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"diario de resultados: {exc}")
    log(f"Listo. Errores: {out['errors'] or 'ninguno'}")
    return out


def _history_espn(current: str, prev: str, include_previous: bool, out: dict) -> None:
    seasons = [current]
    if include_previous and not storage.get_meta(f"season_done_{prev}"):
        seasons.insert(0, prev)
    today = today_local()
    for season in seasons:
        saved_n = int(storage.query("SELECT COUNT(DISTINCT game_id) AS n FROM team_games WHERE season = ?", (season,))["n"].iloc[0])
        if season != current and saved_n >= 1200:
            storage.set_meta(f"season_done_{season}", True)
            continue
        since = None
        if season == current and saved_n >= 50:
            last_gd = storage.query("SELECT MAX(game_date) AS m FROM team_games WHERE season = ?", (season,))["m"].iloc[0]
            if last_gd:
                since = date.fromisoformat(last_gd) - timedelta(days=2)
        if is_host_paused("site.api.espn.com") and key("SGO_API_KEY"):
            log("ESPN en pausa temporal (403); completando historial reciente con SportsGameOdds…")
            continue
        log(f"Agenda {season} (ESPN)…")
        try:
            sched = espn_history.fetch_schedule(season, today, progress=log, since=since)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"agenda ESPN {season}: {exc}")
            continue
        storage.upsert_df("schedule", sched)
        out["schedule_games"] += len(sched)
        bad = getattr(espn_history.fetch_schedule, "errors", [])
        if bad and not (key("SGO_API_KEY") and all(isinstance(exc, SourceBlocked) for _, exc in bad)):
            out["errors"].append(f"agenda {season}: {len(bad)} días sin descargar "
                                 f"({type(bad[0][1]).__name__}: {str(bad[0][1])[:120]})")
        have = set(storage.query("SELECT DISTINCT game_id FROM team_games")["game_id"])
        todo = sched[(sched["status"] == 3) & (sched["game_date"] < today.isoformat())
                     & (~sched["game_id"].isin(have))] if not sched.empty else sched
        log(f"{season}: {len(todo)} box scores por descargar (solo la primera vez)")
        p, t, pos, ok, err = espn_history.fetch_boxscores(todo, progress=log)
        storage.upsert_df("player_games", p)
        storage.upsert_df("team_games", t)
        storage.upsert_df("players", pos)
        out["seasons"][season] = {"via": "espn", "games": ok, "errors": err}
        if err:
            out["errors"].append(f"{err} box scores de {season} fallaron (se reintentan la próxima vez)")
        if season != current and (saved_n + ok) > 500 and len(todo) == ok and err == 0:
            storage.set_meta(f"season_done_{season}", True)


def _history_nba(current: str, prev: str, include_previous: bool, out: dict) -> None:
    log("Descargando agenda (cdn.nba.com)…")
    try:
        out["schedule_games"] = update_schedule()
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"agenda cdn.nba.com: {exc}")
    seasons = [current]
    if include_previous and not storage.get_meta(f"season_done_{prev}"):
        seasons.insert(0, prev)
    for season in seasons:
        info = {"via": None, "player_rows": 0, "cdn_games": 0}
        log(f"Temporada {season}: stats.nba.com…")
        try:
            p, t = nba.fetch_season_logs(season)
            info["player_rows"] = storage.upsert_df("player_games", p)
            storage.upsert_df("team_games", t)
            info["via"] = "stats.nba.com"
            if season != current and len(p):
                storage.set_meta(f"season_done_{season}", True)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"stats.nba.com {season}: {exc}")
        if season == current:
            info["cdn_games"] = _fill_from_cdn(season)
        out["seasons"][season] = info
    try:
        storage.upsert_df("players", nba.fetch_player_index(current))
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"posiciones: {exc}")


def refresh_day(d: date) -> dict:
    """Spread/Total y lesionados de la jornada (fuentes gratuitas, sin créditos)."""
    storage.init_db()
    out = {"date": d.isoformat(), "game_lines": 0, "injuries": 0, "referees": 0, "injury_source": None, "errors": []}
    started = storage.started_teams(d.isoformat())  # partidos ya empezados: datos congelados
    if not is_host_paused("site.api.espn.com"):
        try:
            gl = espn.fetch_game_lines(d)
            if started and not gl.empty:
                gl = gl[~(gl["home"].isin(started) | gl["away"].isin(started))]
            out["game_lines"] = storage.upsert_df("game_lines", gl)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"líneas de partido ESPN: {exc}")

    # Respaldo SportsGameOdds para spread/total si ESPN falló o faltan partidos por iniciar
    if key("SGO_API_KEY") and d >= today_local():
        sched = storage.query("SELECT home, away FROM schedule WHERE game_date = ?", (d.isoformat(),))
        pending_home = {h for h in sched["home"] if h not in started} if not sched.empty else set()
        have_gl = storage.query("SELECT home FROM game_lines WHERE date = ?", (d.isoformat(),))
        covered_home = set(have_gl["home"]) if not have_gl.empty else set()
        if pending_home - covered_home:
            st_gl = storage.get_meta(f"sgo_gl_state_{d.isoformat()}") or {}
            if _age_min(st_gl.get("at")) >= 45:
                try:
                    gl_sgo = op.fetch_sgo_game_lines(d)
                    if started and not gl_sgo.empty:
                        gl_sgo = gl_sgo[~(gl_sgo["home"].isin(started) | gl_sgo["away"].isin(started))]
                    out["game_lines"] += storage.upsert_df("game_lines", gl_sgo)
                    storage.set_meta(f"sgo_gl_state_{d.isoformat()}", {"at": iso_now(), "n": len(gl_sgo)})
                except Exception as exc:  # noqa: BLE001
                    out["errors"].append(f"líneas de partido SportsGameOdds: {exc}")
                    storage.set_meta(f"sgo_gl_state_{d.isoformat()}", {"at": iso_now(), "n": 0})

    frames = []
    try:
        off, url = injury_pdf.fetch_official(d)
        if not off.empty:
            frames.append(off)
            out["injury_source"] = "Reporte oficial NBA"
            storage.set_meta(f"injury_pdf_{d.isoformat()}", url)
    except Exception as exc:  # noqa: BLE001
        out["errors"].append(f"PDF oficial: {exc}")
    if d >= today_local() and not is_host_paused("site.api.espn.com"):
        try:
            es = espn.fetch_injuries(d)
            if not es.empty:
                frames.append(es)
                out["injury_source"] = out["injury_source"] or "ESPN"
                if len(frames) == 2:
                    out["injury_source"] = "Reporte oficial NBA + ESPN"
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"lesionados ESPN: {exc}")
    if frames:
        # el oficial tiene prioridad: va primero y ESPN solo agrega a quien no aparezca
        inj = pd.concat(frames).drop_duplicates(["team", "player_norm"], keep="first")
        inj = inj[["date", "team", "player_name", "player_norm", "status", "comment", "source", "fetched_at"]]
        if started:  # el reporte de un partido ya empezado se queda como estaba al inicio
            old = storage.query("SELECT * FROM injuries WHERE date = ?", (d.isoformat(),))
            inj = pd.concat([inj[~inj["team"].isin(started)], old[old["team"].isin(started)]])
        out["injuries"] = storage.replace_injuries(d.isoformat(), inj)
    if PARAMS.referees_enabled:
        try:
            refs = referees.fetch_referees(d)
            if refs is not None and not refs.empty:
                if started:
                    refs = refs[~(refs["home"].isin(started) | refs["away"].isin(started))]
                out["referees"] = storage.upsert_df("game_referees", refs)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"árbitros NBA: {exc}")
    storage.set_meta(f"day_refreshed_{d.isoformat()}", {"at": iso_now(), "injury_source": out["injury_source"]})
    return out


def _age_min(iso_ts) -> float:
    try:
        return (datetime.now(TZ) - datetime.fromisoformat(iso_ts)).total_seconds() / 60
    except (TypeError, ValueError):
        return 1e9


def lines_due(d: date) -> dict:
    """¿Toca buscar líneas? ESPN cada 60 min. SportsGameOdds cada 2 h; si la última vez
    todavía no había props publicadas, reintenta a los 45 min (máx. 4 veces al día)."""
    iso = d.isoformat()
    espn_st = storage.get_meta(f"espn_state_{iso}") or {}
    sgo_st = storage.get_meta(f"sgo_state_{iso}") or {}
    sgo_wait = 45 if (sgo_st.get("n", 0) == 0 and sgo_st.get("zeros", 0) < 4) else 120
    has_sgo = bool(key("SGO_API_KEY"))
    espn_ok = ESPN_PROPS_ENABLED and not has_sgo and not is_host_paused("site.api.espn.com")
    return {"espn": espn_ok and _age_min(espn_st.get("at")) >= 60,
            "sgo": has_sgo and _age_min(sgo_st.get("at")) >= sgo_wait}


def auto_real_lines(d: date, force: bool = False) -> dict:
    """Descarga automática de líneas REALES (solo partidos que no han empezado).

    - ESPN/DraftKings: sin llave -> cada 60 min.
    - SportsGameOdds: cada 2 h; si aún no hay props publicadas, reintenta a los 45 min.
      (≈ 1 objeto por partido por consulta; ~1,200-1,800 de 2,500 al mes).
    - The Odds API (créditos) NUNCA se llama aquí.
    """
    storage.init_db()
    iso = d.isoformat()
    due = lines_due(d)
    out = {"espn": 0, "sgo": 0, "errors": [], "at": iso_now()}
    if not key("SGO_API_KEY") and not is_host_paused("site.api.espn.com") and (force or due["espn"]):
        try:
            df = espn.fetch_props(d)
            out["espn"] = storage.save_prop_lines(df) if not df.empty else 0
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"ESPN props: {exc}")
        storage.set_meta(f"espn_state_{iso}", {"at": iso_now(), "n": out["espn"]})
    if key("SGO_API_KEY") and (force or due["sgo"]):
        st = storage.get_meta(f"sgo_state_{iso}") or {}
        try:
            df = op.fetch_sgo(d, MARKETS)
            out["sgo"] = storage.save_prop_lines(df) if not df.empty else 0
            storage.set_meta(f"sgo_state_{iso}", {"at": iso_now(), "n": out["sgo"],
                                                   "zeros": st.get("zeros", 0) + (out["sgo"] == 0)})
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"SportsGameOdds: {exc}")
            storage.set_meta(f"sgo_state_{iso}", {"at": iso_now(), "n": 0, "zeros": st.get("zeros", 0) + 1})
    storage.set_meta(f"auto_lines_{iso}", out)
    return out
