"""Black-Scholes price, Greeks and implied volatility."""
from math import erf, exp, log, pi, sqrt

RATE = 0.06


def _n(x): return 0.5 * (1 + erf(x / sqrt(2)))
def _pdf(x): return exp(-x * x / 2) / sqrt(2 * pi)


def price(s: float, k: float, t: float, iv: float, opt: str, r: float = RATE) -> float:
    d1 = (log(s / k) + (r + iv * iv / 2) * t) / (iv * sqrt(t))
    d2 = d1 - iv * sqrt(t)
    if opt == "CE":
        return s * _n(d1) - k * exp(-r * t) * _n(d2)
    return k * exp(-r * t) * _n(-d2) - s * _n(-d1)


def greeks(s: float, k: float, t: float, iv: float, opt: str, r: float = RATE) -> dict:
    d1 = (log(s / k) + (r + iv * iv / 2) * t) / (iv * sqrt(t))
    d2 = d1 - iv * sqrt(t)
    decay = -s * _pdf(d1) * iv / (2 * sqrt(t))
    carry = r * k * exp(-r * t)
    return {
        "delta": round(_n(d1) if opt == "CE" else _n(d1) - 1, 4),
        "gamma": round(_pdf(d1) / (s * iv * sqrt(t)), 6),
        "theta": round((decay - carry * _n(d2) if opt == "CE" else decay + carry * _n(-d2)) / 365, 2),
        "vega": round(s * _pdf(d1) * sqrt(t) / 100, 2),
    }


def implied_vol(p: float, s: float, k: float, t: float, opt: str) -> float | None:
    if p <= 0 or p < price(s, k, t, 0.01, opt) or p > price(s, k, t, 3.0, opt):
        return None
    lo, hi = 0.01, 3.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if price(s, k, t, mid, opt) < p else (lo, mid)
    return (lo + hi) / 2
