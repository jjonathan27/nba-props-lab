"""Distribuciones de probabilidad por mercado y utilidades de momios."""
from __future__ import annotations

import math

from scipy import stats

SD_PRIOR_K = {"PTS": 1.25, "REB": 1.0, "AST": 1.0, "3PM": 1.0, "PRA": 1.35, "PR": 1.3, "PA": 1.3, "RA": 1.05}


def blended_sd(market: str, mu: float, sd_emp: float, n: int) -> float:
    """Desviación estándar empírica encogida hacia un prior ~ k·sqrt(mu)."""
    prior = SD_PRIOR_K.get(market, 1.2) * math.sqrt(max(mu, 0.3))
    if not (sd_emp == sd_emp) or n < 2:  # NaN
        return prior
    w = n / (n + 8)
    return max(0.6, w * sd_emp + (1 - w) * prior)


def probs(mu: float, sd: float, line: float, discrete: bool) -> tuple[float, float, float]:
    """Devuelve (P(over), P(under), P(push)) para una línea."""
    mu = max(mu, 0.05)
    is_int = abs(line - round(line)) < 1e-9
    if discrete:
        var = max(sd * sd, mu * 1.08)
        if var <= mu * 1.0001:
            dist = stats.poisson(mu)
        else:
            p = mu / var
            n = mu * mu / (var - mu)
            dist = stats.nbinom(n, p)
        if is_int:
            L = int(round(line))
            return float(dist.sf(L)), float(dist.cdf(L - 1)), float(dist.pmf(L))
        k = math.floor(line)
        return float(dist.sf(k)), float(dist.cdf(k)), 0.0
    sd = max(sd, 0.5)
    if is_int:
        L = round(line)
        over = 1 - stats.norm.cdf((L + 0.5 - mu) / sd)
        under = stats.norm.cdf((L - 0.5 - mu) / sd)
        return float(over), float(under), float(max(0.0, 1 - over - under))
    k = math.floor(line)
    over = 1 - stats.norm.cdf((k + 0.5 - mu) / sd)
    return float(over), float(1 - over), 0.0


def american_to_decimal(a: float) -> float:
    return 1 + (a / 100 if a > 0 else 100 / abs(a))


def decimal_to_american(d: float) -> int:
    if d is None or d <= 1:
        return 0
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def implied(dec: float | None) -> float | None:
    return 1 / dec if dec and dec > 1 else None


def no_vig(over_dec: float | None, under_dec: float | None) -> tuple[float | None, float | None]:
    po, pu = implied(over_dec), implied(under_dec)
    if po and pu:
        s = po + pu
        return po / s, pu / s
    return po, pu


def ev_pct(p_win: float, p_push: float, dec: float) -> float:
    p_loss = max(0.0, 1 - p_win - p_push)
    return 100 * (p_win * (dec - 1) - p_loss)
