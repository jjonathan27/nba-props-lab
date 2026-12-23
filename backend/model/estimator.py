"""Estimador calibrado de líneas de mercado (respaldo cuando no hay API / líneas cargadas).

Imita cómo una casa fija la línea: forma reciente + temporada, reacción a bajas
y a la defensa rival, redondeado a .5. Cada línea real que descargas queda en
`prop_lines_history`; con `calibrate()` se ajusta por mínimos cuadrados una
corrección lineal por mercado (línea_real ≈ a + b·línea_estimada).
"""
from __future__ import annotations

import json
import math

import numpy as np

from ..config import CALIBRATION_PATH, MARKETS

_DEFAULT = {m: {"a": 0.0, "b": 1.0, "n": 0} for m in MARKETS}


def load_calibration() -> dict:
    try:
        data = json.loads(CALIBRATION_PATH.read_text())
        return {m: data.get(m, _DEFAULT[m]) for m in MARKETS}
    except (FileNotFoundError, json.JSONDecodeError):
        return dict(_DEFAULT)


def raw_estimate(l5: float, l10: float, season: float, def_factor: float,
                 vacancy_factor: float, fatigue_factor: float) -> float:
    vals = [(l5, 0.40), (l10, 0.30), (season, 0.30)]
    vals = [(v, w) for v, w in vals if v == v]
    if not vals:
        return float("nan")
    base = sum(v * w for v, w in vals) / sum(w for _, w in vals)
    # la casa reacciona a matchup y bajas, pero de forma más conservadora que el modelo
    return base * (def_factor ** 0.5) * (vacancy_factor ** 0.8) * fatigue_factor


def to_half(x: float) -> float:
    """Redondea a la línea .5 más cercana (formato típico de props)."""
    if not (x == x):
        return float("nan")
    return max(0.5, math.floor(x) + 0.5)


def estimate_line(market: str, raw: float, calib: dict | None = None) -> float:
    c = (calib or load_calibration()).get(market, _DEFAULT[market])
    adj = c["a"] + c["b"] * raw if c.get("n", 0) >= 30 else raw
    return to_half(adj)


def fit(pairs: dict[str, list[tuple[float, float]]]) -> dict:
    """pairs[market] = [(estimado_crudo, linea_real), ...] -> coeficientes."""
    out = dict(_DEFAULT)
    for m, rows in pairs.items():
        if len(rows) < 30:
            out[m] = {"a": 0.0, "b": 1.0, "n": len(rows)}
            continue
        x = np.array([r[0] for r in rows])
        y = np.array([r[1] for r in rows])
        b, a = np.polyfit(x, y, 1)
        mae_raw = float(np.mean(np.abs(np.vectorize(to_half)(x) - y)))
        mae_cal = float(np.mean(np.abs(np.vectorize(to_half)(a + b * x) - y)))
        out[m] = {"a": float(a), "b": float(b), "n": len(rows),
                  "mae_sin_calibrar": round(mae_raw, 3), "mae_calibrado": round(mae_cal, 3)}
    CALIBRATION_PATH.write_text(json.dumps(out, indent=2))
    return out
