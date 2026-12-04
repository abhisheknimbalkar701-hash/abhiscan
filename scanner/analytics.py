"""
Performance Lab: paper trading journal analysis (stocks + index options).
Reads journal/<mode>/paper/*.csv, journal/<mode>/calls/*.csv, journal/<mode>/options/*.csv.
"""
import csv
from collections import Counter, defaultdict
from datetime import date

from . import config

NUM = {
    "strike", "dte", "spot_entry", "sl_index", "t1_index", "t2_index", "iv", "entry_prem",
    "sl_prem", "t1_prem", "t2_prem", "t1_hit", "lots", "ltp",
    "avg_exit_prem", "prem_ret_pct", "rule", "confluence", "conflict", "score", "trend", "volume", "rs_pts",
    "setup_pts", "room_pts", "rvol", "rs_vs_nifty", "room_r", "signal_price", "entry", "slippage", "sl",
    "t1", "t2", "qty", "risk_amt", "avg_exit", "gross_pnl", "charges", "net_pnl", "r_multiple", "mfe_r",
    "mae_r", "hold_min", "nifty_chg", "vix", "sector_chg", "mc_t1", "mc_sl", "mc_exp_r", "r",
}

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _num(v):
    if v in ("", None):
        return None
    try:
        return float(v)
    except ValueError:
        return v


def load(kind, mode):
    modes = ["backtest", "live"] if mode == "all" else [mode]
    rows = []
    for m in modes:
        for p in sorted((config.JOURNAL_DIR / m / kind).glob("*.csv")):
            with open(p, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    rows.append({k: (_num(v) if k in NUM else v) for k, v in r.items()})
    if mode == "all":  # prefer live if same date exists in both
        live_days = {r["date"] for r in rows if r.get("mode") == "live"}
        rows = [r for r in rows if r.get("mode") == "live" or r["date"] not in live_days]
    return rows


def stats(trades):
    n = len(trades)
    if not n:
        return {"n": 0}
    pnl = [t["net_pnl"] for t in trades]
    rr = [t["r_multiple"] for t in trades]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p < 0]
    gw, gl = sum(wins), -sum(losses)
    return {
        "n": n, "win_pct": round(len(wins) / n * 100, 1), "net": round(sum(pnl), 0),
        "avg_r": round(sum(rr) / n, 2), "total_r": round(sum(rr), 1),
        "pf": round(gw / gl, 2) if gl else None,
        "avg_win": round(gw / len(wins), 0) if wins else 0, "avg_loss": round(-gl / len(losses), 0) if losses else 0,
    }


def _bucket(trades, keyfn, order=None):
    g = defaultdict(list)
    for t in trades:
        k = keyfn(t)
        if k is not None:
            g[k].append(t)
    keys = order if order else sorted(g)
    return [{"k": k, **stats(g[k])} for k in keys if k in g]


def _score_band(s):
    s = s or 0
    return "85+" if s >= 85 else "80-84" if s >= 80 else "75-79" if s >= 75 else "70-74"


def _call_score_band(s):
    s = s or 0
    return "85+" if s >= 85 else "75-84" if s >= 75 else "65-74" if s >= 65 else "<65"


def _time_band(t):
    h, m = map(int, t.split(":"))
    x = h * 60 + m
    return ("09:15-10:00" if x < 600 else "10:00-11:00" if x < 660 else "11:00-12:30" if x < 750
            else "12:30-14:00" if x < 840 else "14:00+")


def _mc_band(v):
    if v is None:
        return "No MC"
    return "T1 ≥ 50%" if v >= 50 else "T1 35-50%" if v >= 35 else "T1 < 35%"


def _rvol_band(v):
    v = v or 0
    return "RVOL ≥ 2" if v >= 2 else "RVOL 1.2-2" if v >= 1.2 else "RVOL < 1.2"


def _norm_reason(r):
    if not r:
        return None
    if r.startswith("Score"):
        return "Score below minimum"
    if r.startswith("Setups"):
        return "Not enough setups"
    if r.startswith("Risk Guard: Room"):
        return "Risk Guard: Room"
    if r.startswith("Risk Guard: Conflict:"):
        return "Risk Guard: Conflict"
    if r.startswith("Risk Guard: SL "):
        return "Risk Guard: SL > max"
    if r.startswith("Risk Guard: Time "):
        return "Risk Guard: Time"
    return r


def _call_stats(calls):
    n = len(calls)
    if not n:
        return {"n": 0, "win_pct": 0, "avg_r": 0, "t1_pct": 0}
    rr = [c.get("r") or 0 for c in calls]
    t1 = sum(c.get("status") == "T1" for c in calls)
    return {
        "n": n, "win_pct": round(sum(x > 0 for x in rr) / n * 100, 1),
        "avg_r": round(sum(rr) / n, 2), "t1_pct": round(t1 / n * 100, 1),
    }


def _call_bucket(calls, keyfn, order=None):
    g = defaultdict(list)
    for c in calls:
        k = keyfn(c)
        if k is not None:
            g[k].append(c)
    keys = order if order else sorted(g)
    return [{"k": k, **_call_stats(g[k])} for k in keys if k in g]


def report(mode="backtest", from_date=None, to_date=None):
    trades = [t for t in load("paper", mode) if t.get("status") == "CLOSED"]
    calls = load("calls", mode)
    if from_date:
        trades = [t for t in trades if t["date"] >= from_date]
        calls = [c for c in calls if c["date"] >= from_date]
    if to_date:
        trades = [t for t in trades if t["date"] <= to_date]
        calls = [c for c in calls if c["date"] <= to_date]
    if not trades:
        return {"book": "stocks", "summary": {"n": 0}, "curve": [], "daily": [], "by": {}, "calls": {}, "blocked": [], "trades": []}

    trades.sort(key=lambda t: (t["date"], t["entry_time"], t["trade_id"]))
    eq, peak, max_dd = 0.0, 0.0, 0.0
    streak, max_streak = 0, 0
    curve, by_day = [], defaultdict(float)
    for t in trades:
        pnl = t["net_pnl"]
        eq += pnl
        peak = max(peak, eq)
        dd = eq - peak
        max_dd = min(max_dd, dd)
        streak = streak + 1 if pnl < 0 else 0
        max_streak = max(max_streak, streak)
        curve.append({"d": t["date"], "id": t["trade_id"], "eq": round(eq, 0), "dd": round(dd, 0)})
        by_day[t["date"]] += pnl

    daily = [{"d": d, "pnl": round(p, 0)} for d, p in sorted(by_day.items())]
    base = stats(trades)
    base.update({
        "max_dd": round(max_dd, 0), "days": len(daily),
        "green_days": sum(x["pnl"] > 0 for x in daily),
        "charges": round(sum(t["charges"] for t in trades), 0),
        "max_loss_streak": max_streak,
        "avg_hold": round(sum(t.get("hold_min") or 0 for t in trades) / len(trades), 1),
        "capital": config.CAPITAL,
        "ret_pct": round(eq / config.CAPITAL * 100, 1),
    })

    by = {
        "Setup combo": _bucket(trades, lambda t: t.get("setups")),
        "Confluence": _bucket(trades, lambda t: f"{int(t['confluence'])}/4", ["1/4", "2/4", "3/4", "4/4"]),
        "Score": _bucket(trades, lambda t: _score_band(t.get("score")), ["70-74", "75-79", "80-84", "85+"]),
        "Direction": _bucket(trades, lambda t: t.get("side"), ["BUY", "SELL"]),
        "Entry time": _bucket(trades, lambda t: _time_band(t["entry_time"]),
                              ["09:15-10:00", "10:00-11:00", "11:00-12:30", "12:30-14:00", "14:00+"]),
        "Monte Carlo": _bucket(trades, lambda t: _mc_band(t.get("mc_t1")),
                               ["T1 ≥ 50%", "T1 35-50%", "T1 < 35%", "No MC"]),
        "RVOL": _bucket(trades, lambda t: _rvol_band(t.get("rvol")), ["RVOL ≥ 2", "RVOL 1.2-2", "RVOL < 1.2"]),
        "Exit": _bucket(trades, lambda t: t.get("exit_reason")),
        "Sector": sorted(_bucket(trades, lambda t: t.get("sector")), key=lambda x: -x["net"]),
        "Weekday": _bucket(trades, lambda t: WEEKDAYS[date.fromisoformat(t["date"]).weekday()], WEEKDAYS[:5]),
    }

    calls_an = {
        "Confluence": _call_bucket(calls, lambda c: f"{int(c.get('confluence') or 1)}/4", ["1/4", "2/4", "3/4", "4/4"]),
        "Score": _call_bucket(calls, lambda c: _call_score_band(c.get("score")), ["<65", "65-74", "75-84", "85+"]),
        "Conflict": _call_bucket(calls, lambda c: "Conflict" if c.get("conflict") else "Clean", ["Clean", "Conflict"]),
    }

    blk = Counter(_norm_reason(c.get("paper_reason")) for c in calls
                  if c.get("paper_status") in ("SKIP", "BLOCK") and c.get("paper_reason"))
    blocked = [{"k": k, "n": n} for k, n in blk.most_common(10)]

    return {
        "book": "stocks", "summary": base, "curve": curve, "daily": daily, "by": by,
        "calls": calls_an, "blocked": blocked, "trades": list(reversed(trades)),
    }


# ===================== index options =====================
def options_report(mode="backtest", rule=None, from_date=None, to_date=None):
    from . import settings
    rule = rule or settings.for_mode(mode)["opt_min_setups"]
    rows = [t for t in load("options", mode) if t.get("status") == "CLOSED"]
    if from_date:
        rows = [t for t in rows if t["date"] >= from_date]
    if to_date:
        rows = [t for t in rows if t["date"] <= to_date]
    for t in rows:
        t["rule"] = int(float(t["rule"])) if t.get("rule") not in (None, "") else 1
        t["dte"] = float(t.get("dte") or 0)
    rows.sort(key=lambda t: (t["date"], t["entry_time"]))
    sel = [t for t in rows if t["rule"] == rule]

    compare = []
    for ix in ("NIFTY", "BANKNIFTY", "Both"):
        for r in (1, 2, 3, 4):
            sub = [t for t in rows if t["rule"] == r and (ix == "Both" or t["index"] == ix)]
            compare.append({"index": ix, "rule": r, **stats(sub)})

    if not sel:
        return {"book": "options", "summary": {"n": 0, "rule": rule}, "compare": compare,
                "curve": [], "daily": [], "by": {}, "trades": []}

    eq, peak, max_dd, curve, by_day = 0.0, 0.0, 0.0, [], defaultdict(float)
    for t in sel:
        pnl = t["net_pnl"]
        eq += pnl
        peak = max(peak, eq)
        max_dd = min(max_dd, eq - peak)
        curve.append({"d": t["date"], "id": t["trade_id"], "eq": round(eq, 0), "dd": round(eq - peak, 0)})
        by_day[t["date"]] += pnl

    daily = [{"d": d, "pnl": round(p, 0)} for d, p in sorted(by_day.items())]
    base = stats(sel)
    est_n = sum(t.get("premium_source") == "est" for t in sel)
    base.update({
        "max_dd": round(max_dd, 0), "days": len(daily),
        "green_days": sum(x["pnl"] > 0 for x in daily),
        "charges": round(sum(t["charges"] for t in sel), 0),
        "rule": rule, "est_share": round(est_n / len(sel) * 100),
    })

    def dte_band(d):
        return "0-1 DTE" if d <= 1 else "2-4 DTE" if d <= 4 else "5+ DTE"

    by = {
        "Index": _bucket(sel, lambda t: t.get("index"), ["NIFTY", "BANKNIFTY"]),
        "Setup combo": _bucket(sel, lambda t: t.get("setups")),
        "Direction": _bucket(sel, lambda t: t.get("side"), ["BUY", "SELL"]),
        "Entry time": _bucket(sel, lambda t: _time_band(t["entry_time"]),
                              ["09:15-10:00", "10:00-11:00", "11:00-12:30", "12:30-14:00", "14:00+"]),
        "Exit": _bucket(sel, lambda t: t.get("exit_reason")),
        "Days to expiry": _bucket(sel, lambda t: dte_band(t.get("dte") or 0), ["0-1 DTE", "2-4 DTE", "5+ DTE"]),
        "Weekday": _bucket(sel, lambda t: WEEKDAYS[date.fromisoformat(t["date"]).weekday()], WEEKDAYS[:5]),
    }

    return {
        "book": "options", "summary": base, "compare": compare, "curve": curve,
        "daily": daily, "by": by, "trades": list(reversed(sel)),
    }
