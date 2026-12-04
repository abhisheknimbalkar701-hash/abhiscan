"""
Strategy settings, editable from the dashboard (Setup tab). Saved in settings.json.

Two profiles:
  live      -> today's scan, paper trading (and live broker data)
  backtest  -> the 60-day backtest only
Stocks and Index Options each have their own entry rule: "X of N setups agree".
"""
import copy
import json
import logging
import threading

from . import config

log = logging.getLogger("settings")
PATH = config.BASE_DIR / "settings.json"
ALL_SETUPS = ["ORB", "PDH", "VWAP", "FLAG"]
PROFILES = ("live", "backtest")

DEFAULTS = {
    "active_broker": "auto",         # auto / alice / dhan / kotak / yahoo
    # stocks
    "stocks_enabled": True,
    "stock_min_setups": 1,           # X in "X / N setups agree" (same direction, within 60 min)
    "stock_setups": list(ALL_SETUPS),
    "stock_min_score": config.PAPER_MIN_SCORE,
    "stock_risk_pct": config.RISK_PCT,   # % of capital at risk per stock trade -> decides qty
    # index options
    "options_enabled": True,
    "opt_min_setups": 2,
    "opt_setups": list(ALL_SETUPS),
    "option_indices": ["NIFTY", "BANKNIFTY"],
    "strike_shift": 0,               # +1 = 1 ITM, 0 = ATM, -1 = 1 OTM
    "opt_risk_pct": 5.0,             # % of capital at risk per option trade -> decides lots
    "opt_max_lots": 10,              # upper cap on lots per trade
    "opt_max_trades": 2,             # per index per day
    "opt_daily_loss": 3000,          # ₹, options book
}
_lock = threading.Lock()
_cache = None


def _validate(d):
    if d.get("active_broker") not in ("auto", "alice", "dhan", "kotak", "yahoo"):
        d["active_broker"] = "auto"
    for book in ("stock", "opt"):
        sel = [s for s in ALL_SETUPS if s in (d.get(f"{book}_setups") or [])] or list(ALL_SETUPS)
        d[f"{book}_setups"] = sel
        d[f"{book}_min_setups"] = max(1, min(len(sel), int(d.get(f"{book}_min_setups", 1))))
    d["stock_min_score"] = max(0, min(100, int(d.get("stock_min_score", 70))))
    d["stock_risk_pct"] = max(0.25, min(10.0, float(d.get("stock_risk_pct", config.RISK_PCT))))
    d["option_indices"] = [s for s in ("NIFTY", "BANKNIFTY") if s in (d.get("option_indices") or [])]
    d["strike_shift"] = max(-2, min(2, int(d.get("strike_shift", 0))))
    d["opt_risk_pct"] = max(0.5, min(10.0, float(d.get("opt_risk_pct", 5.0))))
    d["opt_max_lots"] = max(1, min(20, int(d.get("opt_max_lots", 10))))
    d["opt_max_trades"] = max(1, min(10, int(d.get("opt_max_trades", 2))))
    d["opt_daily_loss"] = max(0, float(d.get("opt_daily_loss", 3000)))
    d["stocks_enabled"] = bool(d.get("stocks_enabled", True))
    d["options_enabled"] = bool(d.get("options_enabled", True))
    return d


def _migrate(saved):
    if "min_setups" in saved:
        saved.setdefault("stock_min_setups", saved["min_setups"])
        saved.setdefault("opt_min_setups", saved["min_setups"])
    if "setups" in saved:
        saved.setdefault("stock_setups", saved["setups"])
        saved.setdefault("opt_setups", saved["setups"])
    return {k: v for k, v in saved.items() if k in DEFAULTS}


def _load_all():
    global _cache
    if _cache is not None:
        return _cache
    data = {p: copy.deepcopy(DEFAULTS) for p in PROFILES}
    if PATH.exists():
        try:
            saved = json.loads(PATH.read_text(encoding="utf-8"))
            if isinstance(saved.get("live"), dict):
                for p in PROFILES:
                    data[p].update(_migrate(dict(saved.get(p) or saved["live"])))
            else:
                flat = _migrate(saved)
                for p in PROFILES:
                    data[p].update(flat)
        except Exception as exc:
            log.warning("settings.json read failed (%s), using defaults", exc)
    _cache = {p: _validate(data[p]) for p in PROFILES}
    return _cache


def load(profile="live"):
    profile = profile if profile in PROFILES else "live"
    with _lock:
        return copy.deepcopy(_load_all()[profile])


def load_all():
    with _lock:
        return copy.deepcopy(_load_all())


def for_mode(mode):
    return load("backtest" if mode == "backtest" else "live")


def save(new, profile="live"):
    profile = profile if profile in PROFILES else "live"
    with _lock:
        all_p = _load_all()
        cur = copy.deepcopy(all_p[profile])
        cur.update({k: v for k, v in (new or {}).items() if k in DEFAULTS})
        all_p[profile] = _validate(cur)
        if "active_broker" in (new or {}):
            all_p["backtest"]["active_broker"] = all_p[profile]["active_broker"]
            all_p["live"]["active_broker"] = all_p[profile]["active_broker"]
        PATH.write_text(json.dumps(all_p, indent=2), encoding="utf-8")
        return copy.deepcopy(all_p[profile])


def copy_profile(src, dst):
    src = src if src in PROFILES else "live"
    dst = dst if dst in PROFILES else "backtest"
    with _lock:
        all_p = _load_all()
        all_p[dst] = copy.deepcopy(all_p[src])
        PATH.write_text(json.dumps(all_p, indent=2), encoding="utf-8")
        return copy.deepcopy(all_p[dst])
