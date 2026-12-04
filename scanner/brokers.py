"""
Unified READ-ONLY broker data providers: Alice Blue, Dhan, and Kotak Neo.
Nothing in this module ever places, modifies, or cancels orders.

Credentials are stored locally in brokers.env (and alice_blue.env for backward compatibility).
All 3 providers use live 5-min candles + real option premiums from the broker, and free Yahoo
Finance for 60-day backtest history and 1-year daily bars. Any failure falls back to Yahoo.
"""
import csv
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pandas as pd
import requests

from . import alice, config
from .data import IST, YahooProvider, now_ist

log = logging.getLogger("brokers")
ENV_PATH = config.BASE_DIR / "brokers.env"

_FIELDS = {
    "alice": ("ALICE_USER_ID", "ALICE_API_KEY"),
    "dhan": ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"),
    "kotak": ("KOTAK_CONSUMER_KEY", "KOTAK_MOBILE", "KOTAK_UCC", "KOTAK_MPIN", "KOTAK_TOTP"),
}

_TEMPLATE = """# Broker API keys (READ ONLY - the scanner never sends orders)
# Saved locally on your PC. Never share this file.
ALICE_USER_ID=
ALICE_API_KEY=
DHAN_CLIENT_ID=
DHAN_ACCESS_TOKEN=
KOTAK_CONSUMER_KEY=
KOTAK_MOBILE=
KOTAK_UCC=
KOTAK_MPIN=
KOTAK_TOTP=
"""


def _parse_env(path):
    vals = {}
    if not path.exists():
        return vals
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip().upper()] = v.strip().strip('"').strip("'")
    return vals


def read_all_keys():
    if not ENV_PATH.exists():
        try:
            ENV_PATH.write_text(_TEMPLATE, encoding="utf-8")
        except OSError:
            pass
    vals = _parse_env(ENV_PATH)
    # Backward compatibility with alice_blue.env
    auid, akey = alice.read_keys()
    if auid and not vals.get("ALICE_USER_ID"):
        vals["ALICE_USER_ID"] = auid
    if akey and not vals.get("ALICE_API_KEY"):
        vals["ALICE_API_KEY"] = akey
    return vals


def write_broker_keys(broker, data):
    broker = (broker or "").lower()
    if broker not in _FIELDS:
        raise ValueError(f"Unknown broker: {broker}")
    vals = read_all_keys()
    for env_k in _FIELDS[broker]:
        v = (data.get(env_k) or "").strip()
        if any(c in v for c in "\r\n=#"):
            raise ValueError("Invalid characters in key")
        if data.get("clear"):
            vals[env_k] = ""
        elif v:
            vals[env_k] = v
    if broker == "alice":
        alice.write_keys(vals.get("ALICE_USER_ID", ""), vals.get("ALICE_API_KEY", ""))
    lines = ["# Broker API keys (READ ONLY - the scanner never sends orders)"]
    for b_fields in _FIELDS.values():
        for k in b_fields:
            lines.append(f"{k}={vals.get(k, '')}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _mask_id(v):
    if not v:
        return ""
    if len(v) <= 4:
        return "*" * len(v)
    return v[:2] + "*" * (len(v) - 4) + v[-2:]


def _mask_secret(v):
    if not v:
        return ""
    return ("••••" + v[-4:]) if len(v) > 6 else "••••"


def key_info():
    v = read_all_keys()
    return {
        "alice": {
            "has_key": bool(v.get("ALICE_USER_ID") and v.get("ALICE_API_KEY")),
            "user_id": _mask_id(v.get("ALICE_USER_ID", "")),
            "key_hint": _mask_secret(v.get("ALICE_API_KEY", "")),
        },
        "dhan": {
            "has_key": bool(v.get("DHAN_CLIENT_ID") and v.get("DHAN_ACCESS_TOKEN")),
            "client_id": _mask_id(v.get("DHAN_CLIENT_ID", "")),
            "key_hint": _mask_secret(v.get("DHAN_ACCESS_TOKEN", "")),
        },
        "kotak": {
            "has_key": bool(v.get("KOTAK_CONSUMER_KEY")),
            "ucc": _mask_id(v.get("KOTAK_UCC", "") or v.get("KOTAK_MOBILE", "")),
            "key_hint": _mask_secret(v.get("KOTAK_CONSUMER_KEY", "")),
        },
    }


def _merge_today(yahoo_df, today_df):
    if today_df is None or today_df.empty:
        return yahoo_df
    if yahoo_df is not None and not yahoo_df.empty:
        old = yahoo_df[yahoo_df.index.date < today_df.index[-1].date()]
        return pd.concat([old, today_df]).sort_index()
    return today_df


# ===================== DHAN v2 PROVIDER =====================
class DhanProvider:
    name = "Dhan (live) + Yahoo (history)"
    BASE = "https://api.dhan.co/v2"
    SCRIP_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"
    INDEX_IDS = {"NIFTY": "13", "BANKNIFTY": "25", "VIX": "21"}

    def __init__(self, client_id, access_token):
        self.client_id = client_id
        self.headers = {
            "Content-Type": "application/json",
            "access-token": access_token,
            "client-id": client_id,
        }
        r = requests.get(f"{self.BASE}/profile", headers=self.headers, timeout=10)
        if not r.ok:
            raise RuntimeError(f"Dhan auth failed ({r.status_code}): {r.text[:160]}")
        self.yahoo = YahooProvider()
        self._eq_map, self._opt_map = {}, {}
        self._opt_cache = {}
        self._load_scrips()

    def source_status(self):
        return {"source": "dhan", "ok": True,
                "msg": f"Dhan connected ({_mask_id(self.client_id)}). Live data, no orders."}

    def _load_scrips(self):
        cache = config.CACHE_DIR / f"{date.today():%Y%m%d}_dhan_master.csv"
        if not cache.exists():
            try:
                resp = requests.get(self.SCRIP_URL, timeout=30)
                if resp.ok and len(resp.text) > 1000:
                    config.CACHE_DIR.mkdir(exist_ok=True)
                    cache.write_text(resp.text, encoding="utf-8")
            except Exception as exc:
                log.warning("Dhan scrip master download failed: %s", exc)
                return
        if not cache.exists():
            return
        with open(cache, newline="", encoding="utf-8", errors="ignore") as fh:
            for row in csv.DictReader(fh):
                seg = (row.get("EXCH_ID") or row.get("SEM_EXM_EXCH_ID") or "").strip()
                inst = (row.get("INSTRUMENT") or row.get("SEM_INSTRUMENT_NAME") or "").strip()
                sid = (row.get("SECURITY_ID") or row.get("SEM_SMST_SECURITY_ID") or "").strip()
                sym = (row.get("SYMBOL_NAME") or row.get("SEM_TRADING_SYMBOL") or "").strip().upper()
                if not sid or not sym:
                    continue
                if seg == "NSE" and inst == "EQUITY":
                    self._eq_map[sym] = sid
                elif seg == "NSE" and inst == "OPTIDX":
                    und = (row.get("UNDERLYING_SYMBOL") or "").strip().upper()
                    exp = (row.get("SM_EXPIRY_DATE") or row.get("SEM_EXPIRY_DATE") or "")[:10]
                    strike = row.get("STRIKE_PRICE") or row.get("SEM_STRIKE_PRICE")
                    opt = (row.get("OPTION_TYPE") or row.get("SEM_OPTION_TYPE") or "").strip().upper()
                    if und in ("NIFTY", "BANKNIFTY") and exp and strike and opt in ("CE", "PE"):
                        try:
                            self._opt_map[(und, exp, int(round(float(strike))), opt)] = sid
                        except ValueError:
                            pass

    def _chart_range(self, security_id, segment, instrument, from_date, to_date):
        frames = []
        cur = from_date
        while cur <= to_date:
            chunk_end = min(to_date, cur + timedelta(days=84))
            payload = {
                "securityId": str(security_id),
                "exchangeSegment": segment,
                "instrument": instrument,
                "interval": "5",
                "oi": "false",
                "fromDate": cur.isoformat(),
                "toDate": chunk_end.isoformat(),
            }
            r = requests.post(f"{self.BASE}/charts/intraday", headers=self.headers, json=payload, timeout=12)
            if r.ok:
                j = r.json()
                ts = j.get("timestamp") or []
                if ts:
                    frames.append(pd.DataFrame({
                        "Open": j["open"], "High": j["high"], "Low": j["low"],
                        "Close": j["close"], "Volume": j.get("volume") or [0] * len(ts),
                    }, index=pd.to_datetime(ts, unit="s", utc=True).tz_convert(IST)))
            cur = chunk_end + timedelta(days=1)
        if not frames:
            return None
        df = pd.concat(frames).sort_index()
        df = df[~df.index.duplicated()]
        return YahooProvider._drop_partial(df)

    def _chart(self, security_id, segment, instrument):
        today = now_ist().date()
        return self._chart_range(security_id, segment, instrument, today - timedelta(days=1), today)

    def intraday_range(self, symbols, from_date, to_date):
        y = self.yahoo.intraday(symbols, config.TM_DAYS)

        def fetch_one(sym):
            sid = self._eq_map.get(sym.upper())
            if not sid:
                return sym, None
            try:
                return sym, self._chart_range(sid, "NSE_EQ", "EQUITY", from_date, to_date)
            except Exception:
                return sym, None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, df in ex.map(fetch_one, symbols):
                if df is not None and not df.empty:
                    y[sym] = df
        return y

    def indices_range(self, from_date, to_date):
        res = self.yahoo.indices(config.TM_DAYS)
        for k, sid in self.INDEX_IDS.items():
            try:
                df = self._chart_range(sid, "IDX_I", "INDEX", from_date, to_date)
                if df is not None and not df.empty:
                    res.setdefault(k, {})["intraday"] = df
            except Exception as exc:
                log.warning("Dhan index range %s failed: %s", k, exc)
        return res

    def intraday(self, symbols, period="5d"):
        if period != "5d":
            return self.yahoo.intraday(symbols, period)
        y = self.yahoo.intraday(symbols, period)

        def fetch_one(sym):
            sid = self._eq_map.get(sym.upper())
            if not sid:
                return sym, None
            try:
                return sym, self._chart(sid, "NSE_EQ", "EQUITY")
            except Exception:
                return sym, None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, df in ex.map(fetch_one, symbols):
                y[sym] = _merge_today(y.get(sym), df)
        return y

    def daily(self, symbols, period="1y"):
        return self.yahoo.daily(symbols, period)

    def indices(self, period="5d"):
        res = self.yahoo.indices(period)
        if period != "5d":
            return res
        for k, sid in self.INDEX_IDS.items():
            try:
                df = self._chart(sid, "IDX_I", "INDEX")
                if df is not None and not df.empty:
                    res.setdefault(k, {})["intraday"] = _merge_today((res.get(k) or {}).get("intraday"), df)
            except Exception as exc:
                log.warning("Dhan index %s failed, using Yahoo: %s", k, exc)
        return res

    def option_intraday(self, index, strike, expiry, opt_type):
        key = (index, int(strike), expiry, opt_type, date.today())
        if key in self._opt_cache:
            return self._opt_cache[key]
        sid = self._opt_map.get((index, expiry.isoformat(), int(strike), opt_type))
        if not sid:
            return None
        try:
            df = self._chart(sid, "NSE_FNO", "OPTIDX")
            self._opt_cache[key] = df
            return df
        except Exception as exc:
            log.debug("Dhan option %s %s %s failed: %s", index, strike, opt_type, exc)
            return None


# ===================== KOTAK NEO PROVIDER =====================
class KotakProvider:
    name = "Kotak Neo (live) + Yahoo (history)"
    INDEX_TOKENS = {"NIFTY": "nse_cm|Nifty 50", "BANKNIFTY": "nse_cm|Nifty Bank", "VIX": "nse_cm|India VIX"}

    def __init__(self, consumer_key, mobile="", ucc="", mpin="", totp=""):
        from neo_api_client import NeoAPI
        self.ucc = ucc or mobile or "Kotak"
        self.client = NeoAPI(consumer_key=consumer_key, environment="prod")
        if mobile and ucc and mpin and totp:
            code = totp
            if len(totp) > 8:  # treat as TOTP secret
                import pyotp
                code = pyotp.TOTP(totp).now()
            self.client.totp_login(mobile_number=mobile, ucc=ucc, totp=code)
            self.client.totp_validate(mpin=mpin)
        self.yahoo = YahooProvider()
        self._eq_map, self._opt_map = {}, {}
        self._opt_cache = {}
        self._load_scrips()

    def source_status(self):
        return {"source": "kotak", "ok": True,
                "msg": f"Kotak Neo connected ({_mask_id(self.ucc)}). Live data, no orders."}

    def _load_scrips(self):
        for seg, target in (("nse_cm", self._eq_map), ("nse_fo", self._opt_map)):
            try:
                url = self.client.scrip_master(exchange_segment=seg)
                if not url or not isinstance(url, str) or not url.startswith("http"):
                    continue
                resp = requests.get(url, timeout=30)
                if not resp.ok:
                    continue
                for row in csv.DictReader(io.StringIO(resp.text)):
                    tok = (row.get("pSymbol") or row.get("Token") or "").strip()
                    sym = (row.get("pTrdSymbol") or row.get("Symbol") or "").strip().upper()
                    if not tok or not sym:
                        continue
                    if seg == "nse_cm" and sym.endswith("-EQ"):
                        target[sym[:-3]] = f"nse_cm|{tok}"
                    elif seg == "nse_fo":
                        target[sym] = f"nse_fo|{tok}"
            except Exception as exc:
                log.warning("Kotak scrip master %s failed: %s", seg, exc)

    def _hist_range(self, neosym, from_date, to_date):
        frames = []
        cur = from_date
        while cur <= to_date:
            chunk_end = min(to_date, cur + timedelta(days=24))  # Kotak 5min max ~30 days/call
            raw = self.client.historical_data(
                neosymbol=neosym, interval="5min",
                from_date=cur.isoformat(), to_date=chunk_end.isoformat(),
            )
            cur = chunk_end + timedelta(days=1)
            if not raw:
                continue
            rows = raw.get("data") if isinstance(raw, dict) else raw
            df = pd.DataFrame(rows)
            if df.empty:
                continue
            cols = {c.lower(): c for c in df.columns}
            tcol = next((cols[k] for k in ("datetime", "time", "date", "timestamp") if k in cols), None)
            if not tcol:
                continue
            out = pd.DataFrame({
                "Open": pd.to_numeric(df[cols["open"]], errors="coerce"),
                "High": pd.to_numeric(df[cols["high"]], errors="coerce"),
                "Low": pd.to_numeric(df[cols["low"]], errors="coerce"),
                "Close": pd.to_numeric(df[cols["close"]], errors="coerce"),
                "Volume": pd.to_numeric(df[cols["volume"]], errors="coerce") if "volume" in cols else 0.0,
            })
            idx = pd.to_datetime(df[tcol])
            out.index = idx.dt.tz_localize(IST) if idx.dt.tz is None else idx.dt.tz_convert(IST)
            out = out.dropna(subset=["Open", "High", "Low", "Close"])
            if not out.empty:
                frames.append(out)
        if not frames:
            return None
        df = pd.concat(frames).sort_index()
        df = df[~df.index.duplicated()]
        return YahooProvider._drop_partial(df)

    def _hist_today(self, neosym):
        today = now_ist().date()
        return self._hist_range(neosym, today, today)

    def intraday_range(self, symbols, from_date, to_date):
        y = self.yahoo.intraday(symbols, config.TM_DAYS)

        def fetch_one(sym):
            ns = self._eq_map.get(sym.upper())
            if not ns:
                return sym, None
            try:
                return sym, self._hist_range(ns, from_date, to_date)
            except Exception:
                return sym, None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, df in ex.map(fetch_one, symbols):
                if df is not None and not df.empty:
                    y[sym] = df
        return y

    def indices_range(self, from_date, to_date):
        res = self.yahoo.indices(config.TM_DAYS)
        for k, ns in self.INDEX_TOKENS.items():
            try:
                df = self._hist_range(ns, from_date, to_date)
                if df is not None and not df.empty:
                    res.setdefault(k, {})["intraday"] = df
            except Exception as exc:
                log.warning("Kotak index range %s failed: %s", k, exc)
        return res

    def intraday(self, symbols, period="5d"):
        if period != "5d":
            return self.yahoo.intraday(symbols, period)
        y = self.yahoo.intraday(symbols, period)

        def fetch_one(sym):
            ns = self._eq_map.get(sym.upper())
            if not ns:
                return sym, None
            try:
                return sym, self._hist_today(ns)
            except Exception:
                return sym, None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, df in ex.map(fetch_one, symbols):
                y[sym] = _merge_today(y.get(sym), df)
        return y

    def daily(self, symbols, period="1y"):
        return self.yahoo.daily(symbols, period)

    def indices(self, period="5d"):
        res = self.yahoo.indices(period)
        if period != "5d":
            return res
        for k, ns in self.INDEX_TOKENS.items():
            try:
                df = self._hist_today(ns)
                if df is not None and not df.empty:
                    res.setdefault(k, {})["intraday"] = _merge_today((res.get(k) or {}).get("intraday"), df)
            except Exception as exc:
                log.warning("Kotak index %s failed, using Yahoo: %s", k, exc)
        return res

    def option_intraday(self, index, strike, expiry, opt_type):
        key = (index, int(strike), expiry, opt_type, date.today())
        if key in self._opt_cache:
            return self._opt_cache[key]
        # Kotak NFO symbol e.g. NIFTY26N0325000CE or NIFTY03NOV25000CE
        ym = expiry.strftime("%y%b").upper()
        dmy = expiry.strftime("%d%b").upper()
        candidates = [
            f"{index}{ym}{int(strike)}{opt_type}",
            f"{index}{dmy}{int(strike)}{opt_type}",
            f"{index}{expiry.strftime('%y%m%d')}{int(strike)}{opt_type}",
        ]
        ns = next((self._opt_map[c] for c in candidates if c in self._opt_map), None)
        if not ns:
            return None
        try:
            df = self._hist_today(ns)
            self._opt_cache[key] = df
            return df
        except Exception as exc:
            log.debug("Kotak option %s %s %s failed: %s", index, strike, opt_type, exc)
            return None


# ===================== FACTORY =====================
def build_provider(active_broker="auto"):
    v = read_all_keys()
    order = ["alice", "dhan", "kotak"] if active_broker in (None, "", "auto") else [active_broker]
    errors = []

    for b in order:
        if b == "yahoo":
            return YahooProvider()
        if b == "alice" and v.get("ALICE_USER_ID") and v.get("ALICE_API_KEY"):
            try:
                return alice.HybridProvider(v["ALICE_USER_ID"], v["ALICE_API_KEY"])
            except Exception as exc:
                errors.append(f"Alice Blue failed: {exc}")
        elif b == "dhan" and v.get("DHAN_CLIENT_ID") and v.get("DHAN_ACCESS_TOKEN"):
            try:
                return DhanProvider(v["DHAN_CLIENT_ID"], v["DHAN_ACCESS_TOKEN"])
            except Exception as exc:
                errors.append(f"Dhan failed: {exc}")
        elif b == "kotak" and v.get("KOTAK_CONSUMER_KEY"):
            try:
                return KotakProvider(
                    v["KOTAK_CONSUMER_KEY"], v.get("KOTAK_MOBILE", ""),
                    v.get("KOTAK_UCC", ""), v.get("KOTAK_MPIN", ""), v.get("KOTAK_TOTP", ""),
                )
            except Exception as exc:
                errors.append(f"Kotak Neo failed: {exc}")
        elif active_broker not in (None, "", "auto"):
            errors.append(f"{b.title()} keys are not saved yet")

    p = YahooProvider()
    if errors:
        p._fallback_msg = " · ".join(errors) + ". Using free Yahoo data."
    return p
