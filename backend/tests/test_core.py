import json, math, time
from datetime import date, datetime

import pytest

from app import analytics as an, charges, clock, pricing
from app.db import DEFAULTS
from app.sim import SimSource
from app.strategies import Condition, test as rule

C = DEFAULTS["costs"]


def test_charges_match_hand_calculation():
    # 65 x 200 = 13,000 turnover. NSE 4.62, SEBI 0.01, stamp 0.39, GST 18% of 24.63 = 4.43, STT 19.50 on the sell side.
    b = charges.compute("BUY", 200, 65, C)
    assert (b["brokerage"], b["stt"], b["exchange"], b["sebi"], b["stamp"], b["gst"]) == (20, 0, 4.62, 0.01, 0.39, 4.43)
    assert b["total"] == 29.45
    s = charges.compute("SELL", 200, 65, C)
    assert (s["stt"], s["stamp"], s["total"]) == (19.5, 0, 48.56)
    assert charges.compute_expiry(100, 65, C)["stt"] == 9.75


def test_black_scholes_parity_and_iv_round_trip():
    s, k, t, iv = 24000, 24100, 5 / 365, 0.13
    c, p = pricing.price(s, k, t, iv, "CE"), pricing.price(s, k, t, iv, "PE")
    assert c - p == pytest.approx(s - k * math.exp(-pricing.RATE * t), abs=1e-6)
    assert pricing.implied_vol(c, s, k, t, "CE") == pytest.approx(iv, abs=1e-4)
    g = pricing.greeks(s, k, t, iv, "CE")
    assert g["delta"] == pytest.approx((pricing.price(s + 1, k, t, iv, "CE") - pricing.price(s - 1, k, t, iv, "CE")) / 2, abs=1e-3)
    assert g["theta"] == pytest.approx(pricing.price(s, k, t - 1 / 3650, iv, "CE") * 10 - c * 10, rel=0.05)


def test_calendar():
    assert clock.weekly_expiries(2, date(2027, 1, 1)) == ["2027-01-05", "2027-01-12"]
    assert clock.weekly_expiries(1, date(2027, 1, 23)) == ["2027-01-25"]          # Republic Day Tuesday moves to Monday
    at = lambda *a: clock.session(datetime(*a, tzinfo=clock.IST))["state"]
    assert at(2027, 1, 4, 10, 0) == "OPEN" and at(2027, 1, 4, 15, 30) == "CLOSED" and at(2027, 1, 26, 11, 0) == "CLOSED"
    assert at(2027, 1, 2, 11, 0) == "CLOSED" and at(2027, 1, 4, 9, 5) == "PRE_OPEN"


def bars(closes, vol=10):
    t0 = 1_798_000_200 // 60 * 60
    return [[t0 + i * 60, c, c + 1, c - 1, c, vol] for i, c in enumerate(closes)]


def test_indicators():
    assert an.ema([1, 2, 3, 4, 5], 3) == 4.0
    assert an.rsi(list(range(20))) == 100.0 and an.rsi([5] * 20) == 50.0 and an.rsi([1, 2]) is None
    assert an.vwap_series(bars([10, 20], 0)) == []                                 # no volume, no VWAP
    assert an.vwap_series(bars([10, 20]))[-1][1] == 15.0
    agg = an.aggregate(bars(range(10)), 5)
    assert sum(b[5] for b in agg) == 100


def test_fvg_open_and_filled():
    cs = [[0, 10, 11, 9, 10, 1], [60, 11, 16, 11, 15, 1], [120, 15, 17, 14, 16, 1]]
    assert an.fvgs(cs)[0] | {} == {"dir": "bull", "low": 11, "high": 14, "i": 2, "t": 60}
    assert an.fvgs(cs + [[180, 14, 14, 10, 11, 1]])[-1:] == [] or all(g["low"] != 11 for g in an.fvgs(cs + [[180, 14, 14, 10, 11, 1]]))


def test_structure_has_no_lookahead():
    src = SimSource(3).bars
    full = an.structure(src)
    for cut in (120, 200, 333):
        part = an.structure(src[:cut])
        assert part["events"] == [e for e in full["events"] if e["i"] < cut]
        assert part["sweeps"] == [e for e in full["sweeps"] if e["i"] < cut]


def test_bos_then_choch():
    up = [10, 12, 14, 12, 10, 12, 14, 17, 20, 17, 15, 17, 19, 16, 13, 10, 8]
    ev = an.structure(bars([x * 10 for x in up]))["events"]
    assert ev[0]["type"] == "BOS" and ev[0]["dir"] == "bull"
    assert ev[-1]["type"] == "CHoCH" and ev[-1]["dir"] == "bear"


def test_missing_chain_values_stay_missing():
    st = an.chain_stats({"rows": [{"strike": 100, "ce": {"oi": 5, "oi_chg": None, "volume": 1}, "pe": {"oi": 10, "oi_chg": None, "volume": 1}}]}, 101)
    assert st["pcr"] == 2 and st["ce_oi_chg"] is None and st["atm_iv"] is None


def test_rules():
    x = lambda *a: Condition(left=a[0], op=a[1], right=a[2]).model_dump()
    assert rule(x("ema9", "crosses above", "ema21"), {"ema9": 11, "ema21": 10}, {"ema9": 9, "ema21": 10}) is True
    assert rule(x("ema9", "crosses above", "ema21"), {"ema9": 12, "ema21": 10}, {"ema9": 11, "ema21": 10}) is False
    assert rule(x("vwap", ">", 1), {"vwap": None}, {}) is None
    assert rule(x("bos", "is", "bull"), {"bos": "bull"}, {}) is True
    with pytest.raises(ValueError):
        x("rsi", "is", "bull")


async def test_simulator_chain_is_sane():
    s = SimSource(1)
    q = await s.quotes()
    rows = (await s.chain((await s.expiries())[1], q["spot"]["ltp"]))["rows"]
    assert all(a["ce"]["ltp"] >= b["ce"]["ltp"] for a, b in zip(rows, rows[1:]))
    assert all(r[o]["bid"] < r[o]["ask"] for r in rows for o in ("ce", "pe"))
