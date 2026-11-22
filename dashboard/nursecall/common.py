"""Pieces shared by the nurse dashboard app and the patient app."""
import json
import logging
import os
import re
import time
from datetime import timedelta

from flask import Flask, jsonify, request

import config
from . import auth, db

ROOM_PATTERN = re.compile(r"^[A-Za-z0-9]{1,7}$")
LOCAL_ADDRESSES = {"127.0.0.1", "::1"}
class _QuietRoutine(logging.Filter):
    """Keeps the terminal readable: the every-2-second data and heartbeat requests aren't printed."""
    def filter(self, record):
        msg = re.sub(r"\x1b\[[0-9;]*m", "", record.getMessage())    # without terminal colours
        routine = any(p in msg for p in ('"GET /api/', '"POST /api/', '"GET /static/'))
        ok = any(f'" {code} ' in msg for code in (200, 204, 304))
        return not (routine and ok)     # errors still show


logging.getLogger("werkzeug").addFilter(_QuietRoutine())

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # dashboard/ (templates + static)


def make_flask(import_name, cookie_name, overrides=None):
    app = Flask(import_name, root_path=ROOT)
    app.config.from_object(config)
    app.config.update(
        SESSION_COOKIE_NAME=cookie_name,          # the two apps share 'localhost', so their cookies need different names
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_HOURS),
    )
    if overrides:
        app.config.update(overrides)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = auth.secret_key(app.config["SECRET_KEY_FILE"])
    app.config["SESSION_COOKIE_SECURE"] = bool(app.config.get("DASHBOARD_HTTPS")) and cookie_name == "nc_station"

    @app.context_processor
    def globals_():
        return {"ward_label": app.config["WARD_LABEL"], "poll_ms": app.config["POLL_INTERVAL_MS"]}

    @app.errorhandler(db.DatabaseUnavailable)
    def database_unavailable(e):
        return {"error": str(e)}, 503

    return app


def demo_arg(app, allowed):
    value = request.args.get("demo")
    return value if app.config["DEMO_MODE"] and value in allowed else None


def initial(build):
    """First data for a page, rendered into it so it never starts empty. None if the database can't be read."""
    try:
        return build()
    except db.DatabaseUnavailable:
        return None


def client_ip():
    return request.remote_addr or "unknown"


def is_local(app):
    return app.config.get("TESTING") or request.remote_addr in LOCAL_ADDRESSES


def safe_next(target, fallback):
    """Only allow redirects to pages of this app (no other sites)."""
    return target if target and target.startswith("/") and not target.startswith("//") else fallback


# ---------------------------------------------------------------- bedside room setting

def saved_room(app):
    try:
        with open(app.config["BEDSIDE_SETTINGS"], encoding="utf-8") as f:
            room = str(json.load(f).get("room", "")).strip().upper()
    except (OSError, ValueError, AttributeError):
        return None
    return room if ROOM_PATTERN.match(room) else None


def camera_on(app):
    """True after staff pressed Start on the setup screen; opening setup turns it off again."""
    try:
        with open(app.config["BEDSIDE_SETTINGS"], encoding="utf-8") as f:
            return json.load(f).get("camera", True) is True
    except (OSError, ValueError, AttributeError):
        return False


def camera_starting(app):
    """True for a short while after staff press Start, while detect.py turns the camera on."""
    if not camera_on(app):
        return False
    try:
        age = time.time() - os.path.getmtime(app.config["BEDSIDE_SETTINGS"])
    except OSError:
        return False
    return age < app.config["CAMERA_STARTUP_SECONDS"]


def save_room(app, room, camera=True):
    """Saves the room and whether the camera should be on. detect.py follows this file within a second."""
    path = app.config["BEDSIDE_SETTINGS"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"room": room, "camera": camera}, f)
    os.replace(tmp, path)


# ---------------------------------------------------------------- is this app's window still open?

def track_window(app):
    """Each window sends a heartbeat every 2 seconds and says "closing" as it closes. start.py reads
    /api/window to tell a closed window from a refresh: closing the patient window turns the camera
    off"""
    window = {"last_poll": None, "closing_at": None}

    @app.route("/api/closing", methods=["POST"])
    def api_closing():
        window["closing_at"] = time.time()
        return "", 204

    @app.route("/api/alive", methods=["POST"])
    def api_alive():
        window["last_poll"], window["closing_at"] = time.time(), None
        return "", 204

    @app.route("/api/window")
    def api_window():
        t = time.time()
        return jsonify({
            "seen": window["last_poll"] is not None,
            "since_poll": round(t - window["last_poll"], 1) if window["last_poll"] else None,
            "closing_for": round(t - window["closing_at"], 1) if window["closing_at"] else None,
        })

    return window
