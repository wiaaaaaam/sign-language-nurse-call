"""Sign Language Nurse Call: PATIENT app (bedside screen).
"""
import time

from flask import abort, jsonify, redirect, render_template, request, url_for

import config
from nursecall import auth, views
from nursecall.common import (ROOM_PATTERN, camera_on, camera_starting, client_ip, demo_arg, initial, is_local,
                              make_flask, save_room, saved_room, track_window)


def create_patient_app(overrides=None):
    app = make_flask(__name__, "nc_bedside", overrides)
    limiter = auth.LoginLimiter(app.config["LOGIN_MAX_TRIES"], app.config["LOGIN_LOCK_SECONDS"])

    # Whether the patient window is still open (start.py turns the camera off when it closes)
    window = track_window(app)

    def db_path():
        return app.config["NURSECALL_DB"]

    def current_room():
        room = saved_room(app)
        return {"number": views.room_number(room), "room_label": views.room_label(room)} if room else None

    @app.before_request
    def only_this_laptop():
        # Second safety net on top of listening on 127.0.0.1 only.
        if not is_local(app):
            abort(403)

    def prototype_bar(screen, variant):
        if not app.config["DEMO_MODE"]:
            return None
        chips = [
            {"label": "Setup", "href": url_for("bedside_setup"), "active": screen == "setup"},
            {"label": "Patient", "href": url_for("bedside"), "active": screen == "patient"},
        ]
        options = {
            "patient": ("bedside", [("watching", "Watching"), ("hands", "Hands hidden"), ("recognising", "Recognising"),
                                    ("sent", "Sent"), ("seen", "Seen"), ("already", "Already sent"),
                                    ("notdelivered", "Not delivered"), ("messages", "Message list"), ("cameraoff", "Camera off")]),
            "setup": ("bedside_setup", [("default", "Default"), ("error", "Error")]),
        }.get(screen)
        if options:
            endpoint, values = options
            chips.append(None)
            for value, label in values:
                chips.append({"label": label, "href": url_for(endpoint, demo=value), "active": variant == value})
        return chips

    @app.route("/")
    def index():
        return redirect(url_for("bedside"))

    @app.route("/bedside/setup", methods=["GET", "POST"])
    def bedside_setup():
        error, error_field, staff_value = None, None, ""
        if request.method == "POST":
            value = request.form.get("room", "").strip()
            staff_value = request.form.get("staff_id", "").strip()
            locked = limiter.seconds_left(client_ip())
            if not ROOM_PATTERN.match(value):
                error, error_field = "Enter a room number (letters and numbers only).", "room"
            elif locked:
                error, error_field = f"Too many wrong attempts. Try again in {locked} seconds.", "staff"
            elif not auth.verify(db_path(), staff_value, request.form.get("password", "")):
                error_field = "staff"
                limiter.failed(client_ip())
                locked = limiter.seconds_left(client_ip())
                error = (f"Too many wrong attempts. Try again in {locked} seconds." if locked
                         else "Staff ID or password is incorrect.")
            else:
                limiter.succeeded(client_ip())
                try:
                    save_room(app, views.room_number(value))
                except OSError:
                    error = "The room couldn't be saved. Try again in a moment."
                else:
                    return redirect(url_for("bedside"))    # nobody stays signed in at the bedside
            room_value = value
        else:
            room = current_room()
            room_value = room["number"] if room else ""
            if room and not request.args.get("demo"):
                save_room(app, room["number"], camera=False)    # setup open
            if demo_arg(app, ["error"]):
                error, error_field = "Enter a room number (letters and numbers only).", "room"
                room_value = ""
        demo = demo_arg(app, ["default", "error"])
        return render_template("setup.html", screen="setup", error=error, error_field=error_field, room_value=room_value,
                               staff_value=staff_value,
                               bar=prototype_bar("setup", demo or ("error" if error else "default"))), \
            (400 if error and request.method == "POST" else 200)

    @app.route("/bedside")
    def bedside():
        demo = demo_arg(app, views.PATIENT_VARIANTS)
        room = current_room()
        if not demo and (not room or not camera_on(app)):
            return redirect(url_for("bedside_setup"))     # the camera only runs after Start is pressed
        room = room or {"number": "12", "room_label": "Room 12"}
        data = initial(lambda: views.bedside_payload(db_path(), room["room_label"], demo,
                                                     status_timeout=app.config["STATUS_TIMEOUT_SECONDS"],
                                                     starting=camera_starting(app)))
        return render_template("patient.html", screen="patient", room=room, demo=demo, initial=data,
                               camera_url=app.config["CAMERA_STREAM_URL"],
                               api=url_for("api_bedside", demo=demo) if demo else url_for("api_bedside"),
                               bar=prototype_bar("patient", demo or "watching"))

    @app.route("/api/bedside")
    def api_bedside():
        window["last_poll"], window["closing_at"] = time.time(), None     # the window is open (or was just refreshed)
        demo = demo_arg(app, views.PATIENT_VARIANTS)
        room = current_room()
        if not room and not demo:
            abort(400)
        label = room["room_label"] if room else "Room 12"
        payload = views.bedside_payload(db_path(), label, demo, status_timeout=app.config["STATUS_TIMEOUT_SECONDS"],
                                        starting=camera_starting(app))
        payload["room"] = label
        return jsonify(payload)

    return app


app = create_patient_app()

if __name__ == "__main__":
    print(f"Patient screen:  http://localhost:{config.PATIENT_PORT}  (this laptop only)")
    app.run(host=config.PATIENT_HOST, port=config.PATIENT_PORT, debug=False, threaded=True)
