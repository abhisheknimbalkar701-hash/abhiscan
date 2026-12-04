"""Scanner engine: data aanto, setups shodhto, score deto, journal lihito. ORDER PATHVAT NAHI."""
import csv
import logging
import math
import threading
from collections import Counter
from datetime import time, timedelta

import numpy as np
import pandas as pd

from . import config
from .data import get_provider, now_ist, prev_day_levels, session_split
from .score import score_signal, trade_plan
from .setups import SETUP_INFO, atr_series, outcome, prepare_day, scan_session
from .universe import load_universe

log = logging.getLogger("engine")


def _f(x, nd=2):
    try:
        x = float(x)
        return None if math.isnan(x) else round(x, nd)
    except (TypeError, ValueError):
        return None


class Scanner:
    def __init__(self, source=None):
        self.provider = get_provider(source)
        self.lock = threading.Lock()
        self.state = {"status": "starting", "signals": [], "alerts": [], "premarket": [], "sectors": [],
                      "header": {}, "scan_no": 0, "error": None}
        self._daily, self._daily_date = {}, None
        self._intraday = {}
        self._days = {}
        self._seen = set()
        self._alerts = []
        self._sector = {}

    # ---------------- helpers ----------------
    def market_status(self, session_date):
        now = now_ist()
        if now.weekday() >= 5:
            return "CLOSED (weekend)"
        if session_date != now.date():
            return "CLOSED (holiday / data nahi)" if now.time() > time(9, 30) else "PRE-OPEN"
        if now.time() < time(9, 15):
            return "PRE-OPEN"
        if now.time() <= time(15, 30):
            return "LIVE (15 min late)"
        return "CLOSED"

    def _index_block(self, idx):
        out = {}
        for name, blk in idx.items():
            intr, dly = blk.get("intraday"), blk.get("daily")
            if intr is None or intr.empty:
                continue
            today, _ = session_split(intr)
            lv = prev_day_levels(dly, today.index[-1].date()) if dly is not None else None
            last = float(today.Close.iloc[-1])
            prev = lv["pdc"] if lv else float(today.Open.iloc[0])
            out[name] = {"last": round(last, 2), "chg": round((last / prev - 1) * 100, 2),
                         "series": [round(float(x), 2) for x in today.Close.to_numpy()]}
        return out

    def _nifty_fn(self, idx):
        blk = idx.get("NIFTY") or {}
        intr, dly = blk.get("intraday"), blk.get("daily")
        if intr is None or intr.empty:
            return lambda ts: 0.0
        today, _ = session_split(intr)
        lv = prev_day_levels(dly, today.index[-1].date()) if dly is not None else None
        base = lv["pdc"] if lv else float(today.Open.iloc[0])
        s = today.Close

        def fn(ts):
            sub = s[s.index <= ts]
            return float((sub.iloc[-1] / base - 1) * 100) if len(sub) else 0.0
        return fn

    # ---------------- main scan ----------------
    def scan(self):
        t0 = now_ist()
        try:
            uni = load_universe()
            self._sector = dict(uni)
            symbols = [s for s, _ in uni]

            if self._daily_date != t0.date() or not self._daily:
                self._daily = self.provider.daily(symbols, "1y")
                self._daily_date = t0.date()
            intr = self.provider.intraday(symbols, "5d")
            idx = self.provider.indices()
            if not intr:
                raise RuntimeError("Data aala nahi. Internet / Yahoo tapasa.")

            last_dates = Counter(df.index[-1].date() for df in intr.values() if df is not None and len(df))
            session_date = last_dates.most_common(1)[0][0]
            nifty_fn = self._nifty_fn(idx)
            session_done = (session_date < t0.date()) or t0.time() >= time(15, 40)

            signals, pre, chg_by_sector, adv, dec, last_bar = [], [], {}, 0, 0, None
            days = {}
            for sym in symbols:
                df = intr.get(sym)
                dly = self._daily.get(sym)
                if df is None or dly is None or df.empty or len(dly) < 25:
                    continue
                today, prev = session_split(df)
                if today.index[-1].date() != session_date or len(today) < 1:
                    continue
                lv = prev_day_levels(dly, session_date)
                if not lv:
                    continue
                done = dly[dly.index.date < session_date]
                turnover = float((done.Close * done.Volume).tail(20).mean()) / 1e7
                if lv["pdc"] < config.MIN_PRICE or turnover < config.MIN_AVG_TURNOVER_CR:
                    continue

                atr = atr_series(df)
                d = prepare_day(today, lv, atr[df.index.date == session_date])
                days[sym] = d
                last_bar = max(last_bar or today.index[-1], today.index[-1])

                # context
                hi20, lo20 = done.High.tail(20).max(), done.Low.tail(20).min()
                rng = done.tail(7)
                nr7 = bool((rng.High - rng.Low).iloc[-1] <= (rng.High - rng.Low).min())
                inside = bool(done.High.iloc[-1] <= done.High.iloc[-2] and done.Low.iloc[-1] >= done.Low.iloc[-2])
                hi52, lo52 = float(done.High.tail(250).max()), float(done.Low.tail(250).min())
                gap = (d["o"][0] / lv["pdc"] - 1) * 100
                chg = (d["c"][-1] / lv["pdc"] - 1) * 100
                adv += chg > 0
                dec += chg < 0
                sector = self._sector.get(sym, "Other")
                chg_by_sector.setdefault(sector, []).append(chg)
                prev_vols = [g.Volume.to_numpy(float) for _, g in prev.groupby(prev.index.date)] if prev is not None else []
                ctx = {"range_pos": float((lv["pdc"] - lo20) / (hi20 - lo20)) if hi20 > lo20 else 0.5,
                       "nr7": nr7, "inside": inside, "gap_pct": gap, "hi52": hi52, "lo52": lo52,
                       "prev_vols": prev_vols, "nifty_chg_at": nifty_fn}

                # pre-market watchlist
                near_hi = (hi52 - lv["pdc"]) / lv["pdc"] * 100 <= 2
                near_lo = (lv["pdc"] - lo52) / lv["pdc"] * 100 <= 2
                tags = [t for t, ok in (("NR7", nr7), ("Inside Day", inside), ("52W High javal", near_hi),
                                        ("52W Low javal", near_lo)) if ok]
                if abs(gap) >= 1:
                    tags.insert(0, f"Gap {'Up' if gap > 0 else 'Down'} {gap:+.1f}%")
                wscore = min(abs(gap), 4) * 8 + 10 * nr7 + 8 * inside + 10 * (near_hi or near_lo)
                pre.append({"symbol": sym, "sector": sector, "pdc": _f(lv["pdc"]), "pdh": _f(lv["pdh"]),
                            "pdl": _f(lv["pdl"]), "open": _f(d["o"][0]), "gap": _f(gap), "chg": _f(chg),
                            "tags": tags, "wscore": round(wscore, 1), "last": _f(d["c"][-1])})

                # signals
                for s in scan_session(d):
                    sc, parts, extra = score_signal(s, d, ctx)
                    res = outcome(d, s, session_done)
                    ts = d["index"][s["i"]]
                    fresh = s["i"] >= len(d["c"]) - config.FRESH_BARS and not session_done
                    signals.append({
                        "id": f'{sym}|{s["setup"]}|{s["side"]}|{session_date}',
                        "symbol": sym, "sector": sector, "setup": s["setup"], "side": s["side"],
                        "time": ts.strftime("%H:%M"), "score": sc, "parts": parts, **extra,
                        "plan": trade_plan(s), "status": res["status"], "r_now": res["r"], "mfe": res["mfe"],
                        "fresh": fresh, "last": _f(d["c"][-1]), "tags": tags,
                    })

            signals.sort(key=lambda x: (-x["fresh"], -x["score"]))
            pre.sort(key=lambda x: -x["wscore"])
            sectors = sorted(({"sector": k, "chg": round(float(np.mean(v)), 2), "n": len(v)}
                              for k, v in chg_by_sector.items()), key=lambda x: -x["chg"])

            # alerts (navin, score jasta)
            for s in signals:
                if s["id"] not in self._seen:
                    self._seen.add(s["id"])
                    if s["score"] >= config.ALERT_SCORE and (s["fresh"] or self.state["scan_no"] > 0):
                        self._alerts.insert(0, {"t": t0.strftime("%H:%M:%S"), "id": s["id"],
                                                "text": f'{s["symbol"]} {s["setup"]} {"▲" if s["side"] > 0 else "▼"} '
                                                        f'({s["score"]}) @ {s["plan"]["entry"]}',
                                                "fresh": s["fresh"]})
            self._alerts = self._alerts[:50]

            header = self._index_block(idx)
            header.update({"adv": int(adv), "dec": int(dec), "session": session_date.isoformat(),
                           "market": self.market_status(session_date),
                           "data_time": last_bar.strftime("%H:%M") if last_bar is not None else None,
                           "source": self.provider.name, "universe": f"{config.UNIVERSE} ({len(days)} stocks)"})
            with self.lock:
                self._days = days
                self._intraday = intr
                self.state.update({"status": "ok", "error": None, "signals": signals, "premarket": pre[:30],
                                   "sectors": sectors, "header": header, "alerts": self._alerts,
                                   "scan_no": self.state["scan_no"] + 1,
                                   "scanned_at": t0.strftime("%H:%M:%S"),
                                   "took": round((now_ist() - t0).total_seconds(), 1),
                                   "config": {"min_score": config.MIN_SCORE, "alert_score": config.ALERT_SCORE,
                                              "capital": config.CAPITAL, "risk_pct": config.RISK_PCT,
                                              "t1_r": config.T1_R, "t2_r": config.T2_R},
                                   "setup_info": SETUP_INFO})
            self._journal(session_date, signals)
            log.info("Scan #%d: %d stocks, %d signals, %.1fs", self.state["scan_no"], len(days),
                     len(signals), self.state["took"])
        except Exception as exc:
            log.exception("Scan fail")
            with self.lock:
                self.state.update({"status": "error", "error": str(exc)})

    # ---------------- chart / journal ----------------
    def chart(self, sym):
        with self.lock:
            d = self._days.get(sym)
            sigs = [s for s in self.state["signals"] if s["symbol"] == sym]
        if not d:
            return None
        return {
            "symbol": sym, "t": [x.strftime("%H:%M") for x in d["index"]],
            "o": d["o"].round(2).tolist(), "h": d["h"].round(2).tolist(), "l": d["l"].round(2).tolist(),
            "c": d["c"].round(2).tolist(), "v": d["v"].tolist(), "vwap": np.round(d["vwap"], 2).tolist(),
            "levels": {"PDH": _f(d["pdh"]), "PDL": _f(d["pdl"]), "ORH": _f(d["orh"]), "ORL": _f(d["orl"])},
            "signals": [{"time": s["time"], "setup": s["setup"], "side": s["side"], "plan": s["plan"],
                         "status": s["status"]} for s in sigs],
        }

    def _journal(self, session_date, signals):
        config.JOURNAL_DIR.mkdir(exist_ok=True)
        path = config.JOURNAL_DIR / f"{session_date.isoformat()}.csv"
        fields = ["time", "symbol", "sector", "setup", "side", "score", "entry", "sl", "t1", "status", "r"]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            for s in signals:
                w.writerow({"time": s["time"], "symbol": s["symbol"], "sector": s["sector"], "setup": s["setup"],
                            "side": "BUY" if s["side"] > 0 else "SELL", "score": s["score"],
                            "entry": s["plan"]["entry"], "sl": s["plan"]["sl"], "t1": s["plan"]["t1"],
                            "status": s["status"], "r": s["r_now"]})

    def report(self):
        """Journal madhun: setup nusar, score nusar kiti chalala."""
        rows = []
        for p in sorted(config.JOURNAL_DIR.glob("*.csv")):
            with open(p, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    r["date"] = p.stem
                    rows.append(r)
        done = [r for r in rows if r["status"] in ("T1", "SL", "EOD")]

        def agg(items):
            if not items:
                return {"n": 0}
            rr = [float(x["r"]) for x in items]
            return {"n": len(items), "win_pct": round(sum(x > 0 for x in rr) / len(rr) * 100, 1),
                    "avg_r": round(sum(rr) / len(rr), 2), "total_r": round(sum(rr), 1)}

        by_setup = {}
        for r in done:
            by_setup.setdefault(f'{r["setup"]} {r["side"]}', []).append(r)
        bands = {"80+": lambda s: s >= 80, "70-79": lambda s: 70 <= s < 80, "60-69": lambda s: 60 <= s < 70,
                 "<60": lambda s: s < 60}
        return {
            "days": sorted({r["date"] for r in rows}),
            "overall": agg(done),
            "by_setup": {k: agg(v) for k, v in sorted(by_setup.items())},
            "by_score": {k: agg([r for r in done if f(int(r["score"]))]) for k, f in bands.items()},
            "today": agg([r for r in done if r["date"] == self.state.get("header", {}).get("session")]),
        }


__all__ = ["Scanner", "timedelta", "pd"]
