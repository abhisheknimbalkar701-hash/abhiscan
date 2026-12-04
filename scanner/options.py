"""
Index options PAPER trading (NIFTY / BANK NIFTY). Nothing is ever sent to a broker.

Signals:  ORB / PDH / VWAP / FLAG on the index 5-min chart.
Rule:     trade when `min_setups` of the enabled setups agree (same direction, within 60 min).
Contract: BUY signal -> buy CE, SELL signal -> buy PE. Strike ATM (+/- shift).
          NIFTY weekly, BANK NIFTY monthly expiry.
Exits:    on INDEX levels: SL = setup structure, T1 = 1.5R (1 lot out, SL to entry), T2 = 3R, 15:15 square-off.
Premium:  Alice Blue real 5-min premium when connected (live), otherwise Black-Scholes estimate (IV = India VIX).
"""
import calendar
import math
from datetime import date, datetime, time, timedelta

import numpy as np

from . import config
from .data import prev_day_levels
from .setups import atr_series, prepare_day, scan_session

WINDOW = max(1, config.CONFLUENCE_WINDOW_MIN // 5)
_last = time(*map(int, config.LAST_SIGNAL_TIME.split(":")))
_sq = time(*map(int, config.SQUARE_OFF.split(":")))

OPT_FIELDS = [
    "trade_id", "date", "mode", "index", "rule", "setups", "side", "opt_type", "strike", "expiry", "dte",
    "signal_time", "entry_time", "spot_entry", "sl_index", "t1_index", "t2_index", "iv", "entry_prem",
    "sl_prem", "t1_prem", "t2_prem", "t1_hit",
    "lots", "qty", "risk_amt", "exit_time", "exit_reason", "legs", "avg_exit_prem", "ltp", "status",
    "result", "gross_pnl", "charges", "net_pnl", "r_multiple", "prem_ret_pct", "mfe_r", "premium_source",
]


# ---------------- expiry & Black-Scholes ----------------
def next_expiry(index, d):
    wd = config.EXPIRY_WEEKDAY
    if config.OPTION_INDEX[index]["expiry"] == "weekly":
        return d + timedelta(days=(wd - d.weekday()) % 7)

    def last_wd(y, m):
        last = date(y, m, calendar.monthrange(y, m)[1])
        return last - timedelta(days=(last.weekday() - wd) % 7)

    e = last_wd(d.year, d.month)
    if e < d:
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        e = last_wd(y, m)
    return e


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs(S, K, T, iv, typ, r=0.065):
    T = max(T, 1 / (365 * 24))
    sq = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (r + iv * iv / 2) * T) / sq
    d2 = d1 - sq
    if typ == "CE":
        return S * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2), _ncdf(d1)
    return K * math.exp(-r * T) * _ncdf(-d2) - S * _ncdf(-d1), _ncdf(d1) - 1


def years_to(expiry, ts):
    exp_dt = datetime.combine(expiry, time(15, 30)).replace(tzinfo=ts.tzinfo)
    return max((exp_dt - ts.to_pydatetime()).total_seconds(), 3600) / (365 * 86400)


def charges(buy_val, sell_val, orders):
    brok = sum(min(config.BROKERAGE_PER_ORDER, 0.0003 * v) for v in orders) if orders else 0
    exch = config.OPT_EXCH_TXN * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    return round(brok + config.OPT_STT_SELL * sell_val + exch + sebi + 0.00003 * buy_val + 0.18 * (brok + exch + sebi), 2)


# ---------------- premium source ----------------
class Premium:
    """Real premium from Alice Blue (live only) with Black-Scholes fallback."""

    def __init__(self, index, d, expiry, vix_fn, provider=None, live=False):
        self.index, self.d, self.expiry, self.vix_fn = index, d, expiry, vix_fn
        self.provider = provider if (live and hasattr(provider, "option_intraday")) else None
        self._series = {}

    def _api(self, strike, typ):
        k = (int(strike), typ)
        if k not in self._series:
            df = self.provider.option_intraday(self.index, strike, self.expiry, typ) if self.provider else None
            if df is not None and not df.empty:
                self._series[k] = {ts: float(c) for ts, c in zip(df.index, df.Close)}
            else:
                self._series[k] = None
        return self._series[k]

    def at(self, bar_i, strike, typ, which="Close"):
        ts = self.d["index"][bar_i]
        api = self._api(strike, typ)
        if api:
            px = api.get(ts)
            if px is not None and px > 0:
                return round(px, 2), "api"
        spot = float(self.d["o"][bar_i] if which == "Open" else self.d["c"][bar_i])
        iv = max(0.08, self.vix_fn(ts) / 100.0)
        p, _ = bs(spot, strike, years_to(self.expiry, ts), iv, typ)
        return round(max(1.0, p), 2), "est"


# ---------------- setup clustering & simulation ----------------
def _clusters(signals):
    """Group same-direction signals within 60 min."""
    out = []
    for side in (1, -1):
        mine = sorted([s for s in signals if s["side"] == side], key=lambda s: s["i"])
        k = 0
        while k < len(mine):
            first = mine[k]
            cl = [m for m in mine[k:] if m["i"] - first["i"] <= WINDOW]
            k += len(cl)
            out.append((side, cl))
    return sorted(out, key=lambda x: x[1][0]["i"])


def _pick_strike(spot, step, side, shift):
    atm = int(round(spot / step) * step)
    # BUY (CE): ITM is lower strike (-step); SELL (PE): ITM is higher strike (+step)
    return atm - side * shift * step


def _sim_rule(index, d, clusters, rule, st, expiry, sdate, session_done, mode, prem, vix_fn):
    meta = config.OPTION_INDEX[index]
    max_t = st["opt_max_trades"]
    daily_loss = st["opt_daily_loss"]
    dte = max(0, (expiry - sdate).days)
    budget = config.CAPITAL * st["opt_risk_pct"] / 100

    trades, waiting, skipped = [], [], []
    realized = 0.0
    last_exit_i = -1

    for side, cl in clusters:
        if len(trades) >= max_t or (daily_loss > 0 and realized <= -daily_loss):
            break
        if len(cl) < rule:
            continue
        trig = cl[rule - 1]
        if trig["i"] <= last_exit_i or d["times"][trig["i"]] > _last:
            continue
        ei = trig["i"] + 1
        if ei >= len(d["c"]):
            waiting.append({"side": side, "setups": [m["setup"] for m in cl[:rule]]})
            continue

        spot_e = float(d["o"][ei])
        sl_idx = max([m["sl"] for m in cl[:rule]], key=lambda x: abs(spot_e - x)) if side * (spot_e - cl[0]["sl"]) > 0 else cl[0]["sl"]
        if side * (spot_e - sl_idx) <= spot_e * config.OPT_MIN_RISK_PCT / 100:
            sl_idx = spot_e - side * spot_e * config.OPT_MIN_RISK_PCT / 100
        risk_idx = abs(spot_e - sl_idx)
        if risk_idx <= 0:
            continue
        if risk_idx / spot_e * 100 > config.OPT_MAX_RISK_PCT:
            skipped.append({"time": d["index"][ei].strftime("%H:%M"), "side": "BUY" if side > 0 else "SELL",
                            "why": f"index SL {risk_idx / spot_e * 100:.2f}% away (max {config.OPT_MAX_RISK_PCT}%)"})
            continue
        t1_idx = round(spot_e + side * risk_idx * config.T1_R, 2)
        t2_idx = round(spot_e + side * risk_idx * config.T2_R, 2)

        typ = "CE" if side > 0 else "PE"
        strike = _pick_strike(spot_e, meta["step"], side, st["strike_shift"])
        eprem, src = prem.at(ei, strike, typ, "Open")
        ts_sig, ts_ent = d["index"][trig["i"]], d["index"][ei]
        iv = round(vix_fn(ts_ent), 2)
        T_ent = years_to(expiry, ts_ent)
        iv_ent = max(0.08, iv / 100.0)
        sl_prem = round(max(0.5, bs(sl_idx, strike, T_ent, iv_ent, typ)[0]), 2)
        t1_prem = round(max(0.5, bs(t1_idx, strike, T_ent, iv_ent, typ)[0]), 2)
        t2_prem = round(max(0.5, bs(t2_idx, strike, T_ent, iv_ent, typ)[0]), 2)

        prem_risk = max(eprem - min(sl_prem, eprem * 0.95), 0.05)
        lots = min(st["opt_max_lots"], int(budget // (prem_risk * meta["lot"])))
        if lots < 1:
            skipped.append({"time": ts_ent.strftime("%H:%M"), "side": "BUY" if side > 0 else "SELL",
                            "risk_1lot": round(prem_risk * meta["lot"]), "budget": round(budget)})
            continue
        qty = lots * meta["lot"]
        risk_amt = round(max(1.0, prem_risk * qty), 2)

        rem_lots = lots
        cur_sl = sl_idx
        t1_hit = False
        legs = []
        orders = [eprem * qty]
        sell_val = 0.0
        buy_val = eprem * qty
        mfe_r = 0.0
        exit_time, exit_reason = None, "OPEN"

        for j in range(ei, len(d["c"])):
            hi, lo, cl_px, tm = float(d["h"][j]), float(d["l"][j]), float(d["c"][j]), d["times"][j]
            tstr = tm.strftime("%H:%M")
            mfe_r = max(mfe_r, (hi - spot_e) / risk_idx if side > 0 else (spot_e - lo) / risk_idx)

            hit_sl = (lo <= cur_sl) if side > 0 else (hi >= cur_sl)
            hit_t1 = (not t1_hit) and ((hi >= t1_idx) if side > 0 else (lo <= t1_idx))
            hit_t2 = t1_hit and ((hi >= t2_idx) if side > 0 else (lo <= t2_idx))

            if hit_sl:
                px, src2 = prem.at(j, strike, typ, "Close")
                if src2 == "api":
                    src = "api"
                q_out = rem_lots * meta["lot"]
                legs.append((tstr, "BE" if t1_hit else "SL", rem_lots, px))
                orders.append(px * q_out)
                sell_val += px * q_out
                rem_lots = 0
                exit_time, exit_reason = tstr, ("T1+BE" if t1_hit else "SL")
                last_exit_i = j
                break

            if hit_t1:
                t1_hit = True
                cur_sl = spot_e
                if lots >= 2:
                    px, src2 = prem.at(j, strike, typ, "Close")
                    if src2 == "api":
                        src = "api"
                    q_out = meta["lot"]
                    legs.append((tstr, "T1", 1, px))
                    orders.append(px * q_out)
                    sell_val += px * q_out
                    rem_lots -= 1
                if (hi >= t2_idx) if side > 0 else (lo <= t2_idx):
                    px, src2 = prem.at(j, strike, typ, "Close")
                    q_out = rem_lots * meta["lot"]
                    legs.append((tstr, "T2", rem_lots, px))
                    orders.append(px * q_out)
                    sell_val += px * q_out
                    rem_lots = 0
                    exit_time, exit_reason = tstr, "T1+T2"
                    last_exit_i = j
                    break
            elif hit_t2:
                px, src2 = prem.at(j, strike, typ, "Close")
                q_out = rem_lots * meta["lot"]
                legs.append((tstr, "T2", rem_lots, px))
                orders.append(px * q_out)
                sell_val += px * q_out
                rem_lots = 0
                exit_time, exit_reason = tstr, "T1+T2"
                last_exit_i = j
                break

            if tm >= _sq:
                px, src2 = prem.at(j, strike, typ, "Close")
                q_out = rem_lots * meta["lot"]
                legs.append((tstr, "TIME", rem_lots, px))
                orders.append(px * q_out)
                sell_val += px * q_out
                rem_lots = 0
                exit_time, exit_reason = tstr, ("T1+TIME" if t1_hit else "TIME")
                last_exit_i = j
                break

        ltp, _ = prem.at(len(d["c"]) - 1, strike, typ, "Close")
        if rem_lots > 0 and session_done:
            q_out = rem_lots * meta["lot"]
            tstr = d["times"][-1].strftime("%H:%M")
            legs.append((tstr, "TIME", rem_lots, ltp))
            orders.append(ltp * q_out)
            sell_val += ltp * q_out
            rem_lots = 0
            exit_time, exit_reason = tstr, ("T1+TIME" if t1_hit else "TIME")

        chg = charges(buy_val, sell_val, orders)
        mtm_sell = sell_val + rem_lots * meta["lot"] * ltp
        gross = round(mtm_sell - buy_val, 2)
        net = round(gross - chg, 2)
        if rem_lots == 0:
            realized += net
            status = "CLOSED"
            result = "WIN" if net > 0 else "LOSS" if net < 0 else "EVEN"
        else:
            status = "OPEN"
            result = "OPEN"

        exited_q = sum(l * meta["lot"] for _, _, l, _ in legs)
        avg_exit = round(sell_val / exited_q, 2) if exited_q else ltp
        trades.append({
            "trade_id": f"{sdate}-{index}-R{rule}-{ts_sig.strftime('%H%M')}",
            "date": sdate.isoformat(), "mode": mode, "index": index, "rule": rule,
            "setups": "+".join(m["setup"] for m in cl[:rule]),
            "side": "BUY" if side > 0 else "SELL", "opt_type": typ, "strike": strike,
            "expiry": expiry.isoformat(), "dte": dte,
            "signal_time": ts_sig.strftime("%H:%M"), "entry_time": ts_ent.strftime("%H:%M"),
            "spot_entry": round(spot_e, 2), "sl_index": round(sl_idx, 2),
            "t1_index": t1_idx, "t2_index": t2_idx, "iv": iv, "entry_prem": eprem,
            "sl_prem": sl_prem, "t1_prem": t1_prem, "t2_prem": t2_prem, "t1_hit": int(t1_hit),
            "lots": lots, "qty": qty, "risk_amt": risk_amt,
            "exit_time": exit_time, "exit_reason": exit_reason,
            "legs": " | ".join(f"{t} {r} {l}L@{px:.2f}" for t, r, l, px in legs),
            "avg_exit_prem": avg_exit, "ltp": ltp, "status": status, "result": result,
            "gross_pnl": gross, "charges": chg, "net_pnl": net,
            "r_multiple": round(net / risk_amt, 2) if risk_amt else 0.0,
            "prem_ret_pct": round((avg_exit / eprem - 1) * 100, 1) if eprem else 0.0,
            "mfe_r": round(float(mfe_r), 2), "premium_source": src,
        })
    return trades, waiting, skipped


def run_day(sdate, idx, session_done, mode, st, provider=None, live=False):
    """Run all 4 rules on each enabled index for one session date."""
    out = {}
    if not st.get("options_enabled", True):
        return out

    vix_blk = idx.get("VIX") or {}
    vix_intr = vix_blk.get("intraday")
    vix_day = vix_intr[vix_intr.index.date == sdate] if (vix_intr is not None and not vix_intr.empty) else None

    def vix_fn(ts):
        if vix_day is not None and not vix_day.empty:
            sub = vix_day.Close[vix_day.index <= ts]
            if len(sub):
                return float(sub.iloc[-1])
        return 13.0

    for name in st.get("option_indices", ["NIFTY", "BANKNIFTY"]):
        blk = idx.get(name) or {}
        intr, dly = blk.get("intraday"), blk.get("daily")
        if intr is None or intr.empty:
            continue
        day = intr[intr.index.date == sdate]
        if day.empty:
            continue
        lv = prev_day_levels(dly, sdate) if dly is not None else None
        if not lv:
            prev_days = intr[intr.index.date < sdate]
            if not prev_days.empty:
                last_d = prev_days.index[-1].date()
                pd_df = prev_days[prev_days.index.date == last_d]
                lv = {"pdh": float(pd_df.High.max()), "pdl": float(pd_df.Low.min()), "pdc": float(pd_df.Close.iloc[-1])}
        if not lv:
            continue

        atr = atr_series(intr)[intr.index.date == sdate]
        d = prepare_day(day, lv, atr)
        sigs = [s for s in scan_session(d) if s["setup"] in st["opt_setups"]]
        clusters = _clusters(sigs)
        expiry = next_expiry(name, sdate)
        prem = Premium(name, d, expiry, vix_fn, provider=provider, live=live)

        by_rule, wait_by_rule, skipped = {}, {}, {}
        for r in range(1, len(st["opt_setups"]) + 1):
            tr, wt, sk = _sim_rule(name, d, clusters, r, st, expiry, sdate, session_done, mode, prem, vix_fn)
            by_rule[r] = tr
            wait_by_rule[r] = wt
            skipped[r] = sk

        # Option chain around ATM (9 strikes: -4..+4)
        meta = config.OPTION_INDEX[name]
        spot = float(d["c"][-1])
        atm = int(round(spot / meta["step"]) * meta["step"])
        ts_last = d["index"][-1]
        iv_now = max(0.08, vix_fn(ts_last) / 100.0)
        T_now = years_to(expiry, ts_last)
        chain = []
        src_used = "est"
        for k in range(atm - 4 * meta["step"], atm + 5 * meta["step"], meta["step"]):
            ce, s1 = prem.at(len(d["c"]) - 1, k, "CE", "Close")
            pe, s2 = prem.at(len(d["c"]) - 1, k, "PE", "Close")
            _, delta = bs(spot, k, T_now, iv_now, "CE")
            if s1 == "api" or s2 == "api":
                src_used = "api"
            chain.append({"k": k, "ce": ce, "pe": pe, "delta": round(delta, 2), "atm": k == atm, "src": src_used})

        atm_row = chain[4]
        flow = None
        if clusters:
            sd, cl = clusters[-1]
            flow = {"side": sd, "steps": [{"setup": m["setup"], "time": d["times"][m["i"]].strftime("%H:%M")} for m in cl]}

        out[name] = {
            "name": meta["name"], "lot": meta["lot"], "expiry": expiry.isoformat(), "expiry_kind": meta["expiry"],
            "dte": max(0, (expiry - sdate).days), "spot": round(spot, 2), "pdc": round(lv["pdc"], 2),
            "iv": round(iv_now * 100, 1), "straddle": round(atm_row["ce"] + atm_row["pe"], 2),
            "premium_source": src_used, "chain": chain, "flow": flow,
            "chart": {
                "t": [x.strftime("%H:%M") for x in d["index"]],
                "o": d["o"].round(2).tolist(), "h": d["h"].round(2).tolist(),
                "l": d["l"].round(2).tolist(), "c": d["c"].round(2).tolist(),
                "vwap": np.round(d["vwap"], 2).tolist(),
                "levels": {"PDH": round(lv["pdh"], 2), "PDL": round(lv["pdl"], 2),
                           "ORH": round(d["orh"], 2), "ORL": round(d["orl"], 2)},
            },
            "signals": [{"setup": s["setup"], "side": s["side"], "time": d["times"][s["i"]].strftime("%H:%M")} for s in sigs],
            "n_setups": len(st["opt_setups"]),
            "by_rule": by_rule, "wait_by_rule": wait_by_rule, "skipped": skipped,
        }
    return out


def public_state(raw, st, session_done=False):
    if not raw:
        return {}
    rule = st["opt_min_setups"]
    out = {}
    for name, v in raw.items():
        cmp = []
        for r in range(1, v.get("n_setups", 4) + 1):
            tr = v["by_rule"][r]
            cmp.append({
                "rule": r, "n": len(tr),
                "entries": [t["entry_time"] for t in tr],
                "pnl": round(sum(t["net_pnl"] for t in tr), 0),
            })
        out[name] = {
            "name": v["name"], "lot": v["lot"], "expiry": v["expiry"], "expiry_kind": v["expiry_kind"],
            "dte": v["dte"], "spot": v["spot"], "pdc": v["pdc"], "iv": v["iv"], "straddle": v["straddle"],
            "premium_source": v["premium_source"], "chain": v["chain"], "flow": v["flow"],
            "chart": v["chart"], "signals": v["signals"],
            "n_setups": v.get("n_setups", 4), "rule": rule,
            "trades": v["by_rule"][rule], "waiting": v["wait_by_rule"][rule],
            "skipped": v.get("skipped", {}).get(rule, []),
            "risk_budget": round(config.CAPITAL * st["opt_risk_pct"] / 100),
            "compare": cmp,
        }
    return out
