"""
Scanner engine: data -> setups -> combined CALLS -> Risk Guard -> PAPER TRADES (stocks + index options) -> journal.
Nothing is ever sent to a broker.
"""
import csv
import io
import logging
import math
import threading
from collections import Counter
from datetime import date, time

import numpy as np

from . import analytics, config, montecarlo, options, settings
from .calls import build_calls, static_guard
from .data import get_provider, now_ist, prev_day_levels, session_split
from .montecarlo import slot_of
from .paper import TRADE_FIELDS, call_key, simulate_day, summarize_day
from .score import score_signal, trade_plan
from .setups import SETUP_INFO, atr_series, outcome, prepare_day, scan_session
from .universe import load_universe

log = logging.getLogger("engine")

CALL_FIELDS = [
    "date", "mode", "symbol", "sector", "side", "first_time", "asof_time", "setups",
    "confluence", "conflict", "score", "entry", "sl", "t1", "status", "r", "paper_status", "paper_reason",
]


def _f(x, nd=2):
    try:
        x = float(x)
        return None if math.isnan(x) else round(x, nd)
    except (TypeError, ValueError):
        return None


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    tmp.replace(path)


def make_bundle(intr):
    """Per stock: df, ATR, and date slices."""
    out = {}
    for sym, df in intr.items():
        if df is None or df.empty:
            continue
        dates = df.index.date
        groups, start = {}, 0
        for k in range(1, len(dates) + 1):
            if k == len(dates) or dates[k] != dates[start]:
                groups[dates[start]] = (start, k)
                start = k
        out[sym] = {"df": df, "atr": atr_series(df), "groups": groups}
    return out


class Scanner:
    def __init__(self, source=None):
        self._fixed_source = source
        self.provider = get_provider(source)
        self.lock = threading.Lock()
        self.state = {
            "status": "starting", "calls": [], "alerts": [], "premarket": [], "sectors": [],
            "header": {}, "paper": {"trades": [], "summary": {}}, "options": {},
            "source": self._source_info(), "settings": settings.load(),
            "scan_no": 0, "error": None,
            "backfill": {"status": "idle", "done": 0, "total": 0, "msg": ""},
        }
        self._daily, self._daily_date = {}, None
        self._hist, self._hist_bundle, self._hist_idx, self._hist_date = {}, {}, None, None
        self._days, self._sector = {}, {}
        self._seen, self._alerts = {}, []
        self._mc_hist = {}
        self._session_date = None
        self._last_idx, self._last_raw_calls, self._last_nifty_fn, self._last_vix_fn, self._last_session_done = None, None, None, None, False
        self._bf_lock = threading.Lock()

    def _source_info(self):
        if hasattr(self.provider, "source_status"):
            return self.provider.source_status()
        if self.provider.name.startswith("DEMO"):
            return {"source": "demo", "ok": True, "msg": "DEMO data (fake, for layout testing only)"}
        fb = getattr(self.provider, "_fallback_msg", None)
        if fb:
            return {"source": "yahoo", "ok": False, "msg": fb}
        return {"source": "yahoo", "ok": True, "msg": "Free Yahoo data (~15 min late). Add Alice Blue, Dhan, or Kotak Neo keys in Setup for live data."}

    def reapply_settings(self):
        """Recompute today's options & stock paper positions from cached bars (no network re-download)."""
        st = settings.for_mode("live")
        if self._last_idx is None or self._session_date is None:
            return
        sdate = self._session_date
        opt_pub = {}
        try:
            opt_raw = options.run_day(sdate, self._last_idx, self._last_session_done, "live", st,
                                      provider=self.provider, live=True)
            opt_pub = options.public_state(opt_raw, st, self._last_session_done)
        except Exception as exc:
            log.exception("Options reapply failed")
            opt_pub = {"_error": str(exc)}

        paper_trades, decisions = [], {}
        if st["stocks_enabled"] and self._last_raw_calls is not None and self._days:
            def mc_for(sym, snap, side):
                h = self._mc_hist.get(sym)
                if h is None:
                    return None
                d = self._days[sym]
                return montecarlo.simulate(h, slot_of(d["index"][snap["asof_i"]]), side,
                                           snap["entry"], snap["sl"], snap["t1"],
                                           seed_key=f"{sdate}|{sym}|{side}|{snap['i']}")
            paper_ctx = {
                "nifty": self._last_nifty_fn, "vix": self._last_vix_fn, "mc": mc_for,
                "sector_of": self._sector, "min_setups": st["stock_min_setups"],
                "min_score": st["stock_min_score"], "risk_pct": st["stock_risk_pct"],
            }
            paper_trades, decisions = simulate_day(
                self._last_raw_calls, self._days, sdate, self._last_session_done, "live", paper_ctx
            )
        for tr in paper_trades:
            dd = self._days.get(tr["symbol"])
            tr["ltp"] = round(float(dd["c"][-1]), 2) if dd is not None else None
        paper_summary = summarize_day(paper_trades)

        with self.lock:
            for c in self.state.get("calls", []):
                if c["id"] in decisions:
                    c["paper"] = decisions[c["id"]]
                elif not st["stocks_enabled"]:
                    c["paper"] = {"status": "SKIP", "reason": "Stocks paper trading disabled"}
            self.state["options"] = opt_pub
            self.state["paper"] = {
                "trades": [{k: v for k, v in t.items() if not k.startswith("_")} for t in paper_trades],
                "summary": paper_summary,
            }
            self.state["settings"] = st
            self.state["settings_all"] = settings.load_all()
            if "config" in self.state:
                self.state["config"]["paper_min"] = st["stock_min_score"]
                self.state["config"]["risk_pct"] = st["stock_risk_pct"]

    def reconnect(self):
        self.provider = get_provider(self._fixed_source)
        info = self._source_info()
        with self.lock:
            self.state["source"] = info
        return info

    # ================= helpers =================
    def market_status(self, session_date):
        now = now_ist()
        if now.weekday() >= 5:
            return "CLOSED (weekend)"
        if session_date != now.date():
            return "CLOSED (holiday / no data)" if now.time() > time(9, 30) else "PRE-OPEN"
        if now.time() < time(9, 15):
            return "PRE-OPEN"
        if now.time() <= time(15, 30):
            return "LIVE" if self._source_info()["source"] in ("alice", "dhan", "kotak") else "LIVE (15 min late)"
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
            out[name] = {
                "last": round(last, 2), "chg": round((last / prev - 1) * 100, 2),
                "series": [round(float(x), 2) for x in today.Close.to_numpy()],
            }
        return out

    def _idx_fns(self, idx, session_date):
        def make_chg_fn(name, default=0.0, is_level=False):
            blk = idx.get(name) or {}
            intr, dly = blk.get("intraday"), blk.get("daily")
            if intr is None or intr.empty:
                return lambda ts: default
            day = intr[intr.index.date == session_date]
            if day.empty:
                return lambda ts: default
            s = day.Close
            if is_level:
                def fn(ts):
                    sub = s[s.index <= ts]
                    return float(sub.iloc[-1]) if len(sub) else default
                return fn
            lv = prev_day_levels(dly, session_date) if dly is not None else None
            base = lv["pdc"] if lv else float(day.Open.iloc[0])

            def fn(ts):
                sub = s[s.index <= ts]
                return float((sub.iloc[-1] / base - 1) * 100) if (len(sub) and base) else default
            return fn

        return make_chg_fn("NIFTY", 0.0), make_chg_fn("VIX", 13.0, is_level=True)

    def _analyze_session(self, symbols, session_date, get_day, nifty_fn, session_done, st, compute_pre=False):
        days, pre, chg_by_sector, adv, dec, last_bar = {}, [], {}, 0, 0, None
        raw_by_sym, tags_by_sym = {}, {}
        sector_slot_chgs = {}

        for sym in symbols:
            today, prev, atr_day, dly = get_day(sym)
            if today is None or dly is None or today.empty or len(dly) < 25:
                continue
            lv = prev_day_levels(dly, session_date)
            if not lv:
                continue
            done = dly[dly.index.date < session_date]
            if len(done) < 20:
                continue
            turnover = float((done.Close * done.Volume).tail(20).mean()) / 1e7
            if lv["pdc"] < config.MIN_PRICE or turnover < config.MIN_AVG_TURNOVER_CR:
                continue

            d = prepare_day(today, lv, atr_day)
            days[sym] = d
            last_bar = max(last_bar or today.index[-1], today.index[-1])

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
            for idx_i, ts in enumerate(d["index"]):
                sl = slot_of(ts)
                sector_slot_chgs.setdefault(sector, {}).setdefault(sl, []).append((d["c"][idx_i] / lv["pdc"] - 1) * 100)

            prev_vols = [g.Volume.to_numpy(float) for _, g in prev.groupby(prev.index.date)] if (prev is not None and not prev.empty) else []
            ctx = {
                "range_pos": float((lv["pdc"] - lo20) / (hi20 - lo20)) if hi20 > lo20 else 0.5,
                "nr7": nr7, "inside": inside, "gap_pct": gap, "hi52": hi52, "lo52": lo52,
                "prev_vols": prev_vols, "nifty_chg_at": nifty_fn,
            }

            near_hi = (hi52 - lv["pdc"]) / lv["pdc"] * 100 <= 2
            near_lo = (lv["pdc"] - lo52) / lv["pdc"] * 100 <= 2
            tags = [t for t, ok in (("NR7", nr7), ("Inside Day", inside), ("Near 52W high", near_hi),
                                    ("Near 52W low", near_lo)) if ok]
            if abs(gap) >= 1:
                tags.insert(0, f"Gap {'Up' if gap > 0 else 'Down'} {gap:+.1f}%")
            tags_by_sym[sym] = tags

            if compute_pre:
                wscore = min(abs(gap), 4) * 8 + 10 * nr7 + 8 * inside + 10 * (near_hi or near_lo)
                pre.append({
                    "symbol": sym, "sector": sector, "pdc": _f(lv["pdc"]), "pdh": _f(lv["pdh"]),
                    "pdl": _f(lv["pdl"]), "open": _f(d["o"][0]), "gap": _f(gap), "chg": _f(chg),
                    "tags": tags, "wscore": round(wscore, 1), "last": _f(d["c"][-1]),
                })

            sigs = []
            for s in scan_session(d):
                if s["setup"] not in st["stock_setups"]:
                    continue
                sc, parts, extra = score_signal(s, d, ctx)
                ts = d["index"][s["i"]]
                sigs.append({
                    **s, "time": ts.strftime("%H:%M"), "score": sc, "parts": parts, **extra,
                    "plan": trade_plan(s),
                })
            if sigs:
                raw_by_sym[sym] = sigs

        sector_avg = {sec: {sl: float(np.mean(vals)) for sl, vals in slots.items()}
                      for sec, slots in sector_slot_chgs.items()}

        all_calls = []
        for sym, sigs in raw_by_sym.items():
            d = days[sym]
            sec = self._sector.get(sym, "Other")
            smap = sector_avg.get(sec, {})

            def sec_chg(bar_i, _d=d, _smap=smap):
                return _smap.get(slot_of(_d["index"][bar_i]))

            all_calls.extend(build_calls(sym, sigs, d, sec_chg))

        return days, all_calls, pre, chg_by_sector, adv, dec, last_bar, tags_by_sym

    # ================= main scan =================
    def scan(self):
        t0 = now_ist()
        st = settings.for_mode("live")
        try:
            uni = load_universe()
            self._sector = dict(uni)
            symbols = [s for s, _ in uni]

            if self._daily_date != t0.date() or not self._daily:
                self._daily = self.provider.daily(symbols, "1y")
                self._daily_date = t0.date()
            intr = self.provider.intraday(symbols, "5d")
            idx = self.provider.indices("5d")
            if not intr:
                raise RuntimeError("No market data received. Check internet / Yahoo / Alice Blue.")

            last_dates = Counter(df.index[-1].date() for df in intr.values() if df is not None and len(df))
            session_date = last_dates.most_common(1)[0][0]
            self._session_date = session_date
            nifty_fn, vix_fn = self._idx_fns(idx, session_date)
            session_done = (session_date < t0.date()) or t0.time() >= time(15, 40)

            def get_day(sym):
                df = intr.get(sym)
                dly = self._daily.get(sym)
                if df is None or dly is None or df.empty:
                    return None, None, None, None
                today, prev = session_split(df)
                if today.index[-1].date() != session_date or len(today) < 1:
                    return None, None, None, None
                atr = atr_series(df)
                return today, prev, atr[df.index.date == session_date], dly

            days, raw_calls, pre, chg_by_sector, adv, dec, last_bar, tags_by_sym = self._analyze_session(
                symbols, session_date, get_day, nifty_fn, session_done, st, compute_pre=True
            )

            for sym in days:
                if sym not in self._mc_hist and sym in self._hist:
                    self._mc_hist[sym] = montecarlo.build_hist(self._hist[sym], session_date)

            def mc_for(sym, snap, side):
                h = self._mc_hist.get(sym)
                if h is None:
                    return None
                d = days[sym]
                return montecarlo.simulate(h, slot_of(d["index"][snap["asof_i"]]), side,
                                           snap["entry"], snap["sl"], snap["t1"],
                                           seed_key=f"{session_date}|{sym}|{side}|{snap['i']}")

            if st["stocks_enabled"]:
                paper_ctx = {
                    "nifty": nifty_fn, "vix": vix_fn, "mc": mc_for, "sector_of": self._sector,
                    "min_setups": st["stock_min_setups"], "min_score": st["stock_min_score"],
                    "risk_pct": st["stock_risk_pct"],
                }
                paper_trades, decisions = simulate_day(raw_calls, days, session_date, session_done, "live", paper_ctx)
            else:
                paper_trades, decisions = [], {}
            for tr in paper_trades:
                dd = days.get(tr["symbol"])
                tr["ltp"] = round(float(dd["c"][-1]), 2) if dd is not None else None
            paper_summary = summarize_day(paper_trades)

            # Index options
            opt_err, opt_raw, opt_pub = None, {}, {}
            try:
                opt_raw = options.run_day(session_date, idx, session_done, "live", st,
                                          provider=self.provider, live=True)
                opt_pub = options.public_state(opt_raw, st, session_done)
            except Exception as exc:
                log.exception("Options run failed")
                opt_err = str(exc)
                opt_pub = {"_error": opt_err}

            ui_calls = []
            for c in raw_calls:
                sym, side = c["symbol"], c["side"]
                d = days[sym]
                snap = c["snaps"][-1]
                best = snap["best"]
                key = call_key(c, session_date)
                res = outcome(d, {"side": side, "i": snap["i"], "entry": snap["entry"], "risk": snap["risk"]}, session_done)
                fresh = snap["asof_i"] >= len(d["c"]) - config.FRESH_BARS and not session_done
                qty = int((config.CAPITAL * st["stock_risk_pct"] / 100) // snap["risk"]) if snap["risk"] > 0 else 0
                qty = min(qty, int((config.CAPITAL * config.LEVERAGE) // snap["entry"]) if snap["entry"] > 0 else 0)
                ui_calls.append({
                    "id": key, "symbol": sym, "sector": self._sector.get(sym, "Other"),
                    "side": side, "time": d["times"][snap["i"]].strftime("%H:%M"),
                    "asof_time": snap["asof_time"], "n": snap["n"], "score": snap["score"],
                    "best_score": snap["best_score"], "conflict": snap["conflict"],
                    "sector_ok": snap["sector_ok"], "sector_chg": snap["sector_chg"],
                    "room_r": snap["room_r"], "rvol": best["rvol"], "rs": best["rs"],
                    "chg": best["chg"], "last": _f(d["c"][-1]), "fresh": fresh,
                    "parts": best["parts"], "tags": tags_by_sym.get(sym, []),
                    "setups": [{"setup": m["setup"], "time": m["time"], "score": m["score"]} for m in c["members"]],
                    "plan": {
                        "entry": snap["entry"], "sl": snap["sl"], "t1": snap["t1"], "t2": snap["t2"],
                        "risk_ps": round(snap["risk"], 2),
                        "risk_pct": round(snap["risk"] / snap["entry"] * 100, 2) if snap["entry"] else 0,
                        "qty": qty, "risk_amt": round(qty * snap["risk"], 0),
                    },
                    "status": res["status"], "r_now": res["r"], "mfe": res["mfe"],
                    "guard": static_guard(snap, side, d, st["stock_risk_pct"]), "paper": decisions.get(key),
                })

            ui_calls.sort(key=lambda x: (-x["fresh"], -x["score"], -x["n"]))
            pre.sort(key=lambda x: -x["wscore"])
            sectors = sorted(({"sector": k, "chg": round(float(np.mean(v)), 2), "n": len(v)}
                              for k, v in chg_by_sector.items()), key=lambda x: -x["chg"])

            # Alerts
            for c in ui_calls:
                prev_n = self._seen.get(c["id"])
                self._seen[c["id"]] = c["n"]
                if c["score"] >= config.ALERT_SCORE and (c["fresh"] or self.state["scan_no"] > 0):
                    arrow = "▲" if c["side"] > 0 else "▼"
                    if prev_n is None:
                        self._alerts.insert(0, {
                            "t": t0.strftime("%H:%M:%S"), "id": c["id"], "kind": "CALL",
                            "v": {"type": "call", "sym": c["symbol"], "side": c["side"], "n": c["n"], "score": c["score"], "new": True},
                            "text": f'{c["symbol"]} {arrow} {"+".join(s["setup"] for s in c["setups"])} ({c["score"]}) @ {c["plan"]["entry"]}',
                        })
                    elif c["n"] > prev_n:
                        self._alerts.insert(0, {
                            "t": t0.strftime("%H:%M:%S"), "id": c["id"], "kind": f"{c['n']}/4",
                            "v": {"type": "call", "sym": c["symbol"], "side": c["side"], "n": c["n"], "score": c["score"], "new": False},
                            "text": f'{c["symbol"]} {arrow} {c["setups"][-1]["setup"]} confirmation ({c["score"]})',
                        })
            for tr in paper_trades:
                pkey = f"P|{tr['trade_id']}|{tr['status']}|{tr.get('exit_reason')}"
                if pkey not in self._seen and self.state["scan_no"] > 0:
                    self._seen[pkey] = 1
                    self._alerts.insert(0, {
                        "t": t0.strftime("%H:%M:%S"), "id": tr["trade_id"], "kind": "PAPER",
                        "v": {"type": "stock", "sym": tr["symbol"], "side": tr["side"], "status": tr["status"], "exit": tr["exit_reason"], "pnl": tr["net_pnl"]},
                        "text": f'{tr["symbol"]} {tr["side"]} {tr["exit_reason"]} ₹{tr["net_pnl"]:+.0f}',
                    })
            for ix, ov in (opt_pub or {}).items():
                if ix.startswith("_"):
                    continue
                for tr in ov.get("trades", []):
                    okey = f"O|{tr['trade_id']}|{tr['status']}|{tr.get('exit_reason')}"
                    if okey not in self._seen and self.state["scan_no"] > 0:
                        self._seen[okey] = 1
                        self._alerts.insert(0, {
                            "t": t0.strftime("%H:%M:%S"), "id": tr["trade_id"], "kind": "OPTION",
                            "v": {"type": "option", "sym": tr["index"], "strike": tr["strike"], "opt": tr["opt_type"], "status": tr["status"], "exit": tr["exit_reason"], "pnl": tr["net_pnl"]},
                            "text": f'{tr["index"]} {tr["strike"]} {tr["opt_type"]} {tr["status"]} {tr["exit_time"] or tr["entry_time"]} ₹{tr["net_pnl"]:+.0f}',
                        })
            self._alerts = self._alerts[:50]

            header = self._index_block(idx)
            header.update({
                "adv": int(adv), "dec": int(dec), "session": session_date.isoformat(),
                "market": self.market_status(session_date),
                "data_time": last_bar.strftime("%H:%M") if last_bar is not None else None,
                "source": self.provider.name, "universe": f"{config.UNIVERSE} ({len(days)} stocks)",
            })

            with self.lock:
                self._days = days
                self._last_idx = idx
                self._last_raw_calls = raw_calls
                self._last_nifty_fn = nifty_fn
                self._last_vix_fn = vix_fn
                self._last_session_done = session_done
                self.state.update({
                    "status": "ok", "error": None, "calls": ui_calls, "premarket": pre[:30],
                    "sectors": sectors, "header": header, "alerts": self._alerts,
                    "source": self._source_info(), "settings": st, "settings_all": settings.load_all(),
                    "paper": {"trades": [{k: v for k, v in t.items() if not k.startswith("_")} for t in paper_trades],
                              "summary": paper_summary},
                    "options": opt_pub,
                    "scan_no": self.state["scan_no"] + 1,
                    "scanned_at": t0.strftime("%H:%M:%S"),
                    "took": round((now_ist() - t0).total_seconds(), 1),
                    "config": {
                        "min_score": config.MIN_SCORE, "alert_score": config.ALERT_SCORE,
                        "paper_min": st["stock_min_score"], "capital": config.CAPITAL,
                        "risk_pct": st["stock_risk_pct"], "t1_r": config.T1_R, "t2_r": config.T2_R,
                        "max_trades": config.MAX_TRADES_PER_DAY, "max_open": config.MAX_OPEN_TRADES,
                        "daily_loss_pct": config.DAILY_LOSS_LIMIT_PCT, "square_off": config.SQUARE_OFF,
                    },
                    "setup_info": SETUP_INFO,
                })

            self._journal(session_date, "live", ui_calls, paper_trades, opt_raw)
            log.info("Scan #%d: %d stocks, %d calls, %d paper trades, %.1fs",
                     self.state["scan_no"], len(days), len(ui_calls), len(paper_trades), self.state["took"])
        except Exception as exc:
            log.exception("Scan fail")
            with self.lock:
                self.state.update({"status": "error", "error": str(exc)})

    # ================= backfill (custom range / 60-day paper trading) =================
    def backfill(self, force=False, from_date=None, to_date=None):
        if not self._bf_lock.acquire(blocking=False):
            return
        try:
            st = settings.for_mode("backtest")
            f_dt = date.fromisoformat(from_date) if isinstance(from_date, str) and from_date else from_date
            t_dt = date.fromisoformat(to_date) if isinstance(to_date, str) and to_date else to_date
            with self.lock:
                self.state["backfill"] = {"status": "download", "done": 0, "total": 0,
                                          "msg": f"Loading {f_dt} → {t_dt} data…" if (f_dt and t_dt) else "Loading 60-day data…"}
            uni = load_universe()
            if not self._sector:
                self._sector = dict(uni)
            symbols = [s for s, _ in uni]
            if not self._daily:
                self._daily = self.provider.daily(symbols, "2y" if f_dt else "1y")
            need_range = bool(f_dt and t_dt and hasattr(self.provider, "intraday_range"))
            if not self._hist or force or self._hist_date != date.today() or need_range:
                if need_range:
                    self._hist = self.provider.intraday_range(symbols, f_dt, t_dt)
                    self._hist_idx = self.provider.indices_range(f_dt, t_dt)
                else:
                    self._hist = self.provider.intraday(symbols, config.TM_DAYS)
                    self._hist_idx = self.provider.indices(config.TM_DAYS)
                self._hist_bundle = make_bundle(self._hist)
                self._hist_date = date.today()
                if self._session_date:
                    for sym, df in self._hist.items():
                        self._mc_hist[sym] = montecarlo.build_hist(df, self._session_date)

            all_dates = sorted({d for b in self._hist_bundle.values() for d in b["groups"]})
            cutoff = self._session_date or date.today()
            hist_dates = [d for d in all_dates if d < cutoff and (not f_dt or d >= f_dt) and (not t_dt or d <= t_dt)]
            if not force:
                todo = [d for d in hist_dates
                        if not (config.JOURNAL_DIR / "backtest" / "paper" / f"{d.isoformat()}.csv").exists()
                        or not (config.JOURNAL_DIR / "backtest" / "options" / f"{d.isoformat()}.csv").exists()]
            else:
                todo = hist_dates

            total = len(todo)
            with self.lock:
                self.state["backfill"] = {"status": "running", "done": 0, "total": total, "msg": f"0/{total}"}

            mc_rows = {sym: montecarlo.build_day_rows(self._hist.get(sym)) for sym in symbols if sym in self._hist}

            for idx_i, dday in enumerate(todo, 1):
                nifty_fn, vix_fn = self._idx_fns(self._hist_idx or {}, dday)

                def get_day(sym, _dday=dday):
                    b = self._hist_bundle.get(sym)
                    dly = self._daily.get(sym)
                    if not b or dly is None or _dday not in b["groups"]:
                        return None, None, None, None
                    s0, s1 = b["groups"][_dday]
                    df = b["df"]
                    today = df.iloc[s0:s1]
                    prev = df.iloc[max(0, s0 - 400):s0]
                    return today, prev, b["atr"].iloc[s0:s1], dly

                days, raw_calls, _, _, _, _, _, _ = self._analyze_session(
                    symbols, dday, get_day, nifty_fn, session_done=True, st=st, compute_pre=False
                )

                mc_day = {}
                def mc_for(sym, snap, side, _dday=dday, _days=days, _mc_day=mc_day):
                    if sym not in _mc_day:
                        _mc_day[sym] = montecarlo.hist_from_rows(mc_rows.get(sym, []), _dday)
                    h = _mc_day[sym]
                    if h is None:
                        return None
                    d = _days[sym]
                    return montecarlo.simulate(h, slot_of(d["index"][snap["asof_i"]]), side,
                                               snap["entry"], snap["sl"], snap["t1"],
                                               seed_key=f"{_dday}|{sym}|{side}|{snap['i']}")

                if st["stocks_enabled"]:
                    paper_ctx = {
                        "nifty": nifty_fn, "vix": vix_fn, "mc": mc_for, "sector_of": self._sector,
                        "min_setups": st["stock_min_setups"], "min_score": st["stock_min_score"],
                        "risk_pct": st["stock_risk_pct"],
                    }
                    paper_trades, decisions = simulate_day(raw_calls, days, dday, True, "backtest", paper_ctx)
                else:
                    paper_trades, decisions = [], {}

                call_rows = []
                for c in raw_calls:
                    sym, side = c["symbol"], c["side"]
                    d = days[sym]
                    snap = c["snaps"][-1]
                    key = call_key(c, dday)
                    res = outcome(d, {"side": side, "i": snap["i"], "entry": snap["entry"], "risk": snap["risk"]}, True)
                    dec = decisions.get(key) or {}
                    call_rows.append({
                        "date": dday.isoformat(), "mode": "backtest", "symbol": sym,
                        "sector": self._sector.get(sym, "Other"), "side": "BUY" if side > 0 else "SELL",
                        "first_time": d["times"][snap["i"]].strftime("%H:%M"), "asof_time": snap["asof_time"],
                        "setups": "+".join(snap["setups"]), "confluence": snap["n"],
                        "conflict": int(snap["conflict"]), "score": snap["score"],
                        "entry": snap["entry"], "sl": snap["sl"], "t1": snap["t1"],
                        "status": res["status"], "r": res["r"],
                        "paper_status": dec.get("status"), "paper_reason": dec.get("reason"),
                    })

                opt_raw = options.run_day(dday, self._hist_idx or {}, True, "backtest", st)
                self._write_backtest(dday, call_rows, paper_trades, opt_raw)
                with self.lock:
                    self.state["backfill"] = {"status": "running", "done": idx_i, "total": total,
                                              "msg": f"{idx_i}/{total} days"}

            msg = f"Done: {len(hist_dates)} days in journal"
            with self.lock:
                self.state["backfill"] = {"status": "done", "done": len(hist_dates), "total": len(hist_dates), "msg": msg}
            log.info("Backfill done (%d new days)", total)
        except Exception as exc:
            log.exception("Backfill fail")
            with self.lock:
                self.state["backfill"] = {"status": "error", "done": 0, "total": 0, "msg": str(exc)}
        finally:
            self._bf_lock.release()

    # ================= chart / mc / journal =================
    def call_mc(self, call_id):
        with self.lock:
            c = next((x for x in self.state["calls"] if x["id"] == call_id), None)
            d = self._days.get(c["symbol"]) if c else None
            sdate = self._session_date
        if not c or not d:
            return None
        sym = c["symbol"]
        if sym not in self._mc_hist:
            df = self._hist.get(sym)
            if df is None:
                df = self.provider.intraday([sym], config.TM_DAYS).get(sym)
                if df is not None:
                    self._hist[sym] = df
            if df is not None and sdate:
                self._mc_hist[sym] = montecarlo.build_hist(df, sdate)
        hist = self._mc_hist.get(sym)
        if hist is None:
            return None
        ti = next((i for i, tm in enumerate(d["times"]) if tm.strftime("%H:%M") == c["asof_time"]), None)
        if ti is None:
            return None
        p = c["plan"]
        return montecarlo.simulate(hist, slot_of(d["index"][ti]), c["side"], p["entry"], p["sl"], p["t1"],
                                   seed_key=call_id)

    def chart(self, sym):
        with self.lock:
            d = self._days.get(sym)
            trades = [t for t in self.state["paper"]["trades"] if t["symbol"] == sym]
        if not d:
            return None
        return {
            "symbol": sym, "t": [x.strftime("%H:%M") for x in d["index"]],
            "o": d["o"].round(2).tolist(), "h": d["h"].round(2).tolist(), "l": d["l"].round(2).tolist(),
            "c": d["c"].round(2).tolist(), "v": d["v"].tolist(), "vwap": np.round(d["vwap"], 2).tolist(),
            "levels": {"PDH": _f(d["pdh"]), "PDL": _f(d["pdl"]), "ORH": _f(d["orh"]), "ORL": _f(d["orl"])},
            "trades": [{"entry_time": t["entry_time"], "entry": t["entry"], "legs": t.get("legs", "")} for t in trades],
        }

    def _opt_rows(self, opt_raw):
        return [t for v in (opt_raw or {}).values() for r in sorted(v["by_rule"]) for t in v["by_rule"][r]]

    def _journal(self, session_date, mode, ui_calls, paper_trades, opt_raw=None):
        call_rows = [{
            "date": session_date.isoformat(), "mode": mode, "symbol": c["symbol"], "sector": c["sector"],
            "side": "BUY" if c["side"] > 0 else "SELL", "first_time": c["time"], "asof_time": c["asof_time"],
            "setups": "+".join(s["setup"] for s in c["setups"]), "confluence": c["n"],
            "conflict": int(c["conflict"]), "score": c["score"], "entry": c["plan"]["entry"],
            "sl": c["plan"]["sl"], "t1": c["plan"]["t1"], "status": c["status"], "r": c["r_now"],
            "paper_status": (c.get("paper") or {}).get("status"),
            "paper_reason": (c.get("paper") or {}).get("reason"),
        } for c in ui_calls]
        write_csv(config.JOURNAL_DIR / mode / "calls" / f"{session_date.isoformat()}.csv", CALL_FIELDS, call_rows)
        write_csv(config.JOURNAL_DIR / mode / "paper" / f"{session_date.isoformat()}.csv", TRADE_FIELDS, paper_trades)
        if opt_raw:
            write_csv(config.JOURNAL_DIR / mode / "options" / f"{session_date.isoformat()}.csv",
                      options.OPT_FIELDS, self._opt_rows(opt_raw))

    def _write_backtest(self, session_date, call_rows, paper_trades, opt_raw=None):
        write_csv(config.JOURNAL_DIR / "backtest" / "calls" / f"{session_date.isoformat()}.csv", CALL_FIELDS, call_rows)
        write_csv(config.JOURNAL_DIR / "backtest" / "paper" / f"{session_date.isoformat()}.csv", TRADE_FIELDS, paper_trades)
        write_csv(config.JOURNAL_DIR / "backtest" / "options" / f"{session_date.isoformat()}.csv",
                  options.OPT_FIELDS, self._opt_rows(opt_raw))

    def report(self, mode="backtest", book="stocks", rule=None):
        if book == "options":
            return analytics.options_report(mode, rule)
        return analytics.report(mode)

    def journal_csv(self, mode="backtest", book="stocks"):
        kind = "options" if book == "options" else "paper"
        fields = options.OPT_FIELDS if book == "options" else TRADE_FIELDS
        rows = analytics.load(kind, mode)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
        return buf.getvalue()
