"""
Data strot. Atta Yahoo Finance (free, ~15 min late).
Pudhe Alice Blue / Groww API sathi fakta navin Provider class lihaychi,
baki scanner tasach rahil.
"""
import logging
from datetime import datetime, timedelta

import pandas as pd

from . import config

log = logging.getLogger("data")
IST = "Asia/Kolkata"
COLS = ["Open", "High", "Low", "Close", "Volume"]
INDEX_TICKERS = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "VIX": "^INDIAVIX"}


def now_ist():
    return pd.Timestamp.now(tz=IST)


def _clean(df):
    if df is None or df.empty:
        return None
    df = df[[c for c in COLS if c in df.columns]].dropna(subset=["Open", "High", "Low", "Close"])
    if df.empty:
        return None
    df = df.copy()
    df["Volume"] = df["Volume"].fillna(0)
    idx = pd.DatetimeIndex(df.index)
    df.index = idx.tz_localize("UTC").tz_convert(IST) if idx.tz is None else idx.tz_convert(IST)
    return df[~df.index.duplicated()].sort_index()


class YahooProvider:
    name = "Yahoo Finance (free, ~15 min late)"

    def __init__(self):
        import yfinance as yf  # noqa: F401  (install check)
        self.yf = yf

    def _download(self, tickers, period, interval):
        out = {}
        for i in range(0, len(tickers), 50):
            chunk = tickers[i:i + 50]
            try:
                raw = self.yf.download(chunk, period=period, interval=interval, group_by="ticker",
                                       auto_adjust=False, threads=True, progress=False)
            except Exception as exc:
                log.warning("Yahoo download fail: %s", exc)
                continue
            if raw is None or raw.empty:
                continue
            for t in chunk:
                try:
                    df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                except KeyError:
                    continue
                df = _clean(df)
                if df is not None:
                    out[t] = df
        return out

    @staticmethod
    def _drop_partial(df, minutes=5):
        # Chalu (purna na zaleli) 5-min candle kadhun takne
        if df is not None and len(df) and df.index[-1] + timedelta(minutes=minutes) > now_ist():
            return df.iloc[:-1]
        return df

    def intraday(self, symbols, period="5d"):
        data = self._download([f"{s}.NS" for s in symbols], period, "5m")
        return {t[:-3]: self._drop_partial(df) for t, df in data.items()}

    def daily(self, symbols, period="1y"):
        data = self._download([f"{s}.NS" for s in symbols], period, "1d")
        return {t[:-3]: df for t, df in data.items()}

    def indices(self, period="5d"):
        intr = self._download(list(INDEX_TICKERS.values()), period, "5m")
        dly = self._download(list(INDEX_TICKERS.values()), "1y" if period == "60d" else "1mo", "1d")
        return {name: {"intraday": self._drop_partial(intr.get(t)), "daily": dly.get(t)}
                for name, t in INDEX_TICKERS.items()}


def get_provider(source=None):
    source = (source or config.DATA_SOURCE).lower()
    if source == "demo":
        from .demo import DemoProvider
        return DemoProvider()

    from . import brokers, settings
    active = settings.load().get("active_broker", "auto")
    try:
        return brokers.build_provider(active)
    except ImportError:
        log.error("yfinance not installed. Run 'pip install yfinance'. Using demo data.")
        from .demo import DemoProvider
        return DemoProvider()


def session_split(df):
    """5-min data madhun (aajchi session, aadhichya sessions) vegle karto."""
    if df is None or df.empty:
        return None, None
    last_day = df.index[-1].date()
    mask = df.index.date == last_day
    return df[mask], df[~mask]


def prev_day_levels(daily, session_date):
    """Kalcha High / Low / Close (aajchya session aadhicha purna divas)."""
    if daily is None or daily.empty:
        return None
    d = daily[daily.index.date < session_date]
    if d.empty:
        return None
    row = d.iloc[-1]
    return {"pdh": float(row.High), "pdl": float(row.Low), "pdc": float(row.Close), "date": d.index[-1].date()}


__all__ = ["get_provider", "session_split", "prev_day_levels", "now_ist", "IST", "datetime"]
