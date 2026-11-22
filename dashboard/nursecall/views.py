"""Turns database rows into the JSON payloads the pages render from
"""
import calendar
from collections import Counter
from datetime import datetime, timedelta

from . import db

COMPONENTS = [
    ("detector", "Detector"),
    ("patient_unit", "Patient Unit"),
    ("nurse_station", "Nurse Station"),
]

OFFLINE_NOTICES = {
    "detector": ("Detector Offline", "New messages cannot be received. Check the camera unit at the bedside."),
    "patient_unit": ("Patient Unit Offline", "Messages cannot leave the bedside. Check the bedside transmitter. "
                                             "The nurse station can't be checked until it's back."),
    "nurse_station": ("Nurse Station Offline", "The LCD, buzzer and button are not responding. Check the station unit."),
}

LIVE_VARIANTS = ["normal", "new", "empty", "offline"]
PATIENT_VARIANTS = ["watching", "hands", "recognising", "sent", "seen", "already", "notdelivered", "messages", "cameraoff"]
LOG_RANGES = {"today": "Today", "yesterday": "Yesterday", "week": "This week", "month": "Last 30 days", "all": "All time"}


def epoch(dt):
    """Naive local time to seconds; only differences and wall-clock fields are used."""
    return calendar.timegm(dt.timetuple()) if dt else None


def epoch_precise(dt):
    """Like epoch(), but keeps the milliseconds. Used for the server's "now" so the on-screen clock
    doesn't fall back to the start of the second on every refresh (which made it stutter)."""
    return round(calendar.timegm(dt.timetuple()) + dt.microsecond / 1e6, 3) if dt else None


def hms(dt):
    return dt.strftime("%H:%M:%S") if dt else ""


def duration(seconds):
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:     # over an hour reads as hours and minutes, never "1607m"
        return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"
    return f"{seconds // 60}m {seconds % 60:02d}s"


def date_label(dt):
    return f"{dt.day} {dt.strftime('%b')}, {dt.year}"


def day_title(dt):
    return f"{dt.strftime('%A')}, {dt.day} {dt.strftime('%B %Y')}"


def start_of_day(dt):
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def room_number(label):
    """'Room 03' -> '3', 'Bed 12A' -> '12A'. Used to match the setup field to a room."""
    token = (label or "").strip().split()[-1] if (label or "").strip() else ""
    return (token.lstrip("0") or token).upper()


def room_label(room):
    """'12' -> 'Room 12', '03' -> 'Room 3'. Same rule as database.room_label in src/."""
    return f"Room {room_number(room)}"


def is_fresh(row, now, timeout):
    """True if a status row was written within `timeout` seconds."""
    seen = db.parse_time((row or {}).get("last_seen") or (row or {}).get("updated_at"))
    return bool(seen) and (now - seen).total_seconds() <= timeout


# ---------------------------------------------------------------- station: live

def station_header(path, demo=None, now=None, timeout=15):
    """System status pills and offline notices shown on both station screens"""
    now = now or datetime.now()
    status = db.system_status(path)
    components, offline = [], []
    for key, label in COMPONENTS:
        row = status.get(key) or {}
        state = row.get("status", "offline")
        if state == "online" and not is_fresh(row, now, timeout):
            state = "offline"
        if demo == "offline" and key == "detector":
            state = "offline"
        # The nurse station is only reachable through the patient unit, so while the
        # patient unit is offline its state is unknown, not offline.
        if key == "nurse_station" and not components[1]["online"]:
            components.append({"key": key, "label": label, "online": False, "unknown": True})
            continue
        is_online = state == "online"
        components.append({"key": key, "label": label, "online": is_online})
        if not is_online:
            title, body = OFFLINE_NOTICES[key]
            offline.append({"title": title, "body": body})
    return components, offline


def live_payload(path, demo=None, now=None, new_seconds=8, status_timeout=15):
    now = now or datetime.now()
    today = start_of_day(now)
    components, offline = station_header(path, demo, now, status_timeout)
    pending = db.pending_requests(path)
    acked = db.acknowledged_between(path, today, today + timedelta(days=1))

    if demo == "empty":
        pending, acked = [], []

    newest_id = pending[-1]["request_id"] if pending else None
    waiting = []
    for r in pending:
        created = db.parse_time(r["created_at"])
        waiting.append({
            "id": r["request_id"],
            "room": r["room_label"] or "Unknown room",
            "message": r["message"],
            "received": hms(created),
            "created_s": epoch(created),
            "not_received": r["delivered"] == 0,
            "force_new": demo == "new" and r["request_id"] == newest_id,
        })

    ack_rows = []
    responses = []
    for r in acked:
        created_at, acked_at = db.parse_time(r["created_at"]), db.parse_time(r["acknowledged_at"])
        if created_at and acked_at:
            responses.append((acked_at - created_at).total_seconds())
        ack_rows.append({
            "id": r["request_id"],
            "room": r["room_label"] or "Unknown room",
            "message": r["message"],
            "received": hms(db.parse_time(r["created_at"])),
            "ack_at": hms(db.parse_time(r["acknowledged_at"])),
        })

    return {
        "now_s": epoch_precise(now),
        "date_label": date_label(now),
        "new_seconds": 0 if demo in ("normal", "empty", "offline") else new_seconds,
        "components": components,
        "offline": offline,
        "waiting": waiting,
        "acknowledged": ack_rows,
        "avg_response": duration(sum(responses) / len(responses)) if responses else "—",
        "recent_acks": [{"id": r["id"], "title": f"{r['room']} Acknowledged", "room": r["room"], "message": r["message"],
                         "time": r["ack_at"]} for r in ack_rows[:5]],
    }


# ---------------------------------------------------------------- station: activity log

def log_payload(path, range_key="today", now=None, status_timeout=15):
    now = now or datetime.now()
    range_key = range_key if range_key in LOG_RANGES else "today"
    today = start_of_day(now)
    if range_key == "yesterday":
        start, end = today - timedelta(days=1), today
    elif range_key == "week":
        start, end = today - timedelta(days=6), today + timedelta(days=1)
    elif range_key == "month":
        start, end = today - timedelta(days=29), today + timedelta(days=1)
    elif range_key == "all":
        start, end = datetime(2000, 1, 1), today + timedelta(days=1)   # everything in the database
    else:
        start, end = today, today + timedelta(days=1)

    reqs = db.requests_between(path, start, end)
    rooms = [r["room_label"] for r in db.rooms(path)]

    responses = []
    messages = []
    hours = {}
    words = Counter()
    spelling = {}
    for r in reqs:
        created = db.parse_time(r["created_at"])
        acked_at = db.parse_time(r["acknowledged_at"])
        room = r["room_label"] or "Unknown room"
        is_acked = r["status"] == "acknowledged"

        key = r["message"].strip().lower()
        words[key] += 1
        spelling.setdefault(key, r["message"].strip())

        bucket = hours.setdefault(created.hour, {"ack": 0, "waiting": 0})
        bucket["ack" if is_acked else "waiting"] += 1

        response = (acked_at - created).total_seconds() if is_acked and acked_at else None
        if response is not None:
            responses.append(response)
        # One row per message: when it arrived, when it was acknowledged, and where it stands now.
        messages.append({
            "at": created,
            "received": hms(created),
            "room": room,
            "message": r["message"],
            "ack_at": hms(acked_at) if is_acked and acked_at else "—",
            "response": duration(response) if response is not None else "—",
            "response_s": round(response) if response is not None else None,
            "status": "acknowledged" if is_acked else ("notreceived" if r["delivered"] == 0 else "waiting"),
        })

    messages.sort(key=lambda m: m["at"], reverse=True)
    days = []
    for m in messages:
        title = day_title(m["at"])
        if not days or days[-1]["title"] != title:
            days.append({"title": title, "rows": [], "messages": 0, "acknowledged": 0, "waiting": 0})
        day = days[-1]
        day["rows"].append({k: v for k, v in m.items() if k != "at"})
        day["messages"] += 1
        day["acknowledged" if m["status"] == "acknowledged" else "waiting"] += 1

    by_hour = []
    if hours:
        for h in range(min(hours), max(hours) + 1):
            b = hours.get(h, {"ack": 0, "waiting": 0})
            by_hour.append({"label": f"{h:02d}", "ack": b["ack"], "waiting": b["waiting"]})

    top = words.most_common(5)
    most = top[0][1] if top else 0
    frequent = [{"word": spelling[k], "count": c, "pct": round(c / most * 100)} for k, c in top]

    components, _ = station_header(path, None, now, status_timeout)
    return {
        "now_s": epoch_precise(now),
        "date_label": date_label(now),
        "components": components,
        "range": range_key,
        "range_label": LOG_RANGES[range_key],
        "stats": {
            "received": len(reqs),
            "acknowledged": sum(1 for r in reqs if r["status"] == "acknowledged"),
            "avg_response": duration(sum(responses) / len(responses)) if responses else "—",
            "longest_response": duration(max(responses)) if responses else "—",
        },
        "by_hour": by_hour,
        "frequent": frequent,
        "days": days,
        "rooms": rooms,
        "waiting_now": len(db.pending_requests(path)),
    }


# ---------------------------------------------------------------- bedside

# Camera pill on the patient screen. tone: ok (green tick) / warning (yellow) / danger (red).
CAMERA = {
    "watching": {"label": "Ready: sign inside the frame", "icon": "video", "tone": "ok"},
    "starting": {"label": "Camera starting…", "icon": "loader", "tone": "warning"},
    "hands": {"label": "Keep your hands in view", "icon": "hand", "tone": "warning"},
    "recognising": {"label": "Recognising… {m}", "icon": "loader", "tone": "warning"},
    "sent": {"label": "Sent: {m}", "icon": "check", "tone": "ok"},
    "stillnotdelivered": {"label": "Not delivered: {m}", "icon": "video", "tone": "danger"},
    "off": {"label": "Camera not running", "icon": "video", "tone": "danger"},
}

STEPS = {
    "watching": ["idle", "idle", "idle"],
    "hands": ["idle", "idle", "idle"],
    "starting": ["idle", "idle", "idle"],
    "recognising": ["current", "idle", "idle"],
    "sending": ["done", "current", "idle"],
    "sent": ["done", "done", "current"],
    "seen": ["done", "done", "done"],
    "already": ["done", "done", "current"],
    "notdelivered": ["done", "failed", "idle"],
    "stillnotdelivered": ["done", "failed", "idle"],
    "messages": ["done", "done", "done"],
    "cameraoff": ["idle", "idle", "idle"],
}

# Right-hand panel. tone: ok = green (done / seen), warning = yellow (waiting), danger = red, neutral = waiting for a sign.
LATEST = {
    "watching": {"pill": "Waiting for your sign", "tone": "ok", "icon": "eye",
                 "body": "Sign clearly inside the frame. The camera will automatically detect your sign and send your request to the nurse."},
    "hands": {"pill": "Waiting for your sign", "tone": "ok", "icon": "eye",
              "body": "Sign clearly inside the frame. The camera will automatically detect your sign and send your request to the nurse."},
    "starting": {"pill": "Getting ready", "tone": "warning", "icon": "clock", "title": "Camera starting…",
                 "body": "This takes a few seconds. You can sign once you see yourself on the screen."},
    "recognising": {"pill": "Sending", "tone": "warning", "icon": "clock", "body": "Hold the sign a moment longer."},
    "sending": {"pill": "Sending", "tone": "warning", "icon": "clock", "body": "Sending to your nurse."},
    # Sent but not seen yet: yellow, waiting for a nurse. Green only once a nurse has seen it.
    "sent": {"pill": "Sent · waiting for nurse", "tone": "warning", "icon": "clock",
             "body": "Your message is on the nurse station screen. Waiting for a nurse to see it. You don’t need to sign it again."},
    "seen": {"pill": "Seen by nurse", "tone": "ok", "icon": "check", "body": "A nurse has seen your message. Care is on the way."},
    "already": {"pill": "Already sent", "tone": "warning", "icon": "!",
                "body": "You already sent this. It’s waiting for the nurse, so there’s no need to sign it again."},
    "notdelivered": {"pill": "Not delivered", "tone": "danger", "icon": "!",
                     "body": "The nurse station did not receive this message. Please use your bedside call button."},
    # Signed again, but the first copy never reached the nurse station: never say "already sent".
    "stillnotdelivered": {"pill": "Still not delivered", "tone": "danger", "icon": "!",
                          "body": "Your earlier message has not reached the nurse station yet. The system keeps trying. Please use your bedside call button."},
    "cameraoff": {"pill": "Camera not running", "tone": "danger", "icon": "!", "title": "Signs can’t be read right now",
                  "body": "Please use your bedside call button if you need a nurse. Staff have been shown that the camera is off."},
}
LATEST["messages"] = LATEST["seen"]

MESSAGE_STATUS = {
    "sending": {"status": "Sending", "tone": "warning", "icon": "clock"},
    "sent": {"status": "Waiting for nurse", "tone": "warning", "icon": "clock"},
    "seen": {"status": "Seen by nurse", "tone": "ok", "icon": "check"},
    "notdelivered": {"status": "Not delivered", "tone": "danger", "icon": "!"},
}

# Demo fixtures for states the database cannot express (camera-side states).
DEMO_MESSAGES = {
    "sent": [("Water", "10:39:40", "sent")],
    "seen": [("Water", "10:39:40", "seen")],
    "already": [("Water", "10:39:40", "sent")],
    "notdelivered": [("Water", "10:39:40", "notdelivered")],
    "messages": [("Water", "10:39:40", "sent"), ("Pain", "10:31:12", "seen"), ("Medicine", "09:58:03", "seen")],
}


def request_state(r):
    if r["status"] == "acknowledged":
        return "seen"
    if r["delivered"] == 0:
        return "notdelivered"
    if r["delivered"] is None:
        return "sending"
    return "sent"


def _bedside(state, message, messages, cam_state, hero_id=None):
    latest = dict(LATEST[state])
    latest["message"] = message if state not in ("watching", "hands", "cameraoff", "starting") else None
    latest["id"] = hero_id   # the stored message shown big at the top, left out of "Earlier today"
    cam = dict(CAMERA[cam_state])
    cam["label"] = cam["label"].format(m=message or "")
    return {
        "state": state,
        "camera": cam,
        "steps": [
            {"n": i + 1, "label": "Not sent" if s == "failed" else label, "state": s}
            for i, (label, s) in enumerate(zip(["Sign recognised", "Sent to nurse", "Seen by nurse"], STEPS[state]))
        ],
        "latest": latest,
        "messages": messages,
    }


def live_camera(path, label, now, timeout):
    """What detect.py says the camera is doing: watching / hands / recognising / already.
    Ignored when detect.py isn't running, so the screen never shows a stale state."""
    status = db.system_status(path).get("detector")
    if not status or status.get("status") != "online" or not is_fresh(status, now, timeout):
        return None
    return db.bedside_state(path, label)


def bedside_payload(path, label, demo=None, now=None, status_timeout=15, starting=False):
    """Patient screen for one room. The latest message's state comes from the requests table;
    the camera states come from detect.py through the bedside_state table."""
    now = now or datetime.now()
    if demo in PATIENT_VARIANTS:
        msgs = [dict(MESSAGE_STATUS[s], text=t, time=tm) for t, tm, s in DEMO_MESSAGES.get(demo, [])]
        cam = "off" if demo == "cameraoff" else (demo if demo in CAMERA else "watching")
        payload = _bedside(demo, "Water", msgs, cam)
        payload["now_s"] = epoch_precise(now)
        return payload

    room = db.room_by_label(path, label)
    rows = db.room_requests(path, room["room_id"], start_of_day(now)) if room else []
    msgs = []
    for r in rows:
        created = db.parse_time(r["created_at"])
        msgs.append(dict(MESSAGE_STATUS[request_state(r)], id=r["request_id"], text=r["message"], time=hms(created)))

    detector = db.system_status(path).get("detector")
    camera_off = not detector or detector.get("status") != "online" or not is_fresh(detector, now, status_timeout)
    live = live_camera(path, label, now, status_timeout) or {}
    live_state, live_message = live.get("state"), live.get("message")

    waiting = db.waiting_request(path, room["room_id"], live_message) if (
        live_state == "already" and live_message and room) else None
    if live_state == "already" and live_message and waiting and waiting["delivered"] == 0:
        # Signed again, but the waiting copy never reached the nurse station. Don't tell the patient it was sent: say it's still not delivered
        payload = _bedside("stillnotdelivered", live_message, msgs, "stillnotdelivered", waiting["request_id"])
    elif live_state == "already" and live_message:
        # Signed again while the same message is still waiting
        payload = _bedside("already", live_message, msgs, "sent", waiting["request_id"] if waiting else None)
        payload["camera"]["label"] = f"Already sent: {live_message}"
    elif live_state == "recognising" and live_message:
        payload = _bedside("recognising", live_message, msgs, "recognising")
    elif not rows:
        # Nothing sent today
        if camera_off and starting:
            payload = _bedside("starting", None, [], "starting")
        elif camera_off:
            payload = _bedside("cameraoff", None, [], "off")
        else:
            payload = _bedside("watching", None, [], "hands" if live_state == "hands" else "watching")
    else:
        latest = rows[0]
        state = request_state(latest)
        created = db.parse_time(latest["created_at"])
        just_sent = state == "sent" and created and (now - created).total_seconds() < 6
        cam = (("starting" if starting else "off") if camera_off
               else ("sent" if just_sent else ("hands" if live_state == "hands" else "watching")))
        payload = _bedside(state, latest["message"], msgs, cam, latest["request_id"])
    payload["now_s"] = epoch_precise(now)
    payload["starting"] = bool(camera_off and starting)
    return payload