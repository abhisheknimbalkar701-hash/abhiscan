"""
DEMO data: khota pan khara vatnara NSE data.
Fakta dashboard ani scanner chalto ka he baghnyasathi (market band astana / internet nasel tar).
Hya varche nikal kharya market che NAHIT.
"""
import hashlib
from datetime import date, time, timedelta

import numpy as np
import pandas as pd

from .data import IST

BARS_PER_DAY = 75  # 09:15 - 15:25


def _seed(*parts):
    return int(hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def _sessions(n):
    """Shevatche n weekday (Mon-Fri) divas, aaj dharun (market suru zala asel tar)."""
    now = pd.Timestamp.now(tz=IST)
    d = now.date()
    if d.weekday() >= 5 or now.time() < time(9, 20):
        d -= timedelta(days=1)
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


class DemoProvider:
    name = "DEMO data (khota, fakta testing sathi)"

    def __init__(self):
        self._cache = {}

    def _build(self, sym, days=60):
        key = (sym, days, date.today())
        if key in self._cache:
            return self._cache[key]
        rng = np.random.default_rng(_seed(sym, "base"))
        price = float(rng.uniform(150, 3500))
        base_vol = float(rng.uniform(2e4, 4e5))
        sessions = _sessions(days)
        now = pd.Timestamp.now(tz=IST)
        frames = []
        u_shape = np.r_[np.linspace(2.4, 1.0, 20), np.ones(35), np.linspace(1.0, 1.9, 20)]
        for d in sessions:
            r = np.random.default_rng(_seed(sym, d))
            gap = r.normal(0, 0.006)
            price *= 1 + gap
            drift = r.normal(0, 0.0005) * (1 if r.random() < 0.45 else 0.3)  # kahi divas trending
            vol = r.uniform(0.0011, 0.0024)
            rets = r.normal(drift, vol, BARS_PER_DAY)
            # kadhi kadhi momentum burst (breakout sarkha)
            if r.random() < 0.4:
                k = int(r.integers(3, 55))
                rets[k:k + 4] += np.sign(drift or 1) * r.uniform(0.002, 0.004)
            closes = price * np.cumprod(1 + rets)
            opens = np.r_[price, closes[:-1]]
            spread = np.abs(r.normal(0, vol * 0.7, BARS_PER_DAY)) * closes
            highs = np.maximum(opens, closes) + spread * r.random(BARS_PER_DAY)
            lows = np.minimum(opens, closes) - spread * r.random(BARS_PER_DAY)
            vols = base_vol * u_shape * r.lognormal(0, 0.35, BARS_PER_DAY) * (1 + 40 * np.abs(rets))
            idx = pd.date_range(pd.Timestamp(d.isoformat() + " 09:15", tz=IST), periods=BARS_PER_DAY, freq="5min")
            df = pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes,
                               "Volume": vols.round()}, index=idx)
            if d == now.date():
                df = df[df.index + timedelta(minutes=20) <= now]  # 15 min ushir + chalu candle
            frames.append(df)
            price = closes[-1]
        out = pd.concat(frames).round(2)
        self._cache[key] = out
        return out

    def intraday(self, symbols, period="5d"):
        days = int(period.rstrip("d")) if period.endswith("d") else 5
        return {s: self._build(s, 60).loc[lambda x, n=days: x.index.normalize().isin(
            sorted(set(x.index.normalize()))[-n:])] for s in symbols}

    def daily(self, symbols, period="1y"):
        out = {}
        for s in symbols:
            intr = self._build(s, 60)
            day = intr.groupby(intr.index.date).agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            day.index = pd.DatetimeIndex(pd.to_datetime(day.index)).tz_localize(IST)
            # jaste juna (60 divasa aadhicha) random walk
            r = np.random.default_rng(_seed(s, "old"))
            n = 190
            closes = day.Close.iloc[0] / np.cumprod(1 + r.normal(0.0004, 0.014, n))[::-1]
            idx = pd.bdate_range(end=day.index[0].tz_localize(None) - timedelta(days=1), periods=n).tz_localize(IST)
            old = pd.DataFrame({"Open": closes * (1 + r.normal(0, 0.004, n)), "Close": closes}, index=idx)
            old["High"] = old[["Open", "Close"]].max(axis=1) * (1 + np.abs(r.normal(0, 0.008, n)))
            old["Low"] = old[["Open", "Close"]].min(axis=1) * (1 - np.abs(r.normal(0, 0.008, n)))
            old["Volume"] = day.Volume.median() * r.lognormal(0, 0.3, n)
            out[s] = pd.concat([old[day.columns], day]).round(2)
        return out

    def indices(self, period="5d"):
        days = int(period.rstrip("d")) if period.endswith("d") else 5
        out = {}
        for name, lvl in (("NIFTY", 25000), ("BANKNIFTY", 56000), ("VIX", 13)):
            intr = self._build("IDX_" + name, 60)
            scale = lvl / intr.Close.iloc[-1]
            intr = intr.copy()
            intr[["Open", "High", "Low", "Close"]] *= scale
            d = self.daily(["IDX_" + name])["IDX_" + name]
            d[["Open", "High", "Low", "Close"]] *= scale
            out[name] = {"intraday": intr.loc[intr.index.normalize().isin(
                sorted(set(intr.index.normalize()))[-days:])], "daily": d}
        return out
