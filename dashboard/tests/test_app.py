import json
import sqlite3
from datetime import datetime, timedelta

import pytest

from app import create_app
from patient_app import create_patient_app
from nursecall import auth, views
from seed_demo import DEMO_PASSWORD, DEMO_STAFF_ID, seed

NOW = datetime(2026, 10, 25, 10, 42, 18)


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "nursecall.db")
    seed(path, now=NOW)
    return path


@pytest.fixture
def settings_path(tmp_path):
    return str(tmp_path / "bedside.json")


def nurse_app(db_path, **extra):
    return create_app({"NURSECALL_DB": db_path, "DEMO_MODE": True, "TESTING": True, "SECRET_KEY": "test", **extra})


def sign_in(client, staff_id=DEMO_STAFF_ID, password=DEMO_PASSWORD):
    return client.post("/login", data={"staff_id": staff_id, "password": password})


@pytest.fixture
def nurse(db_path):
    """Nurse dashboard, signed in with the demo account."""
    c = nurse_app(db_path).test_client()
    assert sign_in(c).status_code == 302
    return c


@pytest.fixture
def bedside(db_path, settings_path):
    """Patient app (bedside laptop)."""
    return create_patient_app({"NURSECALL_DB": db_path, "BEDSIDE_SETTINGS": settings_path, "DEMO_MODE": True,
                               "TESTING": True, "SECRET_KEY": "test"}).test_client()


STAFF = {"staff_id": DEMO_STAFF_ID, "password": DEMO_PASSWORD}


def write_status(db_path, component, status, last_seen):
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE system_status SET status = ?, last_seen = ? WHERE component = ?", (status, last_seen, component))
    conn.commit()
    conn.close()


def write_bedside(db_path, label, state, message=None):
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT OR REPLACE INTO bedside_state (room_label, state, message, updated_at) VALUES (?, ?, ?, ?)",
                 (label, state, message, NOW.strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()


def test_live_payload_matches_brief(db_path):
    d = views.live_payload(db_path, now=NOW)
    assert [r["room"] for r in d["waiting"]] == ["Room 12", "Room 9", "Room 15", "Room 4"]
    assert d["waiting"][0]["received"] == "10:38:06"
    assert NOW.timestamp() - datetime(2026, 10, 25, 10, 38, 6).timestamp() == 252
    assert [r["not_received"] for r in d["waiting"]] == [False, False, True, False]
    assert {k: d["recent_acks"][0][k] for k in ("title", "time")} == {"title": "Room 7 Acknowledged", "time": "10:41:02"}
    assert {k: d["recent_acks"][1][k] for k in ("title", "time")} == {"title": "Room 3 Acknowledged", "time": "10:40:15"}
    assert len(d["acknowledged"]) == 19
    assert d["recent_acks"][0]["room"] == "Room 7" and d["avg_response"] != "—"
    assert all(c["online"] for c in d["components"]) and d["offline"] == []


def test_live_demo_variants(db_path):
    empty = views.live_payload(db_path, demo="empty", now=NOW)
    assert empty["waiting"] == [] and empty["acknowledged"] == [] and empty["recent_acks"] == []
    offline = views.live_payload(db_path, demo="offline", now=NOW)
    assert offline["offline"][0]["title"] == "Detector Offline"
    new = views.live_payload(db_path, demo="new", now=NOW)
    assert [r["force_new"] for r in new["waiting"]] == [False, False, False, True]


def test_offline_component_from_database(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE system_status SET status = 'offline' WHERE component = 'nurse_station'")
    conn.commit()
    conn.close()
    d = views.live_payload(db_path, now=NOW)
    assert [n["title"] for n in d["offline"]] == ["Nurse Station Offline"]


def test_log_payload_today(db_path):
    d = views.log_payload(db_path, "today", now=NOW)
    assert d["stats"]["received"] == 23
    assert d["stats"]["acknowledged"] == 19
    assert d["frequent"][0] == {"word": "Water", "count": 7, "pct": 100}
    assert len(d["days"]) == 1 and d["days"][0]["title"] == "Sunday, 25 October 2026"
    day = d["days"][0]
    assert (day["messages"], day["acknowledged"], day["waiting"]) == (23, 19, 4)    # one row per message
    first = day["rows"][0]
    assert (first["received"], first["room"], first["status"], first["ack_at"]) == ("10:41:44", "Room 4", "waiting", "—")
    ack = next(r for r in day["rows"] if r["room"] == "Room 7" and r["ack_at"] == "10:41:02")
    assert (ack["received"], ack["response"], ack["status"]) == ("10:36:21", "4m 41s", "acknowledged")
    pain = next(r for r in day["rows"] if r["room"] == "Room 15" and r["received"] == "10:40:32")
    assert pain["status"] == "notreceived"
    assert d["stats"]["longest_response"] != "—"
    assert d["waiting_now"] == 4


def test_duration_reads_hours_over_an_hour():
    assert views.duration(261) == "4m 21s"
    assert views.duration(1607 * 60) == "26h 47m"


def test_log_other_ranges(db_path):
    assert views.log_payload(db_path, "yesterday", now=NOW)["stats"]["received"] == 6
    week = views.log_payload(db_path, "week", now=NOW)
    assert week["stats"]["received"] == 23 + 6 + 2 + 1
    assert [d["title"] for d in week["days"]][0] == "Sunday, 25 October 2026"


def test_bedside_states(db_path):
    room_09, room_15 = "Room 9", "Room 15"
    d = views.bedside_payload(db_path, room_09, now=NOW)
    assert d["state"] == "sent" and d["latest"]["message"] == "Water"
    assert [s["state"] for s in d["steps"]] == ["done", "done", "current"]
    assert d["messages"][0]["status"] == "Waiting for nurse"
    assert any(m["status"] == "Seen by nurse" for m in d["messages"][1:])
    d = views.bedside_payload(db_path, room_15, now=NOW)
    assert d["state"] == "notdelivered" and d["latest"]["pill"] == "Not delivered"
    d = views.bedside_payload(db_path, room_09, demo="hands", now=NOW)
    assert d["camera"]["label"] == "Keep your hands in view" and d["messages"] == []
    d = views.bedside_payload(db_path, "Room 99", now=NOW)
    assert d["state"] == "watching" and d["latest"]["message"] is None


@pytest.mark.parametrize("url", ["/station", "/station?demo=new", "/station?demo=empty", "/station?demo=offline",
                                 "/station/log"])
def test_nurse_pages_render(nurse, url):
    r = nurse.get(url)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Sign Language Call System" in html and "Sign Out" in html and "Demo Nurse" in html
    assert "Bed " not in html and "/bedside" not in html     # no way into the patient app from here


@pytest.mark.parametrize("url", ["/bedside/setup", "/bedside/setup?demo=error", "/bedside?demo=watching",
                                 "/bedside?demo=notdelivered", "/bedside?demo=messages"])
def test_patient_pages_render(bedside, url):
    r = bedside.get(url)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Sign Language Call System" in html and "/station" not in html     # no way into the dashboard from here


def test_apis(nurse, bedside):
    assert nurse.get("/api/live").get_json()["waiting"]
    assert nurse.get("/api/log?range=week").get_json()["range"] == "week"
    assert bedside.get("/api/bedside?demo=seen").get_json()["latest"]["pill"] == "Seen by nurse"
    assert bedside.get("/api/bedside").status_code == 400   # no room set up yet


def test_apps_are_separate(nurse, bedside):
    assert nurse.get("/bedside").status_code == 404
    assert nurse.get("/api/bedside").status_code == 404
    assert bedside.get("/station").status_code == 404
    assert bedside.get("/api/live").status_code == 404


def test_dashboard_needs_sign_in(db_path):
    c = nurse_app(db_path).test_client()
    page = c.get("/station")
    assert page.status_code == 302 and "/login?next=/station" in page.headers["Location"]
    api = c.get("/api/live")
    assert api.status_code == 401 and api.get_json()["error"] == "Sign-in required"
    assert c.get("/login").status_code == 200
    wrong = sign_in(c, password="nope")
    assert wrong.status_code == 401 and "incorrect" in wrong.get_data(as_text=True)
    ok = c.post("/login", data={"staff_id": "DEMO", "password": DEMO_PASSWORD, "next": "/station/log"})
    assert ok.status_code == 302 and ok.headers["Location"].endswith("/station/log")    # IDs aren't case-sensitive
    assert c.get("/api/live").status_code == 200
    assert c.post("/logout").status_code == 302
    assert c.get("/api/live").status_code == 401


def test_sign_in_only_redirects_within_the_app(db_path):
    c = nurse_app(db_path).test_client()
    r = c.post("/login", data={**STAFF, "next": "https://evil.example/"})
    assert r.headers["Location"].endswith("/station")


def test_lockout_after_five_wrong_passwords(db_path):
    c = nurse_app(db_path, LOGIN_LOCK_SECONDS=60).test_client()
    for _ in range(4):
        assert "incorrect" in sign_in(c, password="wrong").get_data(as_text=True)
    assert "Too many wrong attempts" in sign_in(c, password="wrong").get_data(as_text=True)
    locked = sign_in(c)     # even the right password waits until the lock ends
    assert locked.status_code == 401 and "Too many wrong attempts" in locked.get_data(as_text=True)


def test_disabled_account_is_signed_out(db_path, nurse):
    assert nurse.get("/api/live").status_code == 200
    auth.set_active(db_path, DEMO_STAFF_ID, False)
    assert nurse.get("/api/live").status_code == 401


def test_staff_accounts_store_only_hashes(tmp_path):
    path = str(tmp_path / "n.db")
    auth.add_staff(path, "Nurse01", "Aisha", "correct horse")
    stored = sqlite3.connect(path).execute("SELECT staff_id, password_hash FROM staff").fetchone()
    assert stored[0] == "nurse01" and "correct horse" not in stored[1]
    assert auth.verify(path, "NURSE01", "correct horse")["name"] == "Aisha"
    assert auth.verify(path, "nurse01", "wrong") is None
    assert auth.verify(path, "nobody", "correct horse") is None


def test_no_accounts_hint(tmp_path):
    path = str(tmp_path / "empty.db")
    auth.list_staff(path)    # creates an empty staff table
    html = nurse_app(path).test_client().get("/login").get_data(as_text=True)
    assert "No staff accounts yet" in html and "manage_staff.py add" in html


def test_setup_needs_staff_sign_in(bedside, settings_path):
    assert bedside.get("/bedside").headers["Location"].endswith("/bedside/setup")
    bad = bedside.post("/bedside/setup", data={"room": "12!", **STAFF})
    assert bad.status_code == 400 and "letters and numbers only" in bad.get_data(as_text=True)
    no_staff = bedside.post("/bedside/setup", data={"room": "12", "staff_id": "demo", "password": "wrong"})
    assert no_staff.status_code == 400 and "incorrect" in no_staff.get_data(as_text=True)
    new = bedside.post("/bedside/setup", data={"room": "099", **STAFF})
    assert new.status_code == 302
    assert json.load(open(settings_path)) == {"room": "99", "camera": True}
    ok = bedside.post("/bedside/setup", data={"room": "12", **STAFF})
    assert ok.status_code == 302 and ok.headers["Location"].endswith("/bedside")
    assert json.load(open(settings_path)) == {"room": "12", "camera": True}
    page = bedside.get("/bedside").get_data(as_text=True)
    assert "Room 12" in page and "camera.mjpg" in page
    assert bedside.get("/api/bedside").get_json()["room"] == "Room 12"
    prefilled = bedside.get("/bedside/setup").get_data(as_text=True)
    assert 'value="12"' in prefilled
    assert 'name="password"' in prefilled and "demo1234" not in prefilled     # nobody stays signed in
    # Opening setup (Change Room) turns the camera off; the patient screen waits for Start
    assert json.load(open(settings_path)) == {"room": "12", "camera": False}
    assert bedside.get("/bedside").headers["Location"].endswith("/bedside/setup")
    assert bedside.post("/bedside/setup", data={"room": "12", **STAFF}).status_code == 302
    assert json.load(open(settings_path)) == {"room": "12", "camera": True}
    assert bedside.get("/bedside").status_code == 200


def test_patient_app_only_from_this_laptop(db_path, settings_path):
    app = create_patient_app({"NURSECALL_DB": db_path, "BEDSIDE_SETTINGS": settings_path, "SECRET_KEY": "t"})
    c = app.test_client()
    assert c.get("/bedside", environ_base={"REMOTE_ADDR": "192.168.1.20"}).status_code == 403
    assert c.post("/bedside/setup", data={"room": "5", **STAFF}, environ_base={"REMOTE_ADDR": "192.168.1.20"}).status_code == 403
    assert c.post("/bedside/setup", data={"room": "5", **STAFF}, environ_base={"REMOTE_ADDR": "127.0.0.1"}).status_code == 302


def test_stale_status_counts_as_offline(db_path):
    fresh = (NOW - timedelta(seconds=5)).strftime("%Y-%m-%d %H:%M:%S")
    stale = (NOW - timedelta(seconds=60)).strftime("%Y-%m-%d %H:%M:%S")
    write_status(db_path, "detector", "online", fresh)
    write_status(db_path, "patient_unit", "online", stale)
    d = views.live_payload(db_path, now=NOW)
    online = {c["key"]: c["online"] for c in d["components"]}
    assert online == {"detector": True, "patient_unit": False, "nurse_station": False}
    assert d["components"][2]["unknown"]   # can't be checked without the patient unit
    assert [n["title"] for n in d["offline"]] == ["Patient Unit Offline"]


def test_bedside_live_camera_states(db_path):
    fresh = (NOW - timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S")
    write_status(db_path, "detector", "online", fresh)

    write_bedside(db_path, "Room 9", "recognising", "Pain")
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["state"] == "recognising" and d["camera"]["label"] == "Recognising… Pain"

    write_bedside(db_path, "Room 9", "already", "Water")
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["state"] == "already" and d["latest"]["pill"] == "Already sent"

    write_bedside(db_path, "Room 9", "hands")
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["state"] == "sent" and d["camera"]["label"] == "Keep your hands in view"

    # detect.py stopped: its last state is ignored and the patient is told the camera isn't running
    write_status(db_path, "detector", "online", (NOW - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"))
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["camera"]["label"] == "Camera not running" and d["camera"]["tone"] == "danger"
    assert d["state"] == "sent"                                    # the sent message stays on screen
    d = views.bedside_payload(db_path, "Room 99", now=NOW)
    assert d["state"] == "cameraoff" and "call button" in d["latest"]["body"]


def test_missing_database(tmp_path):
    client = create_app({"NURSECALL_DB": str(tmp_path / "none.db"), "TESTING": True, "SECRET_KEY": "t"}).test_client()
    with client.session_transaction() as s:
        s["staff_id"] = "demo"
    assert client.get("/login").status_code == 200        # sign-in page still works without a database
    assert client.get("/api/live").status_code == 401     # no database, so no accounts: nobody is signed in


def test_demo_mode_off_hides_prototype_bar(db_path):
    client = create_app({"NURSECALL_DB": db_path, "DEMO_MODE": False, "TESTING": True, "SECRET_KEY": "t"}).test_client()
    sign_in(client)
    html = client.get("/station?demo=empty").get_data(as_text=True)
    assert "proto-bar" not in html
    assert client.get("/api/live?demo=empty").get_json()["waiting"]


def test_seed_refuses_to_overwrite(db_path):
    with pytest.raises(SystemExit):
        seed(db_path, now=NOW)
    assert seed(db_path, reset=True, now=NOW + timedelta(minutes=1)) == 32


def test_nurse_station_unknown_while_patient_unit_offline(db_path):
    write_status(db_path, "patient_unit", "offline", NOW.strftime("%Y-%m-%d %H:%M:%S"))
    write_status(db_path, "nurse_station", "online", (NOW - timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S"))
    d = views.live_payload(db_path, now=NOW)
    station = next(c for c in d["components"] if c["key"] == "nurse_station")
    assert station["unknown"] and not station["online"]
    assert [n["title"] for n in d["offline"]] == ["Patient Unit Offline"]


def test_signing_again_while_not_delivered_says_so(db_path):
    """A message that never reached the nurse station still counts as waiting (so it isn't duplicated),
    but the patient must not be told "already sent - no need to sign again"."""
    fresh = (NOW - timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S")
    write_status(db_path, "detector", "online", fresh)
    with sqlite3.connect(db_path) as conn:
        room_id = conn.execute("SELECT room_id FROM rooms WHERE room_label = 'Room 9'").fetchone()[0]
        conn.execute("INSERT INTO requests (room_id, message, created_at, status, delivered) VALUES (?, 'Juice', ?, 'pending', 0)",
                     (room_id, (NOW - timedelta(minutes=3)).strftime("%Y-%m-%d %H:%M:%S")))
    write_bedside(db_path, "Room 9", "already", "Juice")
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["state"] == "stillnotdelivered"
    assert d["latest"]["pill"] == "Still not delivered" and d["latest"]["tone"] == "danger"
    assert "call button" in d["latest"]["body"] and "no need" not in d["latest"]["body"]
    assert d["camera"]["label"] == "Not delivered: Juice" and d["camera"]["tone"] == "danger"
    assert [s["state"] for s in d["steps"]] == ["done", "failed", "idle"]
    # The big message is identified by id, so the list can leave out exactly that one
    assert d["latest"]["id"] is not None
    assert d["latest"]["id"] in [m["id"] for m in d["messages"]]


def test_latest_message_id_matches_newest_row(db_path):
    fresh = (NOW - timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S")
    write_status(db_path, "detector", "online", fresh)
    d = views.bedside_payload(db_path, "Room 9", now=NOW)
    assert d["messages"] and d["latest"]["id"] == d["messages"][0]["id"]


def test_log_longer_ranges(db_path):
    week = views.log_payload(db_path, "week", now=NOW)
    month = views.log_payload(db_path, "month", now=NOW)
    every = views.log_payload(db_path, "all", now=NOW)
    assert month["range_label"] == "Last 30 days" and every["range_label"] == "All time"
    assert week["stats"]["received"] <= month["stats"]["received"] <= every["stats"]["received"]
    with sqlite3.connect(db_path) as conn:   # a message from months ago shows only in "All time"
        room_id = conn.execute("SELECT room_id FROM rooms LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO requests (room_id, message, created_at) VALUES (?, 'Old', ?)",
                     (room_id, (NOW - timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S")))
    assert views.log_payload(db_path, "all", now=NOW)["stats"]["received"] == every["stats"]["received"] + 1
    assert views.log_payload(db_path, "month", now=NOW)["stats"]["received"] == month["stats"]["received"]
