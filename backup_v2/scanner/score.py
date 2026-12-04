"""
Score 0-100 = Trend 25 + Volume 20 + Relative Strength 20 + Setup 20 + Room (RR) 15.
Score mhanje "kiti changla disto", nafa honar yachi hami NAHI. Hami sathi Time Machine bagha.
"""
import math

import numpy as np

from . import config
from .setups import SETUP_BASE


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


def rvol_at(day_v, prev_days_v, i):
    """Aajcha volume (suruvatipasun bar i paryant) / magchya divsancha tyach veliparyantcha sarasari."""
    cur = float(np.sum(day_v[: i + 1]))
    base = [float(np.sum(v[: i + 1])) for v in prev_days_v if len(v) > i]
    base = [b for b in base if b > 0]
    return cur / (sum(base) / len(base)) if base else 1.0


def score_signal(sig, d, ctx):
    side, i, entry, risk = sig["side"], sig["i"], sig["entry"], sig["risk"]
    c, vw, v, atr = d["c"], d["vwap"], d["v"], d["atr"]
    parts = {}

    # --- Trend (25): daily range madhe kuthe + VWAP chya kontya bajula ---
    pos = ctx.get("range_pos", 0.5)
    t = 12 * (pos if side > 0 else 1 - pos)
    t += 7 if side * (c[i] - vw[i]) > 0 else 0
    ref = vw[max(0, i - 6)]
    t += 6 if side * (vw[i] - ref) > 0 else 0
    parts["trend"] = _clip(t, 0, 25)

    # --- Volume (20): RVOL + signal candle cha volume ---
    rv = rvol_at(v, ctx.get("prev_vols", []), i)
    vs = 0 if rv < 0.8 else 6 if rv < 1.2 else 10 if rv < 1.6 else 13 if rv < 2.5 else 16
    avg20 = float(np.mean(v[max(0, i - 20):i])) if i > 0 else 0
    bar_x = v[i] / avg20 if avg20 > 0 else 1
    vs += 4 if bar_x >= 2 else 2 if bar_x >= 1.5 else 0
    parts["volume"] = _clip(vs, 0, 20)

    # --- Relative strength vs Nifty (20) ---
    pdc = d["pdc"]
    stock_chg = (c[i] / pdc - 1) * 100 if pdc and not math.isnan(pdc) else 0.0
    nifty_chg = ctx.get("nifty_chg_at", lambda ts: 0.0)(d["index"][i])
    rs = side * (stock_chg - nifty_chg)
    parts["rs"] = _clip(10 + rs * 8, 0, 20)

    # --- Setup quality (20) ---
    q = SETUP_BASE.get(sig["setup"], 12)
    if ctx.get("nr7") or ctx.get("inside"):
        q += 3
    gap = ctx.get("gap_pct", 0)
    if side * gap > 0.3:
        q += 2
    if abs(c[i] - vw[i]) > 2.5 * max(atr[i], 1e-9):
        q -= 4  # khup tanlela (extended)
    parts["setup"] = _clip(q, 0, 20)

    # --- Room / RR (15): pudhchya virodhi level paryant kiti R jaga ---
    levels = [d["pdh"], d["pdl"], d["orh"], d["orl"], ctx.get("hi52"), ctx.get("lo52")]
    if i > 0:
        levels += [float(np.max(d["h"][:i])), float(np.min(d["l"][:i]))]
    ahead = [(lv - entry) * side for lv in levels
             if lv is not None and not math.isnan(lv) and (lv - entry) * side > 0.05 * risk]
    room = min(ahead) / risk if ahead else 3.5
    parts["room"] = 15 if room >= 3 else 12 if room >= 2 else 9 if room >= 1.5 else 5 if room >= 1 else 1

    total = int(round(sum(parts.values())))
    return total, {k: round(float(x), 1) for k, x in parts.items()}, {
        "rvol": round(rv, 2), "rs": round(rs, 2), "room_r": round(room, 2),
        "chg": round(stock_chg, 2),
    }


def trade_plan(sig, capital=None, risk_pct=None):
    capital = capital or config.CAPITAL
    risk_pct = risk_pct or config.RISK_PCT
    side, entry, risk = sig["side"], sig["entry"], sig["risk"]
    qty = int((capital * risk_pct / 100) // risk) if risk > 0 else 0
    qty = min(qty, int((capital * config.LEVERAGE) // entry)) if entry > 0 else 0
    return {
        "entry": entry, "sl": round(entry - side * risk, 2),
        "t1": round(entry + side * risk * config.T1_R, 2), "t2": round(entry + side * risk * config.T2_R, 2),
        "risk_ps": round(risk, 2), "risk_pct": round(risk / entry * 100, 2), "qty": qty,
        "risk_amt": round(qty * risk, 0),
    }
