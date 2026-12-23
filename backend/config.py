"""Configuración central del proyecto (rutas, llaves y parámetros del modelo)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv es opcional
    load_dotenv = None

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
STATIC_DIR = ROOT / "backend" / "static"
CALIBRATION_PATH = DATA_DIR / "line_estimator_calibration.json"

DATA_DIR.mkdir(exist_ok=True)
CACHE_DIR.mkdir(exist_ok=True)

if load_dotenv:
    load_dotenv(ROOT / ".env")

# NBA_PROPS_DB permite usar otra base (p. ej. la de demostración)
DB_PATH = Path(os.getenv("NBA_PROPS_DB", str(DATA_DIR / "nba_props.sqlite")))

TIMEZONE = "America/Mexico_City"

ENV_PATH = ROOT / ".env"
KEY_NAMES = ("SGO_API_KEY", "ODDS_API_KEY")


def key(name: str) -> str:
    """Lee la llave en caliente (se puede cambiar desde la interfaz sin reiniciar)."""
    return os.getenv(name, "").strip()


def save_keys(values: dict) -> None:
    """Guarda llaves en .env (multiplataforma) y las activa de inmediato."""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    for name, val in values.items():
        if name not in KEY_NAMES or val is None:
            continue
        val = str(val).strip()
        os.environ[name] = val
        lines = [ln for ln in lines if not ln.startswith(f"{name}=")] + [f"{name}={val}"]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


ESPN_PROPS_ENABLED = os.getenv("ESPN_PROPS_ENABLED", "1") == "1"

MARKETS = ["PTS", "REB", "AST", "3PM", "PRA", "PR", "PA", "RA"]
MARKET_COMPONENTS = {
    "PTS": ["pts"],
    "REB": ["reb"],
    "AST": ["ast"],
    "3PM": ["fg3m"],
    "PRA": ["pts", "reb", "ast"],
    "PR": ["pts", "reb"],
    "PA": ["pts", "ast"],
    "RA": ["reb", "ast"],
}
MARKET_LABELS = {
    "PTS": "Puntos", "REB": "Rebotes", "AST": "Asistencias", "3PM": "Triples anotados",
    "PRA": "Puntos + rebotes + asistencias", "PR": "Puntos + rebotes", "PA": "Puntos + asistencias",
    "RA": "Rebotes + asistencias",
}
# Mercados de conteo bajo -> binomial negativa; el resto -> normal
DISCRETE_MARKETS = {"REB", "AST", "3PM", "RA"}


@dataclass
class ModelParams:
    active_days: int = 14
    min_games: int = 3
    min_minutes: float = 14.0
    min_3pa: float = 2.5
    short_sample: int = 6
    # pesos de la base ponderada
    w_l5: float = 0.20      # menos peso a la racha: la casa ya la cobra en la línea
    w_l10: float = 0.30
    w_season: float = 0.50
    # jugadores clave
    key_min: float = 25.0
    key_fga: float = 12.0
    # probabilidad
    w_dist: float = 0.65
    calibration_shrink: float = 0.85
    default_odds_american: int = -110
    blowout_spread: float = 11.0
    blowout_net: float = 9.0
    inflated_line_ratio: float = 1.15
    # ---- modo consistencia: solo estos picks pueden ser "Recomendable" o "Muy recomendable"
    cons_min_games: int = 10          # partidos mínimos en la temporada
    cons_min_minutes: float = 26.0    # rol estable de titular / sexto hombre
    cons_max_min_cv: float = 0.18     # variación máxima de minutos (L10)
    cons_min_hit_season: float = 0.65 # cumple la línea en ≥65% de la temporada
    cons_min_hit_l10: float = 0.70    # y en ≥7 de los últimos 10
    cons_min_z: float = 0.25          # colchón mínimo (desviaciones estándar)
    cons_max_cv: dict = field(default_factory=lambda: {  # variación máxima de la estadística
        "PTS": 0.35, "REB": 0.42, "AST": 0.48, "3PM": 0.65,
        "PRA": 0.28, "PR": 0.30, "PA": 0.31, "RA": 0.36})
    # ---- mezcla con el consenso del mercado (peso del MODELO; el resto es mercado)
    w_model_many_books: float = 0.70   # 3+ casas: el mercado es ancla, no jefe
    w_model_few_books: float = 0.80    # 1-2 casas
    market_disagree: float = 0.12      # si nuestro % supera al del mercado por 12+ pts -> alerta
    # ---- niveles (puntaje combinado 0-100)
    elite_score: float = 68.0
    elite_prob: float = 0.57
    elite_consistency: float = 50.0
    solid_score: float = 61.0
    solid_prob: float = 0.54
    # ---- reglas v4 (piso, rachas, roles)
    adj_low: float = 0.90              # todos los ajustes juntos no mueven la proyección más de -10%…
    adj_high: float = 1.12             # …ni más de +12%
    hot_ratio: float = 1.20            # racha: últimos 5 ≥ 20% sobre su promedio de temporada
    bust_max: float = 0.15             # más de 15% de partidos desastrosos -> alerta
    floor_min_hit: float = 0.75        # pick de piso: cumple ≥75% de la temporada…
    floor_bonus: float = 7.0           # …y aun su 20% peor cumple: +7 al puntaje
    minutes_safe: float = 28.0         # titular con minutos asegurados (y estables): +2
    playmaker_ast: float = 4.5         # "Más de" asistencias ≥2.5 solo para generadores de juego
    shooter_3pa: float = 5.0           # "Más de" triples ≥2.5 solo para tiradores de volumen
    # ---- bajas con datos reales (v5)
    vac_min_games: int = 3             # mínimo de partidos sin el compañero
    vac_half_life: float = 75.0        # días: un partido de hace 75 días pesa la mitad
    vac_max_days: int = 365            # más de 1 año no cuenta
    vac_cap_evidence: float = 1.20     # efecto comprobado: hasta +20%
    # ---- línea inflada (v5)
    infl_ratio: float = 1.15           # línea ≥15% sobre su nivel normal (mediana)…
    infl_sd: float = 1.0               # …tras un partido ≥1 desviación arriba, o racha de 20%+
    # irregularidad (no se recomiendan jugadores muy irregulares)
    irr_cv_mult: float = 1.15        # variación > 1.15 × la máxima de "consistente"
    irr_bust: float = 0.20           # más de 20% de partidos muy lejos de la línea
    irr_min_cv: float = 0.25         # minutos muy variables
    # local / visita cuando el jugador tiene pocos partidos en esa condición
    road_factor: float = 0.985
    home_factor: float = 1.01
    # combinadas: un componente muy por encima de su rol suele regresar
    combo_role_ratio: float = 1.25
    combo_role_share: float = 0.25
    # riesgo de casinazo (etiqueta, nunca oculta el pick)
    # reglas por resultados reales (dic-2026: PRA 2-7, asistencias 47%, "Más de" 54%)
    no_recommend_markets: tuple = ("PRA",)          # nunca recomendados (siguen en Otras opciones)
    strict_markets: tuple = ("AST", "RA")           # solo si pick de piso o 80% L10 + 65% temporada
    over_min_prob: float = 0.56                     # un "Más de" recomendado necesita 56%
    elite_markets: tuple = ("3PM", "REB")           # "Muy recomendable": piso, triples/rebotes o "Menos de" sólido
    casino_min_odds: float = 1.78          # momio real menor (≈ -128) = la casa ya ajustó
    casino_move_big: float = 1.5           # movimiento de línea en puntos / combinadas
    casino_move_small: float = 1.0         # movimiento en rebotes, asistencias y triples
    casino_streak_ratio: float = 1.20      # L5 o L10 ≥ 20% sobre la temporada = racha caliente
    casino_volume_jump: float = 1.20       # minutos o tiros recientes ≥ 20% sobre su promedio
    casino_line_vs_base: float = 1.10      # línea ≥ 10% sobre su promedio de temporada
    casino_penalty: float = 3.0            # puntos que resta, SOLO en casos extremos
    casino_extreme_odds: float = 1.60      # extremo: momio < 1.60 (≈ -167)
    casino_extreme_ratio: float = 1.35     # extremo: racha ≥ 35% sobre su temporada + ajuste
    max_believable_ev: float = 25.0    # un valor mayor casi siempre es un error de línea
    max_overprice: float = 4.0         # con momio real: si el valor es peor que -4%, no se recomienda
    top_n: int = 18                    # picks del seguimiento diario
    max_per_game: int = 2              # en la lista principal: máximo 2 picks del mismo partido
    extra: dict = field(default_factory=dict)


PARAMS = ModelParams()
