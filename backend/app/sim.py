"""Simulated NIFTY market for practice. Every price here is invented and labelled SIMULATED wherever it shows."""
import math, random, time

from . import clock, pricing

STEP, LOT = 50, 65
SIGMA_MIN = 0.14 / math.sqrt(252 * 375)


class SimSource:
    name = "Simulator"
    market = True
    lot_size = LOT
    quote_every = chain_every = 1.0

    def __init__(self, seed: int | None = None, end: float | None = None):
        self.r = random.Random(seed)
        self.spot, self.vix, self.drift = 24000 + self.r.uniform(-300, 300), 13.5, 0.0
        self.basis, self.fut_vol, self.fut_oi = 45.0, 0.0, 1.6e7
        self.bars: list = []
        self.oi: dict = {}
        t = int(time.time()) // 60 * 60 - 400 * 60
        for i in range(400):
            o = h = l = self.spot
            for _ in range(12):
                self._move(5)
                h, l = max(h, self.spot), min(l, self.spot)
            self.bars.append([t + i * 60, *(round(x, 2) for x in (o, h, l, self.spot)), float(self.r.randint(40, 260) * LOT)])
        if end:                                     # after a restart, carry on from the last simulated price
            k = end / self.spot
            self.bars = [[b[0], *(round(x * k, 2) for x in b[1:5]), b[5]] for b in self.bars]
            self.spot = end
        self.prev, self.vix_prev = self.bars[0][1], 13.5
        self.at = time.time()

    def _move(self, secs: float):
        if self.r.random() < secs / 900:
            self.drift = self.r.gauss(0, 0.35)          # a new short trend about every 15 minutes
        s = SIGMA_MIN * math.sqrt(secs / 60)
        ret = s * self.r.gauss(0, 1) + self.drift * SIGMA_MIN * secs / 60
        self.spot *= 1 + ret
        self.vix = max(9, min(32, self.vix + 0.02 * (13.5 - self.vix) * secs / 60 - ret * 60 + self.r.gauss(0, 0.01)))

    def step(self):
        now = time.time()
        while self.at < now:
            dt = min(5.0, now - self.at)
            self._move(dt)
            self.at += max(dt, 0.001)
            t = int(self.at) // 60 * 60
            v = float(self.r.randint(0, 6) * LOT)
            self.fut_vol += v
            if self.bars[-1][0] != t:
                self.bars.append([t, *([round(self.spot, 2)] * 4), 0.0])
                self.bars = self.bars[-1500:]
            b, p = self.bars[-1], round(self.spot, 2)
            b[2], b[3], b[4], b[5] = max(b[2], p), min(b[3], p), p, b[5] + v

    async def quotes(self):
        self.step()
        f = self.spot + self.basis
        d = {s: [[round(f + sg * (1.0 + i * 0.6 + self.r.random() * .3), 2), float(self.r.randint(1, 40) * LOT)] for i in range(5)]
             for s, sg in (("bids", -1), ("asks", 1))}
        return {"spot": {"ltp": round(self.spot, 2), "prev": self.prev}, "vix": {"ltp": round(self.vix, 2), "prev": self.vix_prev},
                "fut": {"ltp": round(f, 2), "prev": round(self.prev + self.basis, 2), "symbol": "NIFTY FUT (sim)",
                        "volume": self.fut_vol, "oi": self.fut_oi, "depth": d}, "warning": None}

    async def expiries(self):
        return clock.weekly_expiries(4)

    async def chain(self, expiry, spot):
        t, atm, rows = clock.years_to_expiry(expiry), round(self.spot / STEP) * STEP, []
        for k in range(atm - 20 * STEP, atm + 21 * STEP, STEP):
            m = math.log(k / self.spot)
            iv = min(0.9, max(0.06, self.vix / 100 * (1 - 1.1 * m + 14 * m * m)))
            row = {"strike": float(k)}
            for side, opt in (("ce", "CE"), ("pe", "PE")):
                p = max(0.05, round(pricing.price(self.spot, k, t, iv, opt) / 0.05) * 0.05)
                half = max(0.05, round(p * 0.0015 / 0.05) * 0.05)
                key = (expiry, k, opt)
                o = self.oi.get(key)
                if not o:
                    away = (k - self.spot) / STEP * (1 if opt == "CE" else -1)
                    base = 9e6 * math.exp(-((away - 4) / 7) ** 2) * (1.35 if k % 500 == 0 else 1) * self.r.uniform(.7, 1.2)
                    base = round(base / LOT) * LOT
                    o = self.oi[key] = [base, base - round(base * self.r.uniform(-.1, .2) / LOT) * LOT, base * self.r.uniform(2, 6)]
                if self.r.random() < 0.15:
                    o[0] = max(0, o[0] + self.r.randint(-60, 64) * LOT)
                    o[2] += self.r.randint(0, 200) * LOT
                row[side] = {"ltp": round(p, 2), "bid": round(max(0.05, p - half), 2), "ask": round(p + half, 2),
                             "bid_qty": float(self.r.randint(5, 80) * LOT), "ask_qty": float(self.r.randint(5, 80) * LOT),
                             "oi": o[0], "oi_chg": o[0] - o[1], "volume": round(o[2] / LOT) * LOT, "iv": round(iv * 100, 2),
                             **pricing.greeks(self.spot, k, t, iv, opt), "key": f"SIM:{expiry}:{k}:{opt}"}
            rows.append(row)
        return {"rows": rows}

    async def candles(self):
        return [list(b) for b in self.bars]

    async def ticks(self, on_tick):
        return None

    async def close(self):
        return None
