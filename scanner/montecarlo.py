"""
Time Machine 2.0: Monte Carlo.
Stock chya gelya ~40 divsanchya TYACH VELECHYA 5-min candles random pane nivdun,
signal nantarcha urlela divas 10,000 vela "khelto". Mag kiti vela T1 aadhi, kiti vela SL aadhi
ani kiti vela donhi nahi (square-off paryant) he sangto.

He bhavishya nahi. Fakta "ya stock chi sadharan halchal pahta, ha plan kasa vagel" yacha andaj.
"""
import hashlib
from datetime import time

import numpy as np

from . import config

SLOTS = 75  # 09:15 - 15:25
_sq = time(*map(int, config.SQUARE_OFF.split(":")))
SQ_SLOT = ((_sq.hour * 60 + _sq.minute) - 555) // 5


def slot_of(ts):
    return ((ts.hour * 60 + ts.minute) - 555) // 5


def build_day_rows(df):
    """Precompute per-day (date, ret, hx, lx) arrays once per stock."""
    if df is None or df.empty:
        return []
    rows = []
    for dday, g in df.groupby(df.index.date):
        if len(g) < 60:
            continue
        ret = np.full(SLOTS, np.nan, np.float32)
        hx = np.full(SLOTS, np.nan, np.float32)
        lx = np.full(SLOTS, np.nan, np.float32)
        prev = None
        for ts, o, h, l, c in zip(g.index, g.Open.to_numpy(), g.High.to_numpy(), g.Low.to_numpy(), g.Close.to_numpy()):
            s = slot_of(ts)
            if not 0 <= s < SLOTS:
                continue
            base = prev if prev else o
            if base > 0:
                ret[s], hx[s], lx[s] = c / base - 1, h / base - 1, l / base - 1
            prev = c
        rows.append((dday, ret, hx, lx))
    return rows


def hist_from_rows(day_rows, before_date, max_days=None):
    max_days = max_days or config.MC_HISTORY_DAYS
    rows = [r for r in day_rows if r[0] < before_date][-max_days:]
    if len(rows) < config.MC_MIN_DAYS:
        return None
    R = np.nan_to_num(np.stack([r[1] for r in rows]), nan=0.0)
    H = np.nan_to_num(np.stack([r[2] for r in rows]), nan=0.0)
    L = np.nan_to_num(np.stack([r[3] for r in rows]), nan=0.0)
    return R, np.maximum(H, R).clip(min=0), np.minimum(L, R).clip(max=0)


def build_hist(df, before_date, max_days=None):
    """(ret, hi_ex, lo_ex) arrays, shape (divas, 75). ret = close/aadhicha close - 1."""
    return hist_from_rows(build_day_rows(df), before_date, max_days=max_days)


def simulate(hist, signal_slot, side, entry, sl, t1, n=None, seed_key=""):
    """Signal candle nantar pasun square-off paryant n vela. % parat karto."""
    if hist is None:
        return None
    n = n or config.MC_SIMS
    R, H, L = hist
    start, end = signal_slot + 1, SQ_SLOT
    if end < start:
        return None
    slots = np.arange(start, end + 1)
    seed = int(hashlib.md5(str(seed_key).encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, R.shape[0], size=(n, len(slots)))
    r, hx, lx = R[pick, slots], H[pick, slots], L[pick, slots]
    closes = entry * np.cumprod(1 + r, axis=1)
    prev = np.concatenate([np.full((n, 1), entry), closes[:, :-1]], axis=1)
    hi, lo = prev * (1 + hx), prev * (1 + lx)
    if side > 0:
        hit_sl, hit_t1 = lo <= sl, hi >= t1
    else:
        hit_sl, hit_t1 = hi >= sl, lo <= t1
    big = len(slots) + 1
    first_sl = np.where(hit_sl.any(1), hit_sl.argmax(1), big)
    first_t1 = np.where(hit_t1.any(1), hit_t1.argmax(1), big)
    sl_first = (first_sl <= first_t1) & (first_sl < big)   # ekach candle = SL (surakshit)
    t1_first = first_t1 < first_sl
    risk = abs(entry - sl)
    r_end = side * (closes[:, -1] - entry) / risk if risk else np.zeros(n)
    sim_r = np.where(t1_first, config.T1_R, np.where(sl_first, -1.0, r_end))
    t1_pct = round(float(t1_first.mean() * 100), 1)
    sl_pct = round(float(sl_first.mean() * 100), 1)
    none_pct = round(max(0.0, 100.0 - t1_pct - sl_pct), 1)
    return {
        "t1_pct": t1_pct, "sl_pct": sl_pct, "none_pct": none_pct,
        "exp_r": round(float(sim_r.mean()), 2),
        "days": int(R.shape[0]), "bars": int(len(slots)), "n": int(n),
    }
