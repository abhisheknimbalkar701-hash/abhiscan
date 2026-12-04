"""Kontya stocks scan karayche te yadi (universe)."""
import csv
import io
import logging
from datetime import date

import requests

from . import config

log = logging.getLogger("universe")

INDEX_FILES = {
    "nifty50": "ind_nifty50list.csv",
    "nifty100": "ind_nifty100list.csv",
    "nifty200": "ind_nifty200list.csv",
}
SOURCES = [
    "https://niftyindices.com/IndexConstituent/{f}",
    "https://archives.nseindia.com/content/indices/{f}",
]

# Internet nasel tar hi yadi vaparli jate (Nifty 50, 2026 javal-pas)
FALLBACK = [
    ("ADANIENT", "Metals & Mining"), ("ADANIPORTS", "Services"), ("APOLLOHOSP", "Healthcare"),
    ("ASIANPAINT", "Consumer Durables"), ("AXISBANK", "Financial Services"), ("BAJAJ-AUTO", "Automobile"),
    ("BAJFINANCE", "Financial Services"), ("BAJAJFINSV", "Financial Services"), ("BEL", "Capital Goods"),
    ("BHARTIARTL", "Telecommunication"), ("CIPLA", "Healthcare"), ("COALINDIA", "Oil Gas & Fuels"),
    ("DRREDDY", "Healthcare"), ("EICHERMOT", "Automobile"), ("ETERNAL", "Consumer Services"),
    ("GRASIM", "Construction Materials"), ("HCLTECH", "Information Technology"), ("HDFCBANK", "Financial Services"),
    ("HDFCLIFE", "Financial Services"), ("HINDALCO", "Metals & Mining"), ("HINDUNILVR", "FMCG"),
    ("ICICIBANK", "Financial Services"), ("INDIGO", "Services"), ("INFY", "Information Technology"),
    ("ITC", "FMCG"), ("JIOFIN", "Financial Services"), ("JSWSTEEL", "Metals & Mining"),
    ("KOTAKBANK", "Financial Services"), ("LT", "Construction"), ("M&M", "Automobile"),
    ("MARUTI", "Automobile"), ("MAXHEALTH", "Healthcare"), ("NESTLEIND", "FMCG"), ("NTPC", "Power"),
    ("ONGC", "Oil Gas & Fuels"), ("POWERGRID", "Power"), ("RELIANCE", "Oil Gas & Fuels"),
    ("SBILIFE", "Financial Services"), ("SBIN", "Financial Services"), ("SHRIRAMFIN", "Financial Services"),
    ("SUNPHARMA", "Healthcare"), ("TATACONSUM", "FMCG"), ("TMPV", "Automobile"), ("TATASTEEL", "Metals & Mining"),
    ("TCS", "Information Technology"), ("TECHM", "Information Technology"), ("TITAN", "Consumer Durables"),
    ("TRENT", "Consumer Services"), ("ULTRACEMCO", "Construction Materials"), ("WIPRO", "Information Technology"),
]


def _parse(text):
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        sym = (r.get("Symbol") or "").strip()
        if sym and (r.get("Series") or "EQ").strip() == "EQ":
            rows.append((sym, (r.get("Industry") or "Other").strip()))
    return rows


def _watchlist():
    path = config.BASE_DIR / "watchlist.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [(r["Symbol"].strip().upper(), (r.get("Sector") or "Other").strip())
                for r in csv.DictReader(fh) if r.get("Symbol", "").strip()]


def load_universe(name=None):
    """[(symbol, sector), ...] parat karto. Divasatun ekda download, mag cache."""
    name = (name or config.UNIVERSE).lower()
    if name == "watchlist":
        wl = _watchlist()
        if wl:
            return wl
        log.warning("watchlist.csv rikama ahe, Nifty 50 vaparto")
        return FALLBACK

    fname = INDEX_FILES.get(name, INDEX_FILES["nifty100"])
    cache = config.CACHE_DIR / f"{date.today():%Y%m%d}_{fname}"
    if cache.exists():
        rows = _parse(cache.read_text(encoding="utf-8"))
        if rows:
            return rows

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/csv,*/*"}
    for src in SOURCES:
        try:
            resp = requests.get(src.format(f=fname), headers=headers, timeout=15)
            rows = _parse(resp.text) if resp.ok else []
            if len(rows) >= 40:
                config.CACHE_DIR.mkdir(exist_ok=True)
                cache.write_text(resp.text, encoding="utf-8")
                log.info("Universe %s: %d stocks", name, len(rows))
                return rows
        except Exception as exc:  # internet / NSE block
            log.warning("Universe download fail (%s): %s", src.format(f=fname), exc.__class__.__name__)

    log.warning("Universe download zala nahi, Nifty 50 (built-in) vaparto")
    return FALLBACK
