"""
Ekatrit call (confluence) + Risk Guard.

Ekach stock + ekach disha che setups (60 min chya aat) = EKACH call.
  Entry  = pahila trigger
  SL     = sagalya setups madhla structure varun sarvat surakshit (2% maryadet)
  Score  = sarvat changla setup score + jasta setups bonus + sector bonus - conflict

Call vel-nusar "vadhto": 9:40 la ORB (1/4), 9:55 la VWAP jodla (2/4)...
Pratyek tappyacha "snapshot" thevla jato, mhanje paper trading la fakta tya veli
mahit asleli mahiti vaparli jate (bhavishyatli mahiti nahi).
"""
from datetime import time

from . import config

WINDOW_BARS = max(1, config.CONFLUENCE_WINDOW_MIN // 5)
_last = time(*map(int, config.LAST_SIGNAL_TIME.split(":")))


def _clip(x, lo=0, hi=100):
    return max(lo, min(hi, x))


def _snapshot(members, d, opposite, sector_chg, side):
    first = members[0]
    asof = members[-1]
    entry = first["plan"]["entry"]
    # SL: sarvat surakshit (entry pasun sarvat dur) pan maryadet
    cands = [first["plan"]["sl"]]
    for m in members[1:]:
        sl = m["plan"]["sl"]
        if side * (entry - sl) > 0 and abs(entry - sl) / entry * 100 <= config.MAX_RISK_PCT_OF_PRICE:
            cands.append(sl)
    sl = max(cands, key=lambda x: abs(entry - x))
    risk = abs(entry - sl)
    best = max(members, key=lambda m: m["score"])
    conflict = any(asof["i"] - WINDOW_BARS <= o["i"] <= asof["i"] for o in opposite)
    sec = sector_chg(asof["i"])
    sector_ok = sec is not None and side * sec > 0.2
    score = best["score"] + config.CONFLUENCE_BONUS * (len(members) - 1)
    score += config.SECTOR_BONUS if sector_ok else 0
    score -= config.CONFLICT_PENALTY if conflict else 0
    room_r = best["room_r"] * best["plan"]["risk_ps"] / risk if risk else 0
    return {
        "i": first["i"], "asof_i": asof["i"], "asof_time": asof["time"],
        "setups": [m["setup"] for m in members], "n": len(members),
        "score": int(_clip(round(score))), "best_score": best["score"],
        "conflict": conflict, "sector_ok": sector_ok, "sector_chg": None if sec is None else round(sec, 2),
        "entry": entry, "sl": round(sl, 2), "risk": risk, "room_r": round(room_r, 2),
        "t1": round(entry + side * risk * config.T1_R, 2), "t2": round(entry + side * risk * config.T2_R, 2),
        "best": best,
    }


def build_calls(sym, signals, d, sector_chg):
    """Ekka stock che signals -> calls (pratyek call madhe snapshots)."""
    calls = []
    for side in (1, -1):
        mine = sorted([s for s in signals if s["side"] == side], key=lambda s: s["i"])
        opposite = [s for s in signals if s["side"] == -side]
        k = 0
        while k < len(mine):
            first = mine[k]
            cluster = [m for m in mine[k:] if m["i"] - first["i"] <= WINDOW_BARS]
            k += len(cluster)
            snaps = [_snapshot(cluster[: j + 1], d, opposite, sector_chg, side) for j in range(len(cluster))]
            calls.append({"symbol": sym, "side": side, "members": cluster, "snaps": snaps})
    return calls


def static_guard(snap, side, d, risk_pct_cap=None):
    """Paper trading aadhichya tapasnya (vel, SL, RR, capital). Daily limits paper engine madhe."""
    entry, risk = snap["entry"], snap["risk"]
    risk_pct = risk / entry * 100 if entry else 99.0
    rp = risk_pct_cap or config.RISK_PCT
    qty = int((config.CAPITAL * rp / 100) // risk) if risk > 0 else 0
    max_qty = int((config.CAPITAL * config.LEVERAGE) // entry) if entry > 0 else 0
    qty = min(qty, max_qty)
    tm = d["times"][snap["asof_i"]]
    room_r = snap["room_r"]
    room_lbl = "3R+" if room_r >= 3.5 else f"{room_r:.1f}R"
    return [
        {"ok": risk_pct <= config.MAX_RISK_PCT_OF_PRICE,
         "t": f"SL {risk_pct:.2f}% away (max {config.MAX_RISK_PCT_OF_PRICE}%)"},
        {"ok": room_r >= config.MIN_ROOM_R,
         "t": f"Room to next level {room_lbl} (min {config.MIN_ROOM_R}R)"},
        {"ok": tm <= _last,
         "t": f"Time {snap['asof_time']} (last entry {config.LAST_SIGNAL_TIME})"},
        {"ok": qty >= 1,
         "t": f"Qty {qty} (within capital x{config.LEVERAGE})"},
        {"ok": not snap["conflict"],
         "t": "Conflict: opposite setup" if snap["conflict"] else "No opposite setup"},
    ]
