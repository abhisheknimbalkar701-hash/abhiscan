"""
NSE Day Trader Scanner - dashboard.
Chalvayla:  python app.py          (Yahoo, 15 min late data)
            python app.py --demo   (khota data, fakta layout baghnyasathi)
Mag browser madhe:  http://127.0.0.1:8770

Ha FAKTA scanner ahe. Yat koni-hi order pathavnyacha code NAHI.
"""
import argparse
import logging
import threading
import time
import webbrowser
from datetime import time as dtime

import numpy as np
from flask import Flask, Response, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider

from scanner import config, timemachine
from scanner.data import now_ist
from scanner.engine import Scanner

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


class NumpyJSON(DefaultJSONProvider):
    @staticmethod
    def default(o):
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
        return DefaultJSONProvider.default(o)


app = Flask(__name__, static_folder="static")
app.json = NumpyJSON(app)
scanner: Scanner = None


def loop():
    """Market chalu asel tar dar 5 min la scan. Band asel tar dar 30 min la (data badalat nahi)."""
    first = True
    while True:
        scanner.scan()
        if first:  # pahilya scan nantar gelya ~60 divasanvar paper trading (journal bharto)
            first = False
            threading.Thread(target=scanner.backfill, daemon=True).start()
        now = now_ist()
        live = now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 45)
        wait = config.SCAN_EVERY_MIN * 60 if live else 30 * 60
        if live:  # 5-min candle band zalyavar 20 sec ni scan (data yayla vel)
            wait = wait - (now.minute % config.SCAN_EVERY_MIN) * 60 - now.second + 20
        time.sleep(max(30, wait))


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/state")
def api_state():
    with scanner.lock:
        return jsonify(scanner.state)


@app.route("/api/scan", methods=["POST"])
def api_scan():
    threading.Thread(target=scanner.scan, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/chart/<sym>")
def api_chart(sym):
    data = scanner.chart(sym)
    return (jsonify(data), 200) if data else (jsonify({"error": "data nahi"}), 404)


@app.route("/api/timemachine/<sym>/<setup>/<side>")
def api_tm(sym, setup, side):
    side = -1 if side.lower() in ("sell", "-1") else 1
    try:
        return jsonify(timemachine.run(scanner.provider, sym, setup.upper(), side, data=scanner._hist.get(sym)))
    except Exception as exc:
        log.exception("Time machine fail")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/mc")
def api_mc():
    try:
        res = scanner.call_mc(request.args.get("id", ""))
        return jsonify(res or {"error": "Simulation sathi juna data kami ahe"})
    except Exception as exc:
        log.exception("MC fail")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/report")
def api_report():
    mode = request.args.get("mode", "backtest")
    return jsonify(scanner.report(mode))


@app.route("/api/backfill", methods=["POST"])
def api_backfill():
    force = request.args.get("force") == "1"
    threading.Thread(target=scanner.backfill, kwargs={"force": force}, daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/journal.csv")
def api_journal_csv():
    mode = request.args.get("mode", "backtest")
    return Response(
        scanner.journal_csv(mode),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=indra_journal_{mode}.csv"},
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="khota data vapra")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.demo:
        config.JOURNAL_DIR = config.BASE_DIR / "journal_demo"

    scanner = Scanner("demo" if args.demo else None)
    log.info("Data: %s", scanner.provider.name)
    threading.Thread(target=loop, daemon=True).start()
    url = f"http://127.0.0.1:{config.PORT}"
    log.info("Dashboard: %s", url)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=config.PORT, debug=False, use_reloader=False)
