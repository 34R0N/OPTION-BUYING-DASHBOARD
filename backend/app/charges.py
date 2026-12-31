"""Indian index-option transaction costs. Rates live in settings, so a tariff change needs no code change."""


def r2(x: float) -> float:
    return round(x + 1e-9, 2) if x >= 0 else -round(-x + 1e-9, 2)


def compute(side: str, price: float, qty: int, c: dict) -> dict:
    turnover = price * qty
    brokerage = c["brokerage_per_order"]
    exchange = turnover * c["exchange_pct"] / 100
    sebi = turnover * c["sebi_pct"] / 100
    out = {
        "brokerage": r2(brokerage),
        "stt": r2(turnover * c["stt_sell_pct"] / 100) if side == "SELL" else 0.0,
        "exchange": r2(exchange),
        "sebi": r2(sebi),
        "stamp": r2(turnover * c["stamp_buy_pct"] / 100) if side == "BUY" else 0.0,
        "gst": r2((brokerage + exchange + sebi) * c["gst_pct"] / 100),
    }
    out["total"] = r2(sum(out.values()))
    return out


def compute_expiry(intrinsic: float, qty: int, c: dict) -> dict:
    """An in-the-money option held to expiry is exercised: STT falls on intrinsic value."""
    if intrinsic <= 0:
        return {"brokerage": 0.0, "stt": 0.0, "exchange": 0.0, "sebi": 0.0, "stamp": 0.0, "gst": 0.0, "total": 0.0}
    out = {"brokerage": r2(c["brokerage_per_order"]), "stt": r2(intrinsic * qty * c["stt_exercise_pct"] / 100),
           "exchange": 0.0, "sebi": 0.0, "stamp": 0.0, "gst": r2(c["brokerage_per_order"] * c["gst_pct"] / 100)}
    out["total"] = r2(sum(out.values()))
    return out
