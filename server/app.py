#!/usr/bin/env python3
"""Pet / empty-apartment overheat guard: ingest server + dashboard.

Receives HMAC-SHA256-signed JSON readings from the ESP32, rejects altered or
replayed ones, stores valid ones in SQLite, serves a login-protected dashboard,
and sends ntfy phone pushes for overheating and for a device that goes silent.

Run:  python3 app.py --host 0.0.0.0 --port 5000
"""
import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps
from types import SimpleNamespace

from flask import (Flask, g, has_request_context, jsonify, redirect, render_template, request,
                   session, url_for)

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_THRESHOLD = 30.0
THRESH_MIN, THRESH_MAX = 15.0, 50.0
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CLOCK_SKEW_S = 600            # a live reading's timestamp must be within this of the server clock
RECENT_BUFFERED_S = 600       # a buffered reading this fresh still counts as "now" for alerts
MAX_BUFFERED_AGE_S = 48 * 3600  # the device queue holds ~12 h; anything older is bogus

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL, seq INTEGER NOT NULL,
  ts TEXT NOT NULL, ts_epoch REAL NOT NULL, received_at REAL NOT NULL,
  temp_c REAL NOT NULL, threshold_c REAL NOT NULL,
  alert INTEGER NOT NULL, buffered INTEGER NOT NULL, fw TEXT,
  UNIQUE (device_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_readings_dev_ts ON readings (device_id, ts_epoch);
CREATE TABLE IF NOT EXISTS request_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
  device_id TEXT, remote TEXT, seq INTEGER, result TEXT NOT NULL, reason TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
  device_id TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL, push_attempted INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS device_state (
  device_id TEXT PRIMARY KEY, last_seq INTEGER NOT NULL, last_seen REAL NOT NULL,
  last_ts TEXT, last_temp REAL, last_alert INTEGER DEFAULT 0,
  over_active INTEGER DEFAULT 0, last_push_at REAL DEFAULT 0, silent_notified INTEGER DEFAULT 0
);
-- Audit tables are append-only: the database itself refuses UPDATE and DELETE.
CREATE TRIGGER IF NOT EXISTS request_log_no_update BEFORE UPDATE ON request_log
  BEGIN SELECT RAISE(ABORT, 'request_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS request_log_no_delete BEFORE DELETE ON request_log
  BEGIN SELECT RAISE(ABORT, 'request_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS alerts_no_update BEFORE UPDATE ON alerts
  BEGIN SELECT RAISE(ABORT, 'alerts is append-only'); END;
CREATE TRIGGER IF NOT EXISTS alerts_no_delete BEFORE DELETE ON alerts
  BEGIN SELECT RAISE(ABORT, 'alerts is append-only'); END;
"""


# ----------------------------------------------------------------- signing
def canonical(r):
    """The exact string the device signs. Floats use fixed decimals so both sides agree."""
    return "{}|{}|{}|{:.2f}|{:.1f}|{}|{}|{}".format(
        r["device_id"], r["seq"], r["ts"], float(r["temp_c"]), float(r["threshold_c"]),
        int(r["alert"]), int(r["buffered"]), r["fw"])


def sign(secret, message):
    mac = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


def response_message(device_id, seq, threshold):
    return "{}|{}|{:.1f}".format(device_id, seq, threshold)


def utc_epoch(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def make_private(path):
    """Owner-only database files. SQLite gives -wal/-shm the main file's mode, so creating the
    main file as 0600 covers new databases; chmod fixes ones created by older versions."""
    if not os.path.exists(path):
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
    for p in (path, path + "-wal", path + "-shm"):
        if os.path.exists(p):
            os.chmod(p, 0o600)


def connect(path):
    db = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


def default_push(url, title, message, priority, tags):
    """Fire-and-forget ntfy push on a background thread so /ingest never waits on it."""
    def run():
        try:
            req = urllib.request.Request(url, data=message.encode("utf-8"), method="POST")
            req.add_header("Title", title)
            req.add_header("Priority", str(priority))
            req.add_header("Tags", tags)
            urllib.request.urlopen(req, timeout=8).read()
        except Exception as exc:  # push is best-effort; the alert is already logged
            print("ntfy push failed:", exc)
    threading.Thread(target=run, daemon=True).start()


# ------------------------------------------------------------------ factory
def create_app(db_path=None, devices_path=None, password=None, ntfy_topic=None,
               ntfy_server=None, clock=None, push=None, silence_s=None,
               renotify_s=None, rate_per_min=None, secret_key=None, secure_cookies=None):
    app = Flask(__name__, template_folder=os.path.join(HERE, "templates"))
    env = os.environ.get
    ctx = SimpleNamespace(
        db_path=db_path or env("GUARD_DB", os.path.join(HERE, "guard.db")),
        clock=clock or time.time,
        silence_s=silence_s if silence_s is not None else int(env("GUARD_SILENCE_S", 300)),
        renotify_s=renotify_s if renotify_s is not None else int(env("GUARD_RENOTIFY_S", 900)),
        # Rejected /ingest requests allowed per IP per minute. Only rejections count, so a device
        # draining a long offline backlog (several valid posts per second) is never throttled.
        rate=rate_per_min if rate_per_min is not None else int(env("GUARD_RATE", 120)),
        ntfy_topic=ntfy_topic if ntfy_topic is not None else env("NTFY_TOPIC", ""),
        ntfy_server=(ntfy_server or env("NTFY_SERVER", "https://ntfy.sh")).rstrip("/"),
        push=push, generated_password=None, windows=defaultdict(deque), fails=defaultdict(deque),
        lock=threading.Lock(),
    )
    app.ctx = ctx
    app.config["MAX_CONTENT_LENGTH"] = 4096
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    # Secure cookies are the safe default. For local HTTP-only classroom testing,
    # explicitly set GUARD_COOKIE_SECURE=0; do not use that on an exposed server.
    # (main() turns it off automatically when the server runs without --cert/--key.)
    if secure_cookies is None:
        secure_cookies = env("GUARD_COOKIE_SECURE", "1").lower() not in ("0", "false", "no")
    app.config["SESSION_COOKIE_SECURE"] = secure_cookies
    app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 8
    configured_secret = secret_key or env("GUARD_SECRET_KEY")
    if configured_secret and len(configured_secret) < 32:
        raise ValueError("GUARD_SECRET_KEY must be at least 32 characters.")
    app.config["SECRET_KEY"] = configured_secret or secrets.token_hex(32)

    pw = password or env("GUARD_PASSWORD")
    if password is None and pw and len(pw) < 12:
        raise ValueError("GUARD_PASSWORD must be at least 12 characters.")
    if not pw:
        pw = secrets.token_urlsafe(9)
        ctx.generated_password = pw
    ctx.password = pw

    dev_file = devices_path or env("GUARD_DEVICES", os.path.join(HERE, "devices.json"))
    try:
        with open(dev_file) as fh:
            ctx.devices = {k: v for k, v in json.load(fh).items() if isinstance(v, str) and len(v) >= 16}
    except FileNotFoundError:
        ctx.devices = {}
        print("WARNING: %s not found. Run setup_device.py first." % dev_file)

    make_private(ctx.db_path)
    boot = connect(ctx.db_path)
    boot.executescript(SCHEMA)
    boot.close()

    # ------------------------------------------------------------ helpers
    def db():
        """One connection per request, closed when the request ends (outside a request: caller owns it)."""
        if not has_request_context():
            return connect(ctx.db_path)
        if "db" not in g:
            g.db = connect(ctx.db_path)
        return g.db

    @app.teardown_request
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def now():
        return ctx.clock()

    def log_request(d, device_id, seq, result, reason=""):
        d.execute("INSERT INTO request_log (at, device_id, remote, seq, result, reason) VALUES (?,?,?,?,?,?)",
                  (now(), device_id, request.remote_addr if request else None, seq, result, reason))

    def get_threshold(d):
        row = d.execute("SELECT value FROM settings WHERE key='threshold_c'").fetchone()
        return float(row["value"]) if row else DEFAULT_THRESHOLD

    def rate_ok(key, window, limit, record=True):
        t = now()
        with ctx.lock:
            q = window[key]
            while q and t - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                return False
            if record:
                q.append(t)
            return True

    def send_push(d, device_id, kind, title, message, priority=3, tags="warning"):
        d.execute("INSERT INTO alerts (at, device_id, kind, message, push_attempted) VALUES (?,?,?,?,?)",
                  (now(), device_id, kind, message, 1 if ctx.ntfy_topic else 0))
        print("ALERT [%s] %s: %s" % (kind, device_id, message))
        if not ctx.ntfy_topic:
            return
        url = "%s/%s" % (ctx.ntfy_server, ctx.ntfy_topic)
        if ctx.push:
            ctx.push(url, title, message, priority, tags)
        else:
            default_push(url, title, message, priority, tags)

    def evaluate_live(d, device_id, r, threshold):
        """Called for a live accepted reading, or a recent buffered one that is the newest we hold."""
        st = d.execute("SELECT * FROM device_state WHERE device_id=?", (device_id,)).fetchone()
        t = now()
        over = bool(r["alert"]) or r["temp_c"] > threshold
        if st["silent_notified"]:
            send_push(d, device_id, "online", "Guard back online",
                      "%s is reporting again (%.1f C)." % (device_id, r["temp_c"]), 3, "white_check_mark")
            d.execute("UPDATE device_state SET silent_notified=0 WHERE device_id=?", (device_id,))
        if over:
            if not st["over_active"] or t - st["last_push_at"] >= ctx.renotify_s:
                send_push(d, device_id, "overheat", "Overheat warning",
                          "%.1f C at home (limit %.1f C). Check on your pet." % (r["temp_c"], threshold),
                          5, "fire,thermometer")
                d.execute("UPDATE device_state SET over_active=1, last_push_at=? WHERE device_id=?",
                          (t, device_id))
        elif st["over_active"]:
            send_push(d, device_id, "cleared", "Temperature back to normal",
                      "%.1f C, below the limit again." % r["temp_c"], 3, "white_check_mark")
            d.execute("UPDATE device_state SET over_active=0 WHERE device_id=?", (device_id,))

    def check_silence(d, at=None):
        """Push once when a device has not reported for silence_s seconds."""
        t = at if at is not None else now()
        rows = d.execute("SELECT * FROM device_state WHERE silent_notified=0").fetchall()
        fired = []
        for st in rows:
            if st["last_seen"] > 0 and t - st["last_seen"] > ctx.silence_s:
                send_push(d, st["device_id"], "silent", "Guard stopped reporting",
                          "%s has been silent for over %d min. Local alarm may still work; check Wi-Fi/power."
                          % (st["device_id"], ctx.silence_s // 60), 4, "warning,electric_plug")
                d.execute("UPDATE device_state SET silent_notified=1 WHERE device_id=?", (st["device_id"],))
                fired.append(st["device_id"])
        return fired
    app.check_silence = lambda at=None: check_silence(db(), at)

    def monitor_loop():
        d = connect(ctx.db_path)   # the monitor thread owns its own connection
        while True:
            try:
                check_silence(d)
            except Exception as exc:
                print("monitor error:", exc)
            time.sleep(15)
    app.start_monitor = lambda: threading.Thread(target=monitor_loop, daemon=True).start()

    # -------------------------------------------------------------- ingest
    def validate(body):
        if not isinstance(body, dict):
            return "body is not an object"
        def num(k):
            v = body.get(k)
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if not isinstance(body.get("device_id"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", body["device_id"]):
            return "bad device_id"
        if not isinstance(body.get("seq"), int) or isinstance(body["seq"], bool) or body["seq"] < 0:
            return "bad seq"
        if not isinstance(body.get("ts"), str) or not TS_RE.match(body["ts"]):
            return "bad ts"
        if not num("temp_c") or not -40 <= body["temp_c"] <= 85:
            return "bad temp_c"
        if not num("threshold_c") or not THRESH_MIN <= body["threshold_c"] <= THRESH_MAX:
            return "bad threshold_c"
        if not isinstance(body.get("alert"), bool) or not isinstance(body.get("buffered"), bool):
            return "bad flags"
        if not isinstance(body.get("fw"), str) or len(body["fw"]) > 16 or "|" in body["fw"]:
            return "bad fw"
        if not isinstance(body.get("sig"), str) or len(body["sig"]) != 44:
            return "bad sig"
        try:
            datetime.strptime(body["ts"], "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return "bad ts"
        return None

    @app.post("/ingest")
    def ingest():
        d = db()
        remote = request.remote_addr or "?"
        if not rate_ok(remote, ctx.windows, ctx.rate, record=False):
            log_request(d, None, None, "rejected", "rate limited")
            return jsonify(error="rate limited"), 429

        def reject(device_id, seq, reason, code, error):
            rate_ok(remote, ctx.windows, ctx.rate, record=True)   # only rejections count toward the limit
            log_request(d, device_id, seq, "rejected", reason)
            return jsonify(error=error), code

        if not request.is_json:
            return reject(None, None, "content type is not JSON", 400, "content type must be application/json")
        body = request.get_json(silent=True)
        err = validate(body)
        if err:
            return reject(None, None, err, 400, err)
        device_id, seq = body["device_id"], body["seq"]
        secret = ctx.devices.get(device_id)
        # Same answer for unknown device and bad signature: no oracle for guessing IDs.
        if secret is None:
            return reject(device_id, seq, "unknown device", 401, "unauthorized")
        if not hmac.compare_digest(sign(secret, canonical(body)), body["sig"]):
            return reject(device_id, seq, "bad signature", 401, "unauthorized")
        ts_epoch = utc_epoch(body["ts"])
        t = now()
        if not body["buffered"] and abs(t - ts_epoch) > CLOCK_SKEW_S:
            return reject(device_id, seq, "stale or future timestamp on live reading", 400, "timestamp out of range")
        # A future-dated buffered reading would pin the dashboard to it and hide real readings;
        # one older than the device can even hold is not genuine history.
        if body["buffered"] and ts_epoch - t > CLOCK_SKEW_S:
            return reject(device_id, seq, "future timestamp on buffered reading", 400,
                          "buffered timestamp out of range")
        if body["buffered"] and t - ts_epoch > MAX_BUFFERED_AGE_S:
            return reject(device_id, seq, "buffered reading older than 48 h", 400,
                          "buffered timestamp out of range")

        d.execute("BEGIN IMMEDIATE")
        try:
            st = d.execute("SELECT last_seq FROM device_state WHERE device_id=?", (device_id,)).fetchone()
            if st and seq <= st["last_seq"]:
                d.execute("ROLLBACK")
                return reject(device_id, seq, "replay or duplicate seq", 409, "duplicate or replayed seq")
            d.execute("INSERT INTO readings (device_id, seq, ts, ts_epoch, received_at, temp_c, threshold_c,"
                      " alert, buffered, fw) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (device_id, seq, body["ts"], ts_epoch, t, body["temp_c"], body["threshold_c"],
                       int(body["alert"]), int(body["buffered"]), body["fw"]))
            cur = d.execute("SELECT last_seq, last_ts FROM device_state WHERE device_id=?", (device_id,)).fetchone()
            # Newer than (or as new as) the latest live reading we hold: used to decide whether a
            # recent buffered reading may drive alerts without undoing a newer live state.
            newest = (cur is None) or (cur["last_ts"] is None) or body["ts"] >= cur["last_ts"]
            if cur is None:
                d.execute("INSERT INTO device_state (device_id, last_seq, last_seen, last_ts, last_temp, last_alert)"
                          " VALUES (?,?,?,?,?,?)",
                          (device_id, seq, t if not body["buffered"] else 0,
                           body["ts"] if not body["buffered"] else None,
                           body["temp_c"] if not body["buffered"] else None,
                           int(body["alert"]) if not body["buffered"] else 0))
            elif body["buffered"]:
                # Buffered replay advances anti-replay state only; it must not refresh
                # last_seen or replace the current live reading.
                d.execute("UPDATE device_state SET last_seq=? WHERE device_id=?", (seq, device_id))
            else:
                d.execute("UPDATE device_state SET last_seq=?, last_seen=?, last_ts=?, last_temp=?, last_alert=?"
                          " WHERE device_id=?",
                          (seq, t, body["ts"], body["temp_c"], int(body["alert"]), device_id))
            d.execute("COMMIT")
        except Exception:
            try:
                d.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        log_request(d, device_id, seq, "accepted", "buffered" if body["buffered"] else "live")
        threshold = get_threshold(d)
        # Live readings always drive alerts. While the device drains its offline queue, its current
        # readings arrive as "buffered" too, so a buffered reading from the last 10 min that is newer
        # than the latest live reading is alerted on: an overheat during an outage is pushed as soon
        # as the backlog catches up. Older replayed history never triggers fresh alerts.
        recent = body["buffered"] and newest and t - ts_epoch <= RECENT_BUFFERED_S
        if not body["buffered"] or recent:
            evaluate_live(d, device_id, body, threshold)
        return jsonify(status="ok", seq=seq, threshold_c=threshold,
                       sig=sign(secret, response_message(device_id, seq, threshold)))

    # ----------------------------------------------------------- dashboard
    def logged_in():
        return session.get("auth") is True

    def login_required(api):
        def deco(fn):
            @wraps(fn)
            def wrapper(*a, **kw):
                if not logged_in():
                    if api:
                        return jsonify(error="login required"), 401
                    return redirect(url_for("login"))
                return fn(*a, **kw)
            return wrapper
        return deco

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            ip = request.remote_addr or "?"
            if not rate_ok(ip, ctx.fails, 5, record=False):
                error = "Too many attempts. Wait a minute."
            elif hmac.compare_digest(request.form.get("password", "").encode(), ctx.password.encode()):
                session.clear()
                session["auth"] = True
                session["csrf"] = secrets.token_hex(16)
                return redirect(url_for("dashboard"))
            else:
                rate_ok(ip, ctx.fails, 5, record=True)
                error = "Wrong password."
        return render_template("login.html", error=error)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    def pick_device():
        wanted = request.args.get("device")
        if wanted in ctx.devices:
            return wanted
        return next(iter(ctx.devices), None)

    @app.get("/")
    @login_required(api=False)
    def dashboard():
        return render_template("dashboard.html", csrf=session.get("csrf", ""), device=pick_device() or "")

    @app.get("/api/state")
    @login_required(api=True)
    def api_state():
        d = db()
        device = pick_device()
        threshold = get_threshold(d)
        st = d.execute("SELECT * FROM device_state WHERE device_id=?", (device,)).fetchone() if device else None
        out = {"device_id": device, "server_time": now(), "threshold_c": threshold,
               "threshold_min": THRESH_MIN, "threshold_max": THRESH_MAX, "has_data": st is not None}
        if st:
            age = now() - st["last_seen"]
            over = bool(st["over_active"])
            out.update(temp_c=st["last_temp"], last_ts=st["last_ts"], last_seen_age_s=age,
                       online=age <= ctx.silence_s, alert=over, seq=st["last_seq"])
            out["count_24h"] = d.execute("SELECT COUNT(*) c FROM readings WHERE device_id=? AND ts_epoch>?",
                                         (device, now() - 86400)).fetchone()["c"]
        return jsonify(out)

    @app.get("/api/readings")
    @login_required(api=True)
    def api_readings():
        try:
            hours = float(request.args.get("hours", 24))
        except (TypeError, ValueError):
            return jsonify(error="hours must be a number"), 400
        if not math.isfinite(hours):
            return jsonify(error="hours must be finite"), 400
        hours = min(max(hours, 0.1), 72)
        device = pick_device()
        rows = db().execute("SELECT ts_epoch, temp_c, alert, buffered FROM readings"
                            " WHERE device_id=? AND ts_epoch>? ORDER BY ts_epoch", (device, now() - hours * 3600)).fetchall()
        step = max(1, len(rows) // 1500)
        return jsonify(points=[[r["ts_epoch"], r["temp_c"], r["alert"], r["buffered"]] for r in rows[::step]],
                       from_epoch=now() - hours * 3600, to_epoch=now())

    @app.get("/api/alerts")
    @login_required(api=True)
    def api_alerts():
        rows = db().execute("SELECT at, kind, message FROM alerts ORDER BY id DESC LIMIT 15").fetchall()
        return jsonify(alerts=[dict(r) for r in rows])

    @app.post("/api/threshold")
    @login_required(api=True)
    def api_threshold():
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), session.get("csrf", "x")):
            return jsonify(error="bad csrf token"), 403
        body = request.get_json(silent=True) or {}
        v = body.get("threshold_c")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) \
                or not THRESH_MIN <= v <= THRESH_MAX:
            return jsonify(error="threshold must be %.0f-%.0f C" % (THRESH_MIN, THRESH_MAX)), 400
        d = db()
        d.execute("INSERT INTO settings (key, value) VALUES ('threshold_c', ?)"
                  " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(round(v, 1)),))
        log_request(d, None, None, "config", "threshold set to %.1f" % v)
        return jsonify(threshold_c=round(v, 1))

    @app.get("/healthz")
    def healthz():
        return "ok"

    # ---------------------------------------------------- security headers
    @app.context_processor
    def inject_nonce():
        # Per-response nonce: only the page's own inline <script> may run (CSP below).
        if "csp_nonce" not in g:
            g.csp_nonce = secrets.token_urlsafe(16)
        return {"csp_nonce": g.csp_nonce}

    @app.after_request
    def add_security_headers(response):
        script = "'nonce-%s'" % g.csp_nonce if "csp_nonce" in g else "'none'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src %s; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'" % script)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path == "/" or request.path.startswith("/api/") or request.path == "/login":
            response.headers["Cache-Control"] = "no-store"
        return response

    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--cert")
    ap.add_argument("--key")
    args = ap.parse_args()
    if bool(args.cert) != bool(args.key):
        ap.error("--cert and --key must be supplied together")
    app = create_app()
    if "GUARD_COOKIE_SECURE" not in os.environ:
        app.config["SESSION_COOKIE_SECURE"] = bool(args.cert and args.key)   # Secure flag only works over HTTPS
    app.start_monitor()
    scheme = "https" if args.cert and args.key else "http"
    if app.ctx.generated_password:
        print("Dashboard password (set GUARD_PASSWORD to choose your own): %s" % app.ctx.generated_password)
    print("Dashboard: %s://<this-computer>:%d/   Devices: %s" % (scheme, args.port, ", ".join(app.ctx.devices) or "none"))
    if not app.ctx.ntfy_topic:
        print("NTFY_TOPIC not set: alerts are logged but no phone push is sent.")
    ssl_ctx = (args.cert, args.key) if args.cert and args.key else None
    app.run(host=args.host, port=args.port, threaded=True, ssl_context=ssl_ctx)


if __name__ == "__main__":
    main()
