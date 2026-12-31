"""Indicators and ICT/SMC structure, computed from candles and the option chain.

A value that cannot be computed from the data in hand is None. Nothing here is estimated or filled in.
Candle: [epoch_seconds, open, high, low, close, volume]
"""
T, O, H, L, C, V = range(6)


def aggregate(candles: list, minutes: int) -> list:
    if minutes == 1:
        return candles
    out, size = [], minutes * 60
    # NSE bars are anchored on 09:15 IST, which falls on every 1/3/5/15 minute boundary of epoch time.
    for c in candles:
        t = c[T] - c[T] % size
        if out and out[-1][T] == t:
            b = out[-1]
            b[H], b[L], b[C] = max(b[H], c[H]), min(b[L], c[L]), c[C]
            b[V] += c[V] or 0
        else:
            out.append([t, *c[1:5], c[V] or 0])
    return out


def ema(vals: list[float], n: int) -> float | None:
    if len(vals) < n:
        return None
    e, k = sum(vals[:n]) / n, 2 / (n + 1)
    for v in vals[n:]:
        e += (v - e) * k
    return round(e, 2)


def ema_series(candles: list, n: int) -> list:
    if len(candles) < n:
        return []
    e, k = sum(c[C] for c in candles[:n]) / n, 2 / (n + 1)
    out = [[candles[n - 1][T], round(e, 2)]]
    for c in candles[n:]:
        e += (c[C] - e) * k
        out.append([c[T], round(e, 2)])
    return out


def rsi(vals: list[float], n: int = 14) -> float | None:
    if len(vals) <= n:
        return None
    d = [b - a for a, b in zip(vals, vals[1:])]
    up, dn = sum(max(x, 0) for x in d[:n]) / n, sum(max(-x, 0) for x in d[:n]) / n
    for x in d[n:]:
        up, dn = (up * (n - 1) + max(x, 0)) / n, (dn * (n - 1) + max(-x, 0)) / n
    if up == dn == 0:
        return 50.0
    return round(100 - 100 / (1 + up / dn), 2) if dn else 100.0


def atr(cs: list, n: int = 14) -> float | None:
    if len(cs) <= n:
        return None
    tr = [max(b[H] - b[L], abs(b[H] - a[C]), abs(b[L] - a[C])) for a, b in zip(cs, cs[1:])]
    return round(sum(tr[-n:]) / n, 2)


def _day(t: int) -> int:
    return (t + 19800) // 86400


def vwap_series(cs: list) -> list:
    """Session VWAP. The index itself has no volume, so brokers' futures volume weights the index price."""
    out, day, pv, vol = [], None, 0.0, 0.0
    for c in cs:
        if _day(c[T]) != day:
            day, pv, vol = _day(c[T]), 0.0, 0.0
        pv += (c[H] + c[L] + c[C]) / 3 * (c[V] or 0)
        vol += c[V] or 0
        if vol:
            out.append([c[T], round(pv / vol, 2)])
    return out


def swings(cs: list, k: int = 2) -> list[tuple[int, str, float]]:
    out = []
    for i in range(k, len(cs) - k):
        w = cs[i - k:i + k + 1]
        if cs[i][H] == max(x[H] for x in w):
            out.append((i, "H", cs[i][H]))
        if cs[i][L] == min(x[L] for x in w):
            out.append((i, "L", cs[i][L]))
    return out


def structure(cs: list, k: int = 2) -> dict:
    """Walk the bars once. A swing counts only after k bars confirm it, so there is no look-ahead."""
    trend, hi, lo, events, blocks, sweeps = None, None, None, [], [], []
    by_confirm: dict[int, list] = {}
    for i, side, px in swings(cs, k):
        by_confirm.setdefault(i + k, []).append((i, side, px))
    for i, c in enumerate(cs):
        for j, side, px in by_confirm.get(i, []):
            if side == "H":
                hi = (j, px)
            else:
                lo = (j, px)
        if hi and c[H] > hi[1] > c[C]:
            sweeps.append({"i": i, "t": c[T], "dir": "bear", "level": hi[1]})
        if lo and c[L] < lo[1] < c[C]:
            sweeps.append({"i": i, "t": c[T], "dir": "bull", "level": lo[1]})
        for side, ref in (("bull", hi), ("bear", lo)):
            if not ref or not (c[C] > ref[1] if side == "bull" else c[C] < ref[1]):
                continue
            kind = "CHoCH" if trend and trend != side else "BOS"
            events.append({"i": i, "t": c[T], "type": kind, "dir": side, "level": ref[1]})
            trend = side
            for b in range(i - 1, max(ref[0] - 1, -1), -1):       # last opposite candle before the break
                if (cs[b][C] < cs[b][O]) if side == "bull" else (cs[b][C] > cs[b][O]):
                    blocks.append({"i": b, "t": cs[b][T], "dir": side, "low": cs[b][L], "high": cs[b][H], "made": i})
                    break
            if side == "bull":
                hi = None
            else:
                lo = None
    return {"trend": trend, "events": events, "sweeps": sweeps, "blocks": blocks}


def fvgs(cs: list) -> list[dict]:
    """Three-candle gaps that price has not fully filled yet."""
    out = []
    for i in range(2, len(cs)):
        a, c = cs[i - 2], cs[i]
        if c[L] > a[H]:
            g = {"dir": "bull", "low": a[H], "high": c[L]}
        elif c[H] < a[L]:
            g = {"dir": "bear", "low": c[H], "high": a[L]}
        else:
            continue
        rest = cs[i + 1:]
        if any((x[L] <= g["low"]) if g["dir"] == "bull" else (x[H] >= g["high"]) for x in rest):
            continue
        out.append({**g, "i": i, "t": cs[i - 1][T]})
    return out


def levels(cs: list, price: float) -> dict:
    pts = swings(cs[-150:], 3)
    tol, zones = price * 0.0006, []
    for _, _, px in sorted(pts, key=lambda x: x[2]):
        if zones and px - zones[-1][-1] <= tol:
            zones[-1].append(px)
        else:
            zones.append([px])
    z = [{"level": round(sum(g) / len(g), 2), "touches": len(g)} for g in zones]
    return {"support": sorted((x for x in z if x["level"] < price), key=lambda x: -x["level"])[:3],
            "resistance": sorted((x for x in z if x["level"] > price), key=lambda x: x["level"])[:3]}


def chain_stats(chain: dict | None, spot: float | None) -> dict:
    none = dict.fromkeys(("pcr", "ce_oi", "pe_oi", "ce_oi_chg", "pe_oi_chg", "ce_vol", "pe_vol", "max_pain", "atm",
                          "atm_iv", "call_wall", "put_wall"))
    if not chain or not chain["rows"]:
        return none
    rows = chain["rows"]

    def tot(side, f):
        v = [r[side][f] for r in rows if r.get(side) and r[side].get(f) is not None]
        return sum(v) if v else None
    out = {**none, "ce_oi": tot("ce", "oi"), "pe_oi": tot("pe", "oi"), "ce_oi_chg": tot("ce", "oi_chg"),
           "pe_oi_chg": tot("pe", "oi_chg"), "ce_vol": tot("ce", "volume"), "pe_vol": tot("pe", "volume")}
    if out["ce_oi"] and out["pe_oi"]:
        out["pcr"] = round(out["pe_oi"] / out["ce_oi"], 3)
        oi = [(r["strike"], (r.get("ce") or {}).get("oi") or 0, (r.get("pe") or {}).get("oi") or 0) for r in rows]
        out["max_pain"] = min((k for k, _, _ in oi),
                              key=lambda x: sum(c * max(x - k, 0) + p * max(k - x, 0) for k, c, p in oi))
        out["call_wall"], out["put_wall"] = max(oi, key=lambda x: x[1])[0], max(oi, key=lambda x: x[2])[0]
    if spot:
        atm = min(rows, key=lambda r: abs(r["strike"] - spot))
        out["atm"] = atm["strike"]
        ivs = [atm[s]["iv"] for s in ("ce", "pe") if atm.get(s) and atm[s].get("iv")]
        out["atm_iv"] = round(sum(ivs) / len(ivs), 2) if ivs else None
    return out


# Names a strategy rule may use. Text features take bull, bear or none.
FEATURES = {
    "price": "NIFTY price", "ema9": "EMA 9", "ema21": "EMA 21", "ema50": "EMA 50", "vwap": "VWAP", "rsi": "RSI 14",
    "atr": "ATR 14", "volume_ratio": "Volume vs 20-bar average", "trend": "Structure trend", "bos": "Break of structure",
    "choch": "Change of character", "fvg": "Price inside a fair value gap", "sweep": "Liquidity sweep",
    "order_block": "Price inside an order block", "pcr": "Put-call ratio", "ce_oi_chg": "Call OI change",
    "pe_oi_chg": "Put OI change", "vix": "India VIX", "llm_bias": "LLM consensus bias",
    "llm_confidence": "LLM consensus confidence",
}
TEXT_FEATURES = {"trend", "bos", "choch", "fvg", "sweep", "order_block", "llm_bias"}


def features(cs: list, stats: dict, vix: float | None, llm: dict | None = None) -> dict:
    """Feature values at the close of the last bar in cs."""
    f = dict.fromkeys(FEATURES)
    if not cs:
        return f
    closes, price, n = [c[C] for c in cs], cs[-1][C], len(cs)
    f.update(price=price, ema9=ema(closes, 9), ema21=ema(closes, 21), ema50=ema(closes, 50), rsi=rsi(closes),
             atr=atr(cs), vix=vix, pcr=stats.get("pcr"), ce_oi_chg=stats.get("ce_oi_chg"),
             pe_oi_chg=stats.get("pe_oi_chg"))
    vw = vwap_series(cs)
    if vw and vw[-1][0] == cs[-1][T]:
        f["vwap"] = vw[-1][1]
    vols = [c[V] or 0 for c in cs[-21:-1]]
    if len(vols) == 20 and sum(vols):
        f["volume_ratio"] = round((cs[-1][V] or 0) / (sum(vols) / 20), 2)
    if n >= 20:
        st = structure(cs)
        f["trend"] = st["trend"] or "none"
        for key, kind in (("bos", "BOS"), ("choch", "CHoCH")):
            ev = [e for e in st["events"] if e["type"] == kind and e["i"] >= n - 3]
            f[key] = ev[-1]["dir"] if ev else "none"
        sw = [s for s in st["sweeps"] if s["i"] >= n - 3]
        f["sweep"] = sw[-1]["dir"] if sw else "none"
        inside = lambda zs: next((z["dir"] for z in reversed(zs) if z["low"] <= price <= z["high"]), "none")
        f["order_block"] = inside([b for b in st["blocks"] if b["made"] >= n - 60 and b["made"] < n - 1])
        f["fvg"] = inside([g for g in fvgs(cs) if n - 60 <= g["i"] < n - 1])
    if llm:
        f["llm_bias"], f["llm_confidence"] = llm["bias"], llm["confidence"]
    return f


def summary(cs1: list, tf: int, stats: dict, vix: float | None) -> dict:
    """Everything the market analysis panel and the LLM snapshot show for one timeframe."""
    cs = aggregate(cs1, tf)
    f = features(cs, stats, vix)
    st = structure(cs) if len(cs) >= 20 else {"events": [], "sweeps": [], "blocks": []}
    price = cs[-1][C] if cs else None
    clean = lambda xs, n: [{k: v for k, v in x.items() if k not in ("i", "made")} for x in xs[-n:]]
    votes = []
    if f["ema9"] is not None and f["ema21"] is not None:
        votes.append(1 if f["ema9"] > f["ema21"] else -1)
    if f["vwap"] is not None:
        votes.append(1 if price > f["vwap"] else -1)
    if f["rsi"] is not None:
        votes.append(1 if f["rsi"] > 55 else -1 if f["rsi"] < 45 else 0)
    if f["trend"] in ("bull", "bear"):
        votes.append(1 if f["trend"] == "bull" else -1)
    if f["pcr"] is not None:
        votes.append(1 if f["pcr"] > 1.1 else -1 if f["pcr"] < 0.8 else 0)
    score = sum(votes)
    return {
        "timeframe": tf, "features": f, "events": clean(st["events"], 6), "sweeps": clean(st["sweeps"], 4),
        "order_blocks": clean(st["blocks"], 4), "fvgs": clean(fvgs(cs), 5) if cs else [],
        "levels": levels(cs, price) if len(cs) > 10 else {"support": [], "resistance": []},
        "sentiment": {"score": score, "of": len(votes),
                      "label": None if not votes else "Bullish" if score >= 2 else "Bearish" if score <= -2 else "Neutral"},
    }
