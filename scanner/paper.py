"""
Paper trading: calls var KAGDAVARCHE trades. Broker la koni-hi order jat nahi.

Niyam (config.py madhe badlu shakta):
  - Call cha score >= 70 ani Risk Guard PASS asel tarach trade
  - Entry: signal candle nantarchya candle chya OPEN la (kharya bajarasarkha)
  - Qty: capital chya 1% risk / (entry - SL), capital x 5 (MIS) maryadet
  - T1 (1.5R) la ardhe qty bahir, urlelyacha SL entry var (breakeven), urlele T2 (3R) la
  - Ekach candle madhe SL ani T1 donhi = SL dharla (surakshit)
  - 15:15 la sagle band (square-off)
  - Divsala max 5 trades, ekach veli max 3, ekach stock var divsat ekach trade
  - Aajcha tota 3% zala ki navin trade band
  - Kharch: brokerage, STT, exchange, SEBI, stamp duty, GST (Indian intraday)
"""
from datetime import time

from . import config
from .calls import static_guard
from .montecarlo import slot_of

_sq = time(*map(int, config.SQUARE_OFF.split(":")))

TRADE_FIELDS = [
    "trade_id", "date", "mode", "symbol", "sector", "side", "setups", "confluence", "conflict",
    "score", "trend", "volume", "rs_pts", "setup_pts", "room_pts", "rvol", "rs_vs_nifty", "room_r",
    "signal_time", "entry_time", "signal_price", "entry", "slippage", "sl", "t1", "t2", "qty", "risk_amt",
    "status", "result", "exit_time", "exit_reason", "legs", "avg_exit", "gross_pnl", "charges", "net_pnl",
    "r_multiple", "mfe_r", "mae_r", "hold_min", "nifty_chg", "vix", "sector_chg", "mc_t1", "mc_sl", "mc_exp_r",
]


def call_key(call, sdate):
    return f"{sdate}|{call['symbol']}|{call['side']}|{call['snaps'][0]['i']}"


def charges(orders, buy_val, sell_val):
    """orders = [value, ...] pratyek order chi kimmat."""
    brok = sum(min(config.BROKERAGE_PER_ORDER, 0.0003 * v) for v in orders)
    stt = 0.00025 * sell_val
    exch = 0.0000297 * (buy_val + sell_val)
    sebi = 0.000001 * (buy_val + sell_val)
    stamp = 0.00003 * buy_val
    gst = 0.18 * (brok + exch + sebi)
    return round(brok + stt + exch + sebi + stamp + gst, 2)


def pick_candidate(call, d, min_setups=1, min_score=None):
    """First snapshot that meets the setup rule, score and static guard. (snap, checks, reason)"""
    min_score = config.PAPER_MIN_SCORE if min_score is None else min_score
    last_reason, last_checks = None, None
    for snap in call["snaps"]:
        checks = static_guard(snap, call["side"], d)
        if snap["n"] < min_setups:
            last_reason, last_checks = f"Setups {snap['n']}/{min_setups} (rule needs {min_setups})", checks
            continue
        if snap["score"] < min_score:
            last_reason, last_checks = f"Score {snap['score']} < {min_score}", checks
            continue
        bad = [c for c in checks if not c["ok"]]
        if bad:
            last_reason, last_checks = "Risk Guard: " + bad[0]["t"], checks
            continue
        return snap, checks, None
    return None, last_checks, last_reason


def _close_trade(tr, exit_time, reason, session_done, cur_price=None):
    side, entry, qty = tr["side_n"], tr["entry"], tr["qty"]
    rem = tr["rem_qty"]
    if rem > 0 and cur_price is not None:
        tr["_legs"].append((exit_time, reason, rem, round(float(cur_price), 2)))
        tr["rem_qty"] = 0

    orders = [entry * qty] + [q * px for _, _, q, px in tr["_legs"]]
    if side > 0:
        buy_val = entry * qty
        sell_val = sum(q * px for _, _, q, px in tr["_legs"])
        gross = sell_val - buy_val
    else:
        sell_val = entry * qty
        buy_val = sum(q * px for _, _, q, px in tr["_legs"])
        gross = sell_val - buy_val

    chg = charges(orders, buy_val, sell_val)
    net = round(gross - chg, 2)
    risk_amt = tr["risk_amt"] or 1.0
    exited_qty = sum(q for _, _, q, _ in tr["_legs"])
    avg_exit = round(sum(q * px for _, _, q, px in tr["_legs"]) / exited_qty, 2) if exited_qty else entry

    if tr["rem_qty"] == 0:
        status = "CLOSED"
        result = "WIN" if net > 0 else "LOSS" if net < 0 else "EVEN"
        et = exit_time
    else:
        # Mark-to-market unrealized if still open
        u_gross = side * (cur_price - entry) * rem if cur_price is not None else 0.0
        net = round(gross + u_gross - chg, 2)
        status = "OPEN"
        result = "OPEN"
        et = None

    hold = 0
    if et:
        h1, m1 = map(int, tr["entry_time"].split(":"))
        h2, m2 = map(int, et.split(":"))
        hold = max(0, (h2 * 60 + m2) - (h1 * 60 + m1))

    tr.update({
        "status": status, "result": result, "exit_time": et, "exit_reason": reason if status == "CLOSED" else "OPEN",
        "legs": " | ".join(f"{t} {r} {q}@{px:.2f}" for t, r, q, px in tr["_legs"]),
        "avg_exit": avg_exit, "gross_pnl": round(gross, 2), "charges": chg, "net_pnl": net,
        "r_multiple": round(net / risk_amt, 2),
        "mfe_r": round(tr["_mfe"], 2), "mae_r": round(tr["_mae"], 2), "hold_min": hold,
    })
    return net


def simulate_day(calls, days, sdate, session_done, mode, ctx):
    """
    calls: build_calls che output (sagle stocks). days: sym -> prepared day.
    ctx: {"nifty": fn(ts), "vix": fn(ts), "sector": fn(sym, i), "mc": fn(sym, snap, side), "sector_of": dict}
    Parat: (trades, decisions)  decisions[call_key] = {"status", "reason", "checks", "trade_id"}
    """
    decisions, cands = {}, []
    for c in calls:
        d = days[c["symbol"]]
        key = call_key(c, sdate)
        snap, checks, reason = pick_candidate(c, d, ctx.get("min_setups", 1), ctx.get("min_score"))
        if not snap:
            decisions[key] = {"status": "SKIP", "reason": reason, "checks": checks}
            continue
        ei = snap["asof_i"] + 1
        if ei >= len(d["c"]):
            decisions[key] = {"status": "WAITING", "reason": "Waiting for next candle (entry at its open)",
                              "checks": checks}
            continue
        cands.append({"call": c, "snap": snap, "checks": checks, "ei": ei, "key": key,
                      "slot": slot_of(d["index"][ei])})
        decisions[key] = {"status": "PENDING", "reason": None, "checks": checks}

    slot_map = {s: {slot_of(ts): i for i, ts in enumerate(d["index"])} for s, d in days.items()}
    all_slots = sorted({sl for m in slot_map.values() for sl in m} | {x["slot"] for x in cands})
    cands_by_slot = {}
    for x in sorted(cands, key=lambda z: (z["slot"], -z["snap"]["score"], z["call"]["symbol"])):
        cands_by_slot.setdefault(x["slot"], []).append(x)

    open_tr, done, traded = [], [], set()
    realized = 0.0
    loss_limit = config.CAPITAL * config.DAILY_LOSS_LIMIT_PCT / 100

    for sl in all_slots:
        # 1) Exit / update open trades at slot sl
        still_open = []
        for tr in open_tr:
            sym = tr["symbol"]
            d = days[sym]
            i = slot_map[sym].get(sl)
            if i is None or i < tr["_ei"]:
                still_open.append(tr)
                continue
            hi, lo, cl, tm = float(d["h"][i]), float(d["l"][i]), float(d["c"][i]), d["times"][i]
            tstr = tm.strftime("%H:%M")
            side, entry, risk = tr["side_n"], tr["entry"], tr["_risk"]
            tr["_mfe"] = max(tr["_mfe"], (hi - entry) / risk if side > 0 else (entry - lo) / risk)
            tr["_mae"] = max(tr["_mae"], (entry - lo) / risk if side > 0 else (hi - entry) / risk)

            hit_sl = (lo <= tr["_cur_sl"]) if side > 0 else (hi >= tr["_cur_sl"])
            hit_t1 = (not tr["_t1_hit"]) and ((hi >= tr["t1"]) if side > 0 else (lo <= tr["t1"]))
            hit_t2 = tr["_t1_hit"] and ((hi >= tr["t2"]) if side > 0 else (lo <= tr["t2"]))

            if hit_sl:
                reason = "T1+BE" if tr["_t1_hit"] else "SL"
                pnl = _close_trade(tr, tstr, reason, session_done, tr["_cur_sl"])
                realized += pnl
                done.append(tr)
                continue

            if hit_t1:
                q1 = tr["qty"] // 2
                if q1 > 0:
                    tr["_legs"].append((tstr, "T1", q1, tr["t1"]))
                    tr["rem_qty"] -= q1
                tr["_t1_hit"] = True
                tr["_cur_sl"] = entry
                if (hi >= tr["t2"]) if side > 0 else (lo <= tr["t2"]):
                    pnl = _close_trade(tr, tstr, "T1+T2", session_done, tr["t2"])
                    realized += pnl
                    done.append(tr)
                    continue
            elif hit_t2:
                pnl = _close_trade(tr, tstr, "T1+T2", session_done, tr["t2"])
                realized += pnl
                done.append(tr)
                continue

            if tm >= _sq:
                reason = "T1+TIME" if tr["_t1_hit"] else "TIME"
                pnl = _close_trade(tr, tstr, reason, session_done, cl)
                realized += pnl
                done.append(tr)
                continue

            still_open.append(tr)
        open_tr = still_open

        # 2) Enter new candidates at slot sl
        for cand in cands_by_slot.get(sl, []):
            c, snap, ei, key = cand["call"], cand["snap"], cand["ei"], cand["key"]
            sym, side = c["symbol"], c["side"]
            d = days[sym]

            if len(done) + len(open_tr) >= config.MAX_TRADES_PER_DAY:
                decisions[key] = {"status": "BLOCK", "reason": f"Daily limit of {config.MAX_TRADES_PER_DAY} trades reached",
                                  "checks": cand["checks"]}
                continue
            if len(open_tr) >= config.MAX_OPEN_TRADES:
                decisions[key] = {"status": "BLOCK", "reason": f"{config.MAX_OPEN_TRADES} trades already open",
                                  "checks": cand["checks"]}
                continue
            if sym in traded:
                decisions[key] = {"status": "BLOCK", "reason": "Already traded this stock today",
                                  "checks": cand["checks"]}
                continue
            if realized <= -loss_limit:
                decisions[key] = {"status": "BLOCK",
                                  "reason": f"Daily loss limit {config.DAILY_LOSS_LIMIT_PCT}% reached, trading stopped",
                                  "checks": cand["checks"]}
                continue

            entry = round(float(d["o"][ei]), 2)
            sl_px = snap["sl"]
            risk = abs(entry - sl_px)
            if side * (entry - sl_px) <= 0 or (risk / entry * 100 if entry else 99) > config.MAX_RISK_PCT_OF_PRICE:
                decisions[key] = {"status": "BLOCK", "reason": "SL too wide after open",
                                  "checks": cand["checks"]}
                continue

            qty = int((config.CAPITAL * ctx.get("risk_pct", config.RISK_PCT) / 100) // risk) if risk > 0 else 0
            qty = min(qty, int((config.CAPITAL * config.LEVERAGE) // entry) if entry > 0 else 0)
            if qty < 1:
                decisions[key] = {"status": "BLOCK", "reason": "Qty 0 (exceeds capital limit)",
                                  "checks": cand["checks"]}
                continue

            ts_sig = d["index"][snap["asof_i"]]
            ts_ent = d["index"][ei]
            t1 = round(entry + side * risk * config.T1_R, 2)
            t2 = round(entry + side * risk * config.T2_R, 2)
            tid = f"{sdate}-{sym}-{'B' if side > 0 else 'S'}-{ts_sig.strftime('%H%M')}"
            best = snap["best"]
            mc = ctx["mc"](sym, snap, side) if ctx.get("mc") else None

            tr = {
                "trade_id": tid, "date": sdate.isoformat(), "mode": mode, "symbol": sym,
                "sector": ctx["sector_of"].get(sym, "Other"), "side": "BUY" if side > 0 else "SELL",
                "side_n": side, "setups": "+".join(snap["setups"]), "confluence": snap["n"],
                "conflict": int(snap["conflict"]), "score": snap["score"],
                "trend": best["parts"]["trend"], "volume": best["parts"]["volume"],
                "rs_pts": best["parts"]["rs"], "setup_pts": best["parts"]["setup"],
                "room_pts": best["parts"]["room"], "rvol": best["rvol"], "rs_vs_nifty": best["rs"],
                "room_r": snap["room_r"], "signal_time": ts_sig.strftime("%H:%M"),
                "entry_time": ts_ent.strftime("%H:%M"), "signal_price": snap["entry"], "entry": entry,
                "slippage": round(side * (entry - snap["entry"]), 2), "sl": sl_px, "t1": t1, "t2": t2,
                "qty": qty, "rem_qty": qty, "risk_amt": round(qty * risk, 2),
                "nifty_chg": round(ctx["nifty"](ts_ent), 2), "vix": round(ctx["vix"](ts_ent), 2),
                "sector_chg": snap["sector_chg"],
                "mc_t1": mc["t1_pct"] if mc else None, "mc_sl": mc["sl_pct"] if mc else None,
                "mc_exp_r": mc["exp_r"] if mc else None,
                "_ei": ei, "_risk": risk, "_cur_sl": sl_px, "_t1_hit": False, "_legs": [], "_mfe": 0.0, "_mae": 0.0,
            }
            traded.add(sym)
            open_tr.append(tr)
            decisions[key] = {"status": "TAKEN", "reason": None, "checks": cand["checks"], "trade_id": tid}

            # Check entry candle itself for immediate SL / T1
            hi, lo, cl, tm = float(d["h"][ei]), float(d["l"][ei]), float(d["c"][ei]), d["times"][ei]
            tstr = tm.strftime("%H:%M")
            tr["_mfe"] = max(tr["_mfe"], (hi - entry) / risk if side > 0 else (entry - lo) / risk)
            tr["_mae"] = max(tr["_mae"], (entry - lo) / risk if side > 0 else (hi - entry) / risk)
            if (lo <= sl_px) if side > 0 else (hi >= sl_px):
                pnl = _close_trade(tr, tstr, "SL", session_done, sl_px)
                realized += pnl
                done.append(tr)
                open_tr.pop()
            elif (hi >= t1) if side > 0 else (lo <= t1):
                q1 = qty // 2
                if q1 > 0:
                    tr["_legs"].append((tstr, "T1", q1, t1))
                    tr["rem_qty"] -= q1
                tr["_t1_hit"] = True
                tr["_cur_sl"] = entry
                if (hi >= t2) if side > 0 else (lo <= t2):
                    pnl = _close_trade(tr, tstr, "T1+T2", session_done, t2)
                    realized += pnl
                    done.append(tr)
                    open_tr.pop()

    # Finalize any still-open trades (either EOD if session_done or mark-to-market OPEN)
    for tr in open_tr:
        d = days[tr["symbol"]]
        last_px = float(d["c"][-1])
        last_t = d["times"][-1].strftime("%H:%M")
        if session_done:
            reason = "T1+TIME" if tr["_t1_hit"] else "TIME"
            pnl = _close_trade(tr, last_t, reason, True, last_px)
            realized += pnl
        else:
            _close_trade(tr, last_t, "OPEN", False, last_px)
        done.append(tr)

    done.sort(key=lambda t: (t["entry_time"], t["trade_id"]))
    for tr in done:
        for k, dec in decisions.items():
            if dec.get("trade_id") == tr["trade_id"]:
                dec["trade"] = {
                    "status": tr["status"], "result": tr["result"],
                    "net_pnl": tr["net_pnl"], "r_multiple": tr["r_multiple"],
                    "exit_reason": tr["exit_reason"],
                }
    return done, decisions


def summarize_day(trades):
    closed = [t for t in trades if t["status"] == "CLOSED"]
    opened = [t for t in trades if t["status"] == "OPEN"]
    realized = round(sum(t["net_pnl"] for t in closed), 2)
    unrealized = round(sum(t["net_pnl"] for t in opened), 2)
    return {
        "n": len(trades), "open": len(opened), "closed": len(closed),
        "wins": sum(t["result"] == "WIN" for t in closed),
        "losses": sum(t["result"] == "LOSS" for t in closed),
        "realized": realized, "unrealized": unrealized,
        "charges": round(sum(t["charges"] for t in trades), 2),
        "r": round(sum(t["r_multiple"] for t in trades), 2),
        "limit_trades": config.MAX_TRADES_PER_DAY,
        "limit_loss": round(config.CAPITAL * config.DAILY_LOSS_LIMIT_PCT / 100, 1),
        "net": round(realized + unrealized, 2),
    }
