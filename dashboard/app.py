"""Sign Language Nurse Call: NURSE DASHBOARD app (Live Requests + Activity Log)
"""
from functools import wraps

from flask import jsonify, redirect, render_template, request, session, url_for

import config
from nursecall import auth, db, views
from nursecall.common import client_ip, demo_arg, initial, make_flask, safe_next, track_window


def create_app(overrides=None):
    app = make_flask(__name__, "nc_station", overrides)
    limiter = auth.LoginLimiter(app.config["LOGIN_MAX_TRIES"], app.config["LOGIN_LOCK_SECONDS"])

    def db_path():
        return app.config["NURSECALL_DB"]

    def timeout():
        return app.config["STATUS_TIMEOUT_SECONDS"]

    track_window(app)

    # ------------------------------------------------------------ sign-in

    def signed_in():
        staff_id = session.get("staff_id")
        if staff_id and auth.is_active(db_path(), staff_id):
            return True
        session.clear()     # account removed or deactivated: signed out everywhere
        return False

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if signed_in():
                return view(*args, **kwargs)
            if request.path.startswith("/api/"):
                return jsonify({"error": "Sign-in required", "login": url_for("login")}), 401
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return wrapper

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET" and signed_in():
            return redirect(url_for("station_live"))
        error, staff_value = None, ""
        next_url = safe_next(request.values.get("next"), url_for("station_live"))
        locked = limiter.seconds_left(client_ip())
        if request.method == "POST":
            staff_value = request.form.get("staff_id", "").strip()
            if locked:
                error = f"Too many wrong attempts. Try again in {locked} seconds."
            else:
                person = auth.verify(db_path(), staff_value, request.form.get("password", ""))
                if person:
                    limiter.succeeded(client_ip())
                    session.clear()
                    session.permanent = True     # one shift (SESSION_HOURS)
                    session["staff_id"], session["name"] = person["staff_id"], person["name"]
                    return redirect(next_url)
                limiter.failed(client_ip())
                locked = limiter.seconds_left(client_ip())
                error = (f"Too many wrong attempts. Try again in {locked} seconds." if locked
                         else "Staff ID or password is incorrect.")
        no_accounts = db.staff_count(db_path()) == 0
        return render_template("login.html", screen="login", error=error, staff_value=staff_value,
                               next_url=next_url, no_accounts=no_accounts,
                               bar=prototype_bar("login", None)), (401 if error else 200)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ------------------------------------------------------------ prototype bar (demo mode only)

    def prototype_bar(screen, variant):
        if not app.config["DEMO_MODE"]:
            return None
        chips = [
            {"label": "Live requests", "href": url_for("station_live"), "active": screen == "live"},
            {"label": "Activity log", "href": url_for("station_log"), "active": screen == "log"},
        ]
        if screen == "live":
            chips.append(None)
            for value, label in [("normal", "Normal"), ("new", "New message"), ("empty", "Empty"), ("offline", "Offline")]:
                chips.append({"label": label, "href": url_for("station_live", demo=value), "active": variant == value})
        return chips

    # ------------------------------------------------------------ pages

    @app.route("/")
    def index():
        return redirect(url_for("station_live"))

    @app.route("/station")
    @login_required
    def station_live():
        demo = demo_arg(app, views.LIVE_VARIANTS)
        data = initial(lambda: views.live_payload(db_path(), demo, new_seconds=app.config["NEW_HIGHLIGHT_SECONDS"],
                                                  status_timeout=timeout()))
        return render_template("live.html", screen="live", demo=demo, initial=data,
                               api=url_for("api_live", demo=demo) if demo else url_for("api_live"),
                               bar=prototype_bar("live", demo or "normal"))

    @app.route("/station/log")
    @login_required
    def station_log():
        data = initial(lambda: views.log_payload(db_path(), status_timeout=timeout()))
        return render_template("log.html", screen="log", api=url_for("api_log"), initial=data,
                               bar=prototype_bar("log", None))

    @app.route("/api/live")
    @login_required
    def api_live():
        return jsonify(views.live_payload(db_path(), demo_arg(app, views.LIVE_VARIANTS),
                                          new_seconds=app.config["NEW_HIGHLIGHT_SECONDS"],
                                          status_timeout=timeout()))

    @app.route("/api/log")
    @login_required
    def api_log():
        return jsonify(views.log_payload(db_path(), request.args.get("range", "today"), status_timeout=timeout()))

    @app.context_processor
    def staff_name():
        return {"staff_name": session.get("name")}

    return app


app = create_app()

if __name__ == "__main__":
    scheme = "https" if config.DASHBOARD_HTTPS else "http"
    print(f"Nurse dashboard:  {scheme}://localhost:{config.PORT}/station  (sign in with a staff account)")
    ssl = None
    if config.DASHBOARD_HTTPS:
        try:
            import cryptography  # noqa: F401  (needed for the self-made certificate)
            ssl = "adhoc"
        except ImportError:
            print("HTTPS needs one extra package:  pip install cryptography   (running without HTTPS for now)")
    app.run(host=config.HOST, port=config.PORT, debug=False, threaded=True, ssl_context=ssl)
