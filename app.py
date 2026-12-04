"""
NSE Day Trader Scanner v3 - dashboard.
Run:  python app.py          (Alice Blue live if configured, else Yahoo 15-min late)
      python app.py --demo   (fake data for layout testing)
Open: http://127.0.0.1:8770

Nothing here ever sends orders to a broker.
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

from scanner import analytics, config, settings, timemachine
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
    """Scan every 5 min while market is open, every 30 min when closed."""
    first = True
    while True:
        scanner.scan()
        if first:
            first = False
            threading.Thread(target=scanner.backfill, daemon=True).start()
        now = now_ist()
        live = now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 45)
        wait = config.SCAN_EVERY_MIN * 60 if live else 30 * 60
        if live:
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
    return (jsonify(data), 200) if data else (jsonify({"error": "No data"}), 404)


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
        return jsonify(res or {"error": "Not enough history for simulation"})
    except Exception as exc:
        log.exception("MC fail")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/report")
def api_report():
    mode = request.args.get("mode", "backtest")
    mode = mode if mode in ("backtest", "live", "all") else "backtest"
    f_dt = request.args.get("from") or None
    t_dt = request.args.get("to") or None
    if request.args.get("book") == "options":
        rule = request.args.get("rule")
        return jsonify(analytics.options_report(mode, int(rule) if rule else None, from_date=f_dt, to_date=t_dt))
    return jsonify(analytics.report(mode, from_date=f_dt, to_date=t_dt))


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    """profile=live (today's scan + paper trading) or profile=backtest (60-day backtest only)."""
    if request.method == "POST":
        body = dict(request.get_json(silent=True) or {})
        profile = body.pop("profile", None) or request.args.get("profile") or "live"
        src = body.pop("copy_from", None)
        new = settings.copy_profile(src, profile) if src else settings.save(body, profile)
        if profile == "live":
            if scanner._session_date is not None:
                scanner.reapply_settings()
            else:
                threading.Thread(target=scanner.scan, daemon=True).start()
        return jsonify(new)
    if request.args.get("all"):
        return jsonify(settings.load_all())
    return jsonify(settings.load(request.args.get("profile") or "live"))


@app.route("/api/source/keys", methods=["GET", "POST"])
def api_keys():
    """Broker API keys: saved only in local brokers.env. Keys are never sent back to the browser."""
    from scanner import brokers
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        if "active_broker" in body:
            settings.save({"active_broker": body["active_broker"]})
        broker = (body.get("broker") or "").lower()
        if broker:
            try:
                brokers.write_broker_keys(broker, body)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
        status = scanner.reconnect()
        threading.Thread(target=scanner.scan, daemon=True).start()
        return jsonify({**brokers.key_info(), "active_broker": settings.load()["active_broker"], "status": status})
    return jsonify({**brokers.key_info(), "active_broker": settings.load()["active_broker"]})


@app.route("/api/source/reconnect", methods=["POST"])
def api_reconnect():
    status = scanner.reconnect()
    threading.Thread(target=scanner.scan, daemon=True).start()
    return jsonify(status)


@app.route("/api/backfill", methods=["POST"])
def api_backfill():
    body = request.get_json(silent=True) or {}
    force = request.args.get("force") == "1" or bool(body.get("force"))
    f_dt = request.args.get("from") or body.get("from") or None
    t_dt = request.args.get("to") or body.get("to") or None
    threading.Thread(
        target=scanner.backfill,
        kwargs={"force": force, "from_date": f_dt, "to_date": t_dt},
        daemon=True,
    ).start()
    return jsonify({"ok": True})


@app.route("/api/journal.csv")
def api_journal_csv():
    mode = request.args.get("mode", "backtest")
    mode = mode if mode in ("backtest", "live", "all") else "backtest"
    book = request.args.get("book", "stocks")
    return Response(
        scanner.journal_csv(mode, book),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=trade_nse_{book}_{mode}.csv"},
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="Use fake demo data")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.demo:
        config.JOURNAL_DIR = config.BASE_DIR / "journal_demo"
        settings.PATH = config.BASE_DIR / "settings_demo.json"

    scanner = Scanner("demo" if args.demo else None)
    log.info("Data: %s", scanner.provider.name)
    threading.Thread(target=loop, daemon=True).start()
    url = f"http://127.0.0.1:{config.PORT}"
    log.info("Dashboard: %s", url)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=config.PORT, debug=False, use_reloader=False)
