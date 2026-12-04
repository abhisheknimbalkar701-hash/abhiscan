"""
Time Machine: "Hach setup ya stock var gelya ~60 divasat kiti vela ala ani kay zala?"
Live scan madhla ekach detector vaparto. Kharch (brokerage + slippage) vajaa karun nikal.
"""
import logging
from datetime import date

import numpy as np
import pandas as pd

from . import config
from .setups import atr_series, outcome, prepare_day, scan_session

log = logging.getLogger("timemachine")
_cache = {}


def _daily_levels(intr):
    day = intr.groupby(intr.index.date).agg(High=("High", "max"), Low=("Low", "min"), Close=("Close", "last"))
    lv, prev = {}, None
    for d, row in day.iterrows():
        if prev is not None:
            lv[d] = {"pdh": prev.High, "pdl": prev.Low, "pdc": prev.Close}
        prev = row
    return lv


def history_trades(intr, setup=None, side=None, skip_last_day=True):
    """Sagle juna signals + tyancha nikal (R madhe, kharch vajaa)."""
    if intr is None or len(intr) < 100:
        return []
    atr = atr_series(intr)
    levels = _daily_levels(intr)
    days = sorted(set(intr.index.date))
    if skip_last_day:
        days = days[:-1]
    trades = []
    for dday in days:
        if dday not in levels:
            continue
        mask = intr.index.date == dday
        day = intr[mask]
        if len(day) < 20:
            continue
        d = prepare_day(day, levels[dday], atr[mask])
        for s in scan_session(d):
            if (setup and s["setup"] != setup) or (side and s["side"] != side):
                continue
            res = outcome(d, s, session_done=True)
            cost_r = s["entry"] * config.COST_PCT_ROUNDTRIP / 100 / s["risk"]
            trades.append({
                "date": dday.isoformat(), "time": d["times"][s["i"]].strftime("%H:%M"),
                "setup": s["setup"], "side": s["side"], "status": res["status"],
                "r": round(res["r"] - cost_r, 2),
            })
    return trades


def summarize(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0, "enough": False}
    r = np.array([t["r"] for t in trades])
    wins = int((r > 0).sum())
    return {
        "n": n, "enough": n >= config.TM_MIN_SAMPLES,
        "win_pct": round(wins / n * 100, 1), "avg_r": round(float(r.mean()), 2),
        "total_r": round(float(r.sum()), 1), "t1_hits": sum(t["status"] == "T1" for t in trades),
        "sl_hits": sum(t["status"] == "SL" for t in trades),
        "best": round(float(r.max()), 2), "worst": round(float(r.min()), 2),
        "last": trades[-10:][::-1],
    }


def run(provider, symbol, setup, side, data=None):
    key = (symbol, setup, side, date.today())
    if key in _cache:
        return _cache[key]
    if data is None:
        data = provider.intraday([symbol], period=config.TM_DAYS).get(symbol)
    all_trades = history_trades(data)
    res = {
        "symbol": symbol, "setup": setup, "side": side,
        "days": len(set(data.index.date)) - 1 if data is not None else 0,
        "this": summarize([t for t in all_trades if t["setup"] == setup and t["side"] == side]),
        "all_setups": {f'{s}{"▲" if sd > 0 else "▼"}': summarize(
            [t for t in all_trades if t["setup"] == s and t["side"] == sd])
            for s in ("ORB", "PDH", "VWAP", "FLAG") for sd in (1, -1)},
    }
    for v in res["all_setups"].values():
        v.pop("last", None)
    _cache[key] = res
    return res


__all__ = ["run", "history_trades", "summarize", "pd"]
