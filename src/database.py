"""
SQLite storage for the nurse call system.

nursecall.db   Operational data. The nurse dashboard and patient screen read ONLY this file.
               rooms, requests, system_status, staff, bedside_state

evaluation.db  Testing data for the report. Never opened by the dashboard.
               sessions, predictions, deliveries.
"""
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from config import DATABASE_DIR, EVALUATION_DB, NURSECALL_DB
from schema import EVALUATION_SCHEMA, NURSECALL_SCHEMA


def now(precise=False):
    return datetime.now().isoformat(sep=" ", timespec="milliseconds" if precise else "seconds")


def room_label(room):
    """'12' -> 'Room 12', '03' -> 'Room 3', '4b' -> 'Room 4B'. One label per room, always."""
    room = str(room).strip().upper()
    return f"Room {room.lstrip('0') or room}"


@contextmanager
def _open(path):
    """Opens a connection, commits if everything worked, always closes.
    A new connection per call keeps it safe to use from several threads."""
    conn = sqlite3.connect(path, timeout=5)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _upgrade(conn):
    """Brings a database made by an older version up to date."""
    columns = [row[1] for row in conn.execute("PRAGMA table_info(requests)")]
    if "request_type" in columns and "message" not in columns:
        conn.execute("ALTER TABLE requests RENAME COLUMN request_type TO message")


def init_databases():
    DATABASE_DIR.mkdir(exist_ok=True)
    for path, schema in ((NURSECALL_DB, NURSECALL_SCHEMA), (EVALUATION_DB, EVALUATION_SCHEMA)):
        with _open(path) as conn:
            # WAL lets the dashboard read while detect.py is writing
            conn.execute("PRAGMA journal_mode = WAL")
            if path == NURSECALL_DB:
                _upgrade(conn)
            conn.executescript(schema)


# ===================== nursecall.db =====================

def _room_id(conn, room):
    label = room_label(room)
    conn.execute("INSERT OR IGNORE INTO rooms (room_label) VALUES (?)", (label,))
    return conn.execute("SELECT room_id FROM rooms WHERE room_label = ?", (label,)).fetchone()[0]


def ensure_room(room):
    with _open(NURSECALL_DB) as conn:
        return _room_id(conn, room)


def add_request(room, message):
    """Saves a new message. Returns its id, or None if the same room already
    has the same message waiting (same rule as the nurse station queue)."""
    with _open(NURSECALL_DB) as conn:
        room_id = _room_id(conn, room)
        waiting = conn.execute(
            "SELECT 1 FROM requests WHERE room_id = ? AND message = ? AND status = 'pending'",
            (room_id, message)).fetchone()
        if waiting:
            return None
        cur = conn.execute(
            "INSERT INTO requests (room_id, message, created_at) VALUES (?, ?, ?)",
            (room_id, message, now()))
        return cur.lastrowid


def waiting_request(room, message):
    """The id of this room's waiting message with this text, or None."""
    with _open(NURSECALL_DB) as conn:
        row = conn.execute(
            """SELECT r.request_id FROM requests r JOIN rooms m ON m.room_id = r.room_id
               WHERE m.room_label = ? AND r.message = ? AND r.status = 'pending'""",
            (room_label(room), message)).fetchone()
        return row[0] if row else None


def waiting_requests(room, only_undelivered=False):
    """This room's waiting messages, oldest first, as (request_id, message) pairs.
    only_undelivered: just the ones that haven't reached the nurse station yet."""
    with _open(NURSECALL_DB) as conn:
        return conn.execute(
            f"""SELECT r.request_id, r.message FROM requests r JOIN rooms m ON m.room_id = r.room_id
                WHERE m.room_label = ? AND r.status = 'pending'
                {"AND r.delivered = 0" if only_undelivered else ""}
                ORDER BY r.created_at, r.request_id""",
            (room_label(room),)).fetchall()


def set_delivered(request_id, delivered):
    """A failed reminder doesn't undo a delivery the nurse station already confirmed."""
    with _open(NURSECALL_DB) as conn:
        if delivered:
            conn.execute("UPDATE requests SET delivered = 1 WHERE request_id = ?", (request_id,))
        else:
            conn.execute("UPDATE requests SET delivered = 0 WHERE request_id = ? AND delivered IS NOT 1",
                         (request_id,))


def acknowledge(request_id):
    """Marks one message as acknowledged. Returns True if it was waiting."""
    with _open(NURSECALL_DB) as conn:
        cur = conn.execute(
            """UPDATE requests SET status = 'acknowledged', acknowledged_at = ?
               WHERE request_id = ? AND status = 'pending'""",
            (now(), request_id))
        return cur.rowcount > 0


def set_status(component, status):
    with _open(NURSECALL_DB) as conn:
        conn.execute(
            """INSERT INTO system_status (component, status, last_seen) VALUES (?, ?, ?)
               ON CONFLICT(component) DO UPDATE SET status = excluded.status,
                                                    last_seen = excluded.last_seen""",
            (component, status, now()))


def set_bedside_state(room, state, message=None):
    with _open(NURSECALL_DB) as conn:
        conn.execute(
            """INSERT INTO bedside_state (room_label, state, message, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(room_label) DO UPDATE SET state = excluded.state,
                   message = excluded.message, updated_at = excluded.updated_at""",
            (room_label(room), state, message, now()))


# ===================== evaluation.db =====================

def start_session(notes=""):
    with _open(EVALUATION_DB) as conn:
        return conn.execute("INSERT INTO sessions (started_at, notes) VALUES (?, ?)",
                            (now(), notes)).lastrowid


def end_session(session_id):
    with _open(EVALUATION_DB) as conn:
        conn.execute("UPDATE sessions SET ended_at = ? WHERE session_id = ?", (now(), session_id))


def log_delivery(session_id, request_id, sign, delivered, delivery_ms):
    with _open(EVALUATION_DB) as conn:
        conn.execute(
            """INSERT INTO deliveries (session_id, request_id, sign, timestamp, delivered, delivery_ms)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (session_id, request_id, sign, now(precise=True), int(delivered), delivery_ms))


class PredictionLogger:
    """Collects predictions in memory and writes them in batches,
    so logging every frame doesn't slow down detection."""

    def __init__(self, session_id, flush_every=2.0):
        self.session_id = session_id
        self.flush_every = flush_every
        self._rows = []
        self._last_flush = time.time()
        self._lock = threading.Lock()

    def log(self, sign, confidence, landmark_ms, inference_ms):
        with self._lock:
            self._rows.append((self.session_id, now(precise=True), sign,
                               confidence, landmark_ms, inference_ms))
        if time.time() - self._last_flush >= self.flush_every:
            self.flush()

    def flush(self):
        with self._lock:
            rows, self._rows = self._rows, []
        self._last_flush = time.time()
        if rows:
            with _open(EVALUATION_DB) as conn:
                conn.executemany(
                    """INSERT INTO predictions (session_id, timestamp, predicted_sign, confidence,
                                                landmark_ms, inference_ms)
                       VALUES (?, ?, ?, ?, ?, ?)""", rows)


if __name__ == "__main__":
    init_databases()
    print(f"Created {NURSECALL_DB}")
    print(f"Created {EVALUATION_DB}")