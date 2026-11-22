"""Fill the Nurse Call database with the design brief's sample data, for testing without hardware.

Times are written relative to now, so wait counters read like the brief (Room 12 waiting ~4m).

    python seed_demo.py            # create tables and seed an empty database
    python seed_demo.py --reset    # wipe existing rooms/requests/status first
    python seed_demo.py --db path/to/other.db
"""
import argparse
import importlib.util
import os
import sqlite3
from datetime import datetime, timedelta

import config
from werkzeug.security import generate_password_hash

DEMO_STAFF_ID, DEMO_PASSWORD = "demo", "demo1234"

def load_schema():
    """Uses the same table definitions as src/database.py, so demo data and real data never differ."""
    path = os.path.join(config.PROJECT_DIR, "src", "schema.py")
    spec = importlib.util.spec_from_file_location("nursecall_schema", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.NURSECALL_SCHEMA


# Status rows in demo data never go stale, so the pills stay online without detect.py running.
# detect.py overwrites them with real heartbeats as soon as it starts.
DEMO_LAST_SEEN = "9999-12-31 23:59:59"

ROOMS = ["Room 3", "Room 4", "Room 7", "Room 9", "Room 12", "Room 15"]

# (room, message, seconds before now, delivered) — the brief's live queue.
WAITING = [
    ("Room 12", "I need to use the toilet", 252, 1),
    ("Room 9", "Water", 158, 1),
    ("Room 15", "Pain", 106, 0),
    ("Room 4", "I need an extra blanket", 34, 1),
]

# (room, message, seconds before now created, seconds before now acknowledged)
ACKNOWLEDGED = [
    ("Room 7", "Can you help me sit up", 357, 76),
    ("Room 3", "Medicine", 424, 123),
]

# Earlier acknowledged requests today: (room, message, minutes before now, response seconds)
EARLIER_TODAY = [
    ("Room 9", "Water", 262, 118), ("Room 3", "Medicine", 250, 164), ("Room 12", "Help", 231, 97),
    ("Room 15", "Pain", 214, 142), ("Room 4", "Water", 200, 205), ("Room 7", "Medicine", 186, 131),
    ("Room 9", "Water", 171, 88), ("Room 12", "Pain", 158, 176), ("Room 3", "Help", 140, 152),
    ("Room 15", "Water", 122, 121), ("Room 4", "Medicine", 105, 199), ("Room 7", "Pain", 90, 110),
    ("Room 9", "Water", 74, 143), ("Room 12", "Blanket", 58, 167), ("Room 3", "Medicine", 41, 128),
    ("Room 15", "Help", 27, 184), ("Room 4", "Water", 15, 96),
]

# Yesterday and earlier this week: (days ago, hour, minute, room, message, response seconds)
EARLIER_DAYS = [
    (1, 7, 12, "Room 3", "Water", 141), (1, 8, 40, "Room 9", "Pain", 203), (1, 9, 5, "Room 12", "Medicine", 117),
    (1, 11, 22, "Room 4", "Help", 165), (1, 14, 51, "Room 7", "Water", 132), (1, 19, 8, "Room 15", "Medicine", 188),
    (3, 10, 15, "Room 12", "Water", 154), (3, 16, 2, "Room 9", "I need to use the toilet", 99),
    (5, 8, 30, "Room 3", "Pain", 176),
]


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def seed(path, reset=False, now=None):
    now = (now or datetime.now()).replace(microsecond=0)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(load_schema())
        existing = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        if existing and not reset:
            raise SystemExit(f"{path} already has {existing} requests. Re-run with --reset to replace them with demo data.")
        conn.execute("DELETE FROM requests")
        conn.execute("DELETE FROM rooms")
        conn.execute("DELETE FROM system_status")
        conn.execute("DELETE FROM bedside_state")

        ids = {}
        for label in ROOMS:
            ids[label] = conn.execute("INSERT INTO rooms (room_label, active) VALUES (?, 1)", (label,)).lastrowid

        rows = []
        for room, msg, mins, response in EARLIER_TODAY:
            created = now - timedelta(minutes=mins)
            rows.append((ids[room], msg, "acknowledged", 1, created, created + timedelta(seconds=response)))
        for room, msg, created_ago, acked_ago in ACKNOWLEDGED:
            rows.append((ids[room], msg, "acknowledged", 1, now - timedelta(seconds=created_ago), now - timedelta(seconds=acked_ago)))
        for room, msg, ago, delivered in WAITING:
            rows.append((ids[room], msg, "pending", delivered, now - timedelta(seconds=ago), None))
        for days, hour, minute, room, msg, response in EARLIER_DAYS:
            created = (now - timedelta(days=days)).replace(hour=hour, minute=minute, second=7)
            rows.append((ids[room], msg, "acknowledged", 1, created, created + timedelta(seconds=response)))

        rows.sort(key=lambda r: r[4])
        conn.executemany(
            "INSERT INTO requests (room_id, message, status, delivered, created_at, acknowledged_at) VALUES (?, ?, ?, ?, ?, ?)",
            [(r[0], r[1], r[2], r[3], fmt(r[4]), fmt(r[5]) if r[5] else None) for r in rows],
        )
        conn.executemany(
            "INSERT INTO system_status (component, status, last_seen) VALUES (?, 'online', ?)",
            [(c, DEMO_LAST_SEEN) for c in ("detector", "patient_unit", "nurse_station")],
        )
        # Demo sign-in for previewing the dashboard (demo data only; real accounts: manage_staff.py)
        conn.execute("INSERT OR REPLACE INTO staff (staff_id, name, password_hash, active, created_at) VALUES (?, ?, ?, 1, ?)",
                     (DEMO_STAFF_ID, "Demo Nurse", generate_password_hash(DEMO_PASSWORD), fmt(now)))
        conn.commit()
    finally:
        conn.close()
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=config.NURSECALL_DB, help="database path (default: config.NURSECALL_DB)")
    parser.add_argument("--reset", action="store_true", help="replace existing rooms, requests and status rows")
    args = parser.parse_args()
    count = seed(args.db, reset=args.reset)
    print(f"Seeded {count} requests across {len(ROOMS)} rooms into {args.db}")
    print(f"Demo sign-in:  staff ID '{DEMO_STAFF_ID}', password '{DEMO_PASSWORD}'")
