"""
Alice Blue data (READ ONLY). This file never places, modifies or cancels orders.

Setup:  put your keys in  alice_blue.env  (same folder as app.py):
    ALICE_USER_ID=AB12345
    ALICE_API_KEY=your_api_key_here
Log in to Alice Blue web / app once each morning (Alice Blue requires it), then start the scanner.

If the file is empty, the key is wrong, or the API fails, the scanner automatically uses free Yahoo data.

How data is split (HybridProvider):
  Live   : today's 5-min candles for stocks + NIFTY / BANKNIFTY / VIX, option premiums -> Alice Blue
  History: 60-day 5-min (backtest), 1-year daily                                      -> Yahoo (free)
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pandas as pd

from . import config
from .data import IST, YahooProvider, now_ist

log = logging.getLogger("alice")
ENV_PATH = config.BASE_DIR / "alice_blue.env"
INDEX_NAMES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "VIX": "INDIA VIX"}
_TEMPLATE = """# Alice Blue API (data only - the scanner never sends orders)
# 1) Alice Blue ANT web -> Apps / API -> create API key
# 2) Fill both lines below, save, then press "Reconnect" on the dashboard Setup tab (or restart)
# 3) Log in to Alice Blue web/app once every morning before starting the scanner
# Leave empty to use free Yahoo data.
ALICE_USER_ID=
ALICE_API_KEY=
"""


def read_keys():
    if not ENV_PATH.exists():
        try:
            ENV_PATH.write_text(_TEMPLATE, encoding="utf-8")
        except OSError:
            pass
        return None, None
    vals = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip().upper()] = v.strip().strip('"').strip("'")
    uid, key = vals.get("ALICE_USER_ID") or None, vals.get("ALICE_API_KEY") or None
    return uid, key


def _to_df(raw):
    """pya3 get_historical -> DataFrame(Open, High, Low, Close, Volume) in IST."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        if str(raw.get("stat", "")).lower().startswith("not"):
            raise RuntimeError(raw.get("emsg") or raw.get("message") or "Alice Blue: no data")
        raw = raw.get("result") or raw.get("data") or []
    df = raw if isinstance(raw, pd.DataFrame) else pd.DataFrame(raw)
    if df.empty:
        return None
    cols = {c.lower(): c for c in df.columns}
    tcol = next((cols[k] for k in ("datetime", "time", "date", "timestamp") if k in cols), None)
    if tcol is None:
        raise RuntimeError("Alice Blue: unknown data format")
    out = pd.DataFrame({
        "Open": pd.to_numeric(df[cols["open"]], errors="coerce"),
        "High": pd.to_numeric(df[cols["high"]], errors="coerce"),
        "Low": pd.to_numeric(df[cols["low"]], errors="coerce"),
        "Close": pd.to_numeric(df[cols["close"]], errors="coerce"),
        "Volume": pd.to_numeric(df[cols["volume"]], errors="coerce") if "volume" in cols else 0.0,
    })
    idx = pd.to_datetime(df[tcol])
    out.index = idx.dt.tz_localize(IST) if idx.dt.tz is None else idx.dt.tz_convert(IST)
    out = out.dropna(subset=["Open", "High", "Low", "Close"]).sort_index()
    if out.empty:
        return None
    # Resample 1-min -> 5-min candles aligned to 09:15
    res = out.resample("5min", origin="start_day", offset="15min").agg({
        "Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum",
    }).dropna(subset=["Open", "High", "Low", "Close"])
    return res[~res.index.duplicated()]


class HybridProvider:
    name = "Alice Blue (live) + Yahoo (history)"

    def __init__(self, uid, api_key):
        from pya3 import Aliceblue
        self.uid = uid
        self.alice = Aliceblue(user_id=uid, api_key=api_key)
        sess = self.alice.get_session_id()
        if not isinstance(sess, dict) or not sess.get("sessionID"):
            raise RuntimeError(f"Alice Blue login failed: {sess}")
        for exch in ("NSE", "NFO"):
            try:
                self.alice.get_contract_master(exch)
            except Exception as exc:
                log.warning("Contract master %s failed: %s", exch, exc)
        self.yahoo = YahooProvider()
        self._inst_cache = {}
        self._opt_cache = {}

    def source_status(self):
        masked = (self.uid[:2] + "***") if len(self.uid) > 2 else "***"
        return {"source": "alice", "ok": True, "msg": f"Alice Blue connected ({masked}). Live data, no orders."}

    def _inst(self, exch, sym):
        k = (exch, sym)
        if k not in self._inst_cache:
            self._inst_cache[k] = self.alice.get_instrument_by_symbol(exch, sym)
        return self._inst_cache[k]

    def _hist_today(self, inst, indices=False):
        now = now_ist()
        start = datetime.combine(now.date(), datetime.min.time()) + timedelta(hours=9, minutes=15)
        end = now.to_pydatetime().replace(tzinfo=None)
        if end <= start:
            start -= timedelta(days=1)
        raw = self.alice.get_historical(inst, start, end, "1", indices)
        return YahooProvider._drop_partial(_to_df(raw))

    def intraday(self, symbols, period="5d"):
        if period != "5d":
            return self.yahoo.intraday(symbols, period)
        y = self.yahoo.intraday(symbols, period)

        def fetch_one(sym):
            try:
                inst = self._inst("NSE", sym)
                if inst:
                    return sym, self._hist_today(inst, indices=False)
            except Exception:
                pass
            return sym, None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, df in ex.map(fetch_one, symbols):
                if df is not None and not df.empty:
                    old = y.get(sym)
                    if old is not None and not old.empty:
                        old = old[old.index.date < df.index[-1].date()]
                        y[sym] = pd.concat([old, df]).sort_index()
                    else:
                        y[sym] = df
        return y

    def daily(self, symbols, period="1y"):
        return self.yahoo.daily(symbols, period)

    def indices(self, period="5d"):
        res = self.yahoo.indices(period)
        if period != "5d":
            return res
        for k, asym in INDEX_NAMES.items():
            try:
                inst = self._inst("NSE", asym)
                if not inst:
                    continue
                df = self._hist_today(inst, indices=True)
                if df is not None and not df.empty:
                    old = (res.get(k) or {}).get("intraday")
                    if old is not None and not old.empty:
                        old = old[old.index.date < df.index[-1].date()]
                        df = pd.concat([old, df]).sort_index()
                    res.setdefault(k, {})["intraday"] = df
            except Exception as exc:
                log.warning("Alice index %s failed, using Yahoo: %s", k, exc)
        return res

    def option_intraday(self, index, strike, expiry, opt_type):
        key = (index, int(strike), expiry, opt_type, date.today())
        if key in self._opt_cache:
            return self._opt_cache[key]
        try:
            inst = self.alice.get_instrument_for_fno(
                "NFO", index, expiry.strftime("%Y-%m-%d"), False, int(strike), opt_type == "CE"
            )
            if not inst:
                return None
            df = self._hist_today(inst, indices=False)
            self._opt_cache[key] = df
            return df
        except Exception as exc:
            log.debug("Alice option %s %s %s failed: %s", index, strike, opt_type, exc)
            return None


def write_keys(user_id, api_key):
    """Save keys from the dashboard into alice_blue.env (local file only)."""
    user_id = (user_id or "").strip()
    api_key = (api_key or "").strip()
    for v in (user_id, api_key):
        if any(c in v for c in "\r\n=#"):
            raise ValueError("Invalid characters in key")
    body = _TEMPLATE.replace("ALICE_USER_ID=\n", f"ALICE_USER_ID={user_id}\n").replace(
        "ALICE_API_KEY=\n", f"ALICE_API_KEY={api_key}\n"
    )
    ENV_PATH.write_text(body, encoding="utf-8")


def key_info():
    uid, key = read_keys()
    return {
        "has_key": bool(uid and key),
        "user_id": (uid[:2] + "*" * max(0, len(uid) - 4) + uid[-2:]) if uid else "",
        "key_hint": ("••••" + key[-4:]) if key and len(key) > 6 else "",
    }

