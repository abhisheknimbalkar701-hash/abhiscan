"""
Setups (Day Trader "Scanner" + "Entry/Exit" skill che NSE version).

Ekach detector LIVE scan ani TIME MACHINE (bhutkalchi chachani) donhi sathi vaparla jato,
mhanje jo setup aaj dakhavla, tyachach juna record Time Machine dakhavto.

Pratyek setup: entry = signal candle cha close, SL = structure (range / flag / candle low).
"""
from datetime import time

import numpy as np
import pandas as pd

from . import config

SETUP_INFO = {
    "ORB": "Opening Range Breakout: pahilya 15 min chya high/low cha break",
    "PDH": "Previous Day High/Low break: kalchya high var (kiva low khali) close",
    "VWAP": "VWAP Pullback: trend madhe VWAP paryant parat yeun bounce",
    "FLAG": "Bull/Bear Flag: zapatyane chal (pole), lahan vishranti (flag), mag break",
}
SETUP_BASE = {"ORB": 13, "PDH": 12, "VWAP": 14, "FLAG": 15}

_last = time(*map(int, config.LAST_SIGNAL_TIME.split(":")))
OR_BARS = max(1, config.ORB_MINUTES // 5)


def atr_series(df, n=14):
    pc = df.Close.shift(1)
    tr = pd.concat([df.High - df.Low, (df.High - pc).abs(), (df.Low - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=3).mean()


def prepare_day(day, levels, atr):
    """Ekka session che numpy arrays + VWAP + opening range."""
    o, h, l, c, v = (day[k].to_numpy(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    tp = (h + l + c) / 3
    cum_v = np.cumsum(v)
    vwap = np.where(cum_v > 0, np.cumsum(tp * v) / np.maximum(cum_v, 1), c)
    n_or = min(OR_BARS, len(c))
    return {
        "o": o, "h": h, "l": l, "c": c, "v": v, "vwap": vwap,
        "atr": np.nan_to_num(atr.to_numpy(float), nan=float(np.nanmean(h - l)) if len(h) else 0.0),
        "times": [t.time() for t in day.index], "index": day.index,
        "orh": float(h[:n_or].max()) if n_or else np.nan, "orl": float(l[:n_or].min()) if n_or else np.nan,
        "pdh": levels["pdh"] if levels else np.nan, "pdl": levels["pdl"] if levels else np.nan,
        "pdc": levels["pdc"] if levels else np.nan,
    }


def _finish(d, i, setup, side, sl):
    entry = d["c"][i]
    min_risk = max(0.5 * d["atr"][i], entry * 0.0015)
    risk = abs(entry - sl)
    if risk < min_risk:
        sl = entry - side * min_risk
        risk = min_risk
    if side * (entry - sl) <= 0 or risk / entry * 100 > config.MAX_RISK_PCT_OF_PRICE:
        return None
    return {"setup": setup, "side": side, "i": i, "entry": round(entry, 2), "sl": round(float(sl), 2),
            "risk": float(risk)}


def detect_at(d, i):
    """Bar i var kontte setups trigger zale (fakta 'fresh cross', mhanje aatach ghadlela)."""
    if i < 1 or d["times"][i] > _last:
        return []
    o, h, l, c, vw, atr = d["o"], d["h"], d["l"], d["c"], d["vwap"], d["atr"]
    out = []

    # 1) ORB
    if i >= OR_BARS:
        orh, orl = d["orh"], d["orl"]
        mid = (orh + orl) / 2
        if c[i] > orh >= c[i - 1]:
            sl = orl if (c[i] - orl) / c[i] * 100 <= 1.2 else mid
            out.append(_finish(d, i, "ORB", +1, sl))
        elif c[i] < orl <= c[i - 1]:
            sl = orh if (orh - c[i]) / c[i] * 100 <= 1.2 else mid
            out.append(_finish(d, i, "ORB", -1, sl))

    # 2) Previous day high / low break
    if not np.isnan(d["pdh"]):
        if c[i] > d["pdh"] >= c[i - 1]:
            out.append(_finish(d, i, "PDH", +1, min(l[i], l[i - 1])))
        elif c[i] < d["pdl"] <= c[i - 1]:
            out.append(_finish(d, i, "PDH", -1, max(h[i], h[i - 1])))

    # 3) VWAP pullback (trend chya dishene)
    if i >= 6:
        above = np.mean(c[: i + 1] > vw[: i + 1])
        rising, falling = vw[i] > vw[i - 6], vw[i] < vw[i - 6]
        if above >= 0.7 and rising and l[i] <= vw[i] * 1.001 and c[i] > vw[i] and c[i] > o[i]:
            out.append(_finish(d, i, "VWAP", +1, min(l[i], l[i - 1]) - 0.1 * atr[i]))
        elif above <= 0.3 and falling and h[i] >= vw[i] * 0.999 and c[i] < vw[i] and c[i] < o[i]:
            out.append(_finish(d, i, "VWAP", -1, max(h[i], h[i - 1]) + 0.1 * atr[i]))

    # 4) Flag: pole (6 candles) + flag (4 candles) + break
    if i >= 10:
        pole_l, pole_h = l[i - 10:i - 4].min(), h[i - 10:i - 4].max()
        fh, fl = h[i - 4:i].max(), l[i - 4:i].min()
        up_pole = h[i - 10:i - 4].argmax() > l[i - 10:i - 4].argmin()
        pole = pole_h - pole_l
        if pole >= 2.5 * atr[i] and (fh - fl) <= 0.5 * pole:
            if up_pole and fl >= pole_h - 0.5 * pole and c[i] > fh >= c[i - 1]:
                out.append(_finish(d, i, "FLAG", +1, fl))
            elif not up_pole and fh <= pole_l + 0.5 * pole and c[i] < fl <= c[i - 1]:
                out.append(_finish(d, i, "FLAG", -1, fh))
    return [s for s in out if s]


def scan_session(d):
    """Purna session madhe pratyek (setup, disha) cha PAHILA signal."""
    seen, sigs = set(), []
    for i in range(len(d["c"])):
        for s in detect_at(d, i):
            k = (s["setup"], s["side"])
            if k not in seen:
                seen.add(k)
                sigs.append(s)
    return sigs


def outcome(d, s, session_done):
    """Signal nantar kay zala: T1 / SL / EOD (divas sampla) / OPEN (chalu)."""
    side, entry, risk = s["side"], s["entry"], s["risk"]
    sl, t1 = entry - side * risk, entry + side * risk * config.T1_R
    best = 0.0
    for j in range(s["i"] + 1, len(d["c"])):
        hi, lo = d["h"][j], d["l"][j]
        fav = (hi - entry) if side > 0 else (entry - lo)
        best = max(best, fav / risk)
        if (lo <= sl) if side > 0 else (hi >= sl):
            return {"status": "SL", "r": -1.0, "mfe": round(best, 2)}
        if (hi >= t1) if side > 0 else (lo <= t1):
            return {"status": "T1", "r": config.T1_R, "mfe": round(best, 2)}
    last = d["c"][-1]
    r = side * (last - entry) / risk
    return {"status": "EOD" if session_done else "OPEN", "r": round(float(r), 2), "mfe": round(best, 2)}
