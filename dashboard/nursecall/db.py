"""Read-only access to the Nurse Call SQLite database written by detect.py."""
import os
import sqlite3
from datetime import datetime

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


class DatabaseUnavailable(Exception):
    pass


def connect(path):
    if not os.path.exists(path):
        raise DatabaseUnavailable(f"Database not found at {path}. Start detect.py, or run seed_demo.py for demo data.")
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error as e:
        raise DatabaseUnavailable(str(e)) from e
    conn.row_factory = sqlite3.Row
    return conn


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.strptime(value[:19], TIME_FORMAT)
    except ValueError:
        return None


def _query(path, sql, args=()):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    except sqlite3.Error as e:
        raise DatabaseUnavailable(str(e)) from e
    finally:
        conn.close()


def rooms(path):
    return _query(path, "SELECT room_id, room_label, active FROM rooms ORDER BY room_label")


def system_status(path):
    rows = _query(path, "SELECT component, status, last_seen FROM system_status")
    return {r["component"]: r for r in rows}


def requests_between(path, start, end):
    """Requests created in [start, end), joined with their room label."""
    return _query(
        path,
        """SELECT q.request_id, q.room_id, r.room_label, q.message, q.status, q.delivered,
                  q.created_at, q.acknowledged_at
             FROM requests q LEFT JOIN rooms r ON r.room_id = q.room_id
            WHERE q.created_at >= ? AND q.created_at < ?
            ORDER BY q.created_at""",
        (start.strftime(TIME_FORMAT), end.strftime(TIME_FORMAT)),
    )


def pending_requests(path):
    return _query(
        path,
        """SELECT q.request_id, q.room_id, r.room_label, q.message, q.status, q.delivered,
                  q.created_at, q.acknowledged_at
             FROM requests q LEFT JOIN rooms r ON r.room_id = q.room_id
            WHERE q.status = 'pending'
            ORDER BY q.created_at""",
    )


def acknowledged_between(path, start, end):
    return _query(
        path,
        """SELECT q.request_id, q.room_id, r.room_label, q.message, q.status, q.delivered,
                  q.created_at, q.acknowledged_at
             FROM requests q LEFT JOIN rooms r ON r.room_id = q.room_id
            WHERE q.status = 'acknowledged' AND q.acknowledged_at >= ? AND q.acknowledged_at < ?
            ORDER BY q.acknowledged_at DESC""",
        (start.strftime(TIME_FORMAT), end.strftime(TIME_FORMAT)),
    )


def room_requests(path, room_id, since, limit=5):
    return _query(
        path,
        """SELECT request_id, message, status, delivered, created_at, acknowledged_at
             FROM requests WHERE room_id = ? AND created_at >= ?
            ORDER BY created_at DESC LIMIT ?""",
        (room_id, since.strftime(TIME_FORMAT), limit),
    )


def waiting_request(path, room_id, message):
    """This room's waiting (not yet seen) copy of a message, from any day, or None."""
    rows = _query(
        path,
        """SELECT request_id, message, status, delivered, created_at
             FROM requests WHERE room_id = ? AND message = ? AND status = 'pending'
            ORDER BY created_at DESC LIMIT 1""",
        (room_id, message),
    )
    return rows[0] if rows else None


def room_by_label(path, label):
    rows = _query(path, "SELECT room_id, room_label, active FROM rooms WHERE room_label = ?", (label,))
    return rows[0] if rows else None


def bedside_state(path, label):
    """What the bedside camera is doing right now, written by detect.py. None if unknown."""
    try:
        rows = _query(path, "SELECT state, message, updated_at FROM bedside_state WHERE room_label = ?", (label,))
    except DatabaseUnavailable:
        return None   # older database without this table
    return rows[0] if rows else None


def staff_member(path, staff_id):
    """One nurse account, or None. Missing table (no accounts created yet) also returns None."""
    try:
        rows = _query(path, "SELECT staff_id, name, password_hash, active FROM staff WHERE staff_id = ?", (staff_id,))
    except DatabaseUnavailable:
        return None
    return rows[0] if rows else None


def staff_count(path):
    try:
        return _query(path, "SELECT COUNT(*) AS n FROM staff WHERE active = 1")[0]["n"]
    except DatabaseUnavailable:
        return 0
