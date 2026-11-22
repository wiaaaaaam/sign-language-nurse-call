import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from . import db

# A real hash to compare against when the staff ID doesn't exist, so a wrong ID takes as long
# as a wrong password and doesn't reveal which IDs are real.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def normalise_id(staff_id):
    return (staff_id or "").strip().lower()


def verify(path, staff_id, password):
    """Returns the staff row ({'staff_id', 'name'}) if the ID and password match an active account."""
    row = db.staff_member(path, normalise_id(staff_id))
    ok = check_password_hash(row["password_hash"] if row else _DUMMY_HASH, password or "")
    if row and ok and row["active"]:
        return {"staff_id": row["staff_id"], "name": row["name"]}
    return None


def is_active(path, staff_id):
    row = db.staff_member(path, normalise_id(staff_id))
    return bool(row and row["active"])


class LoginLimiter:
    """Locks sign-in for a device (IP address) after too many wrong passwords."""

    def __init__(self, max_tries, lock_seconds):
        self.max_tries = max_tries
        self.lock_seconds = lock_seconds
        self._fails = {}            # ip -> (count, locked_until)
        self._lock = threading.Lock()

    def seconds_left(self, ip):
        with self._lock:
            count, until = self._fails.get(ip, (0, 0))
        return max(0, int(until - time.time() + 0.999))

    def failed(self, ip):
        with self._lock:
            count, until = self._fails.get(ip, (0, 0))
            if until and until <= time.time():
                count, until = 0, 0
            count += 1
            if count >= self.max_tries:
                until = time.time() + self.lock_seconds
                count = 0
            self._fails[ip] = (count, until)

    def succeeded(self, ip):
        with self._lock:
            self._fails.pop(ip, None)


def secret_key(path):
    """Loads the session secret, creating a random one on first run."""
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read().strip()
        if key:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


# ---------------------------------------------------------------- account management (manage_staff.py)

STAFF_TABLE = """
CREATE TABLE IF NOT EXISTS staff (
    staff_id       TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL
);
"""


def _write(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.executescript(STAFF_TABLE)
    return conn


def add_staff(path, staff_id, name, password):
    staff_id = normalise_id(staff_id)
    conn = _write(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO staff (staff_id, name, password_hash, active, created_at) VALUES (?, ?, ?, 1, ?)",
                (staff_id, name.strip(), generate_password_hash(password),
                 datetime.now().isoformat(sep=" ", timespec="seconds")))
    finally:
        conn.close()


def set_password(path, staff_id, password):
    conn = _write(path)
    try:
        with conn:
            return conn.execute("UPDATE staff SET password_hash = ? WHERE staff_id = ?",
                                (generate_password_hash(password), normalise_id(staff_id))).rowcount > 0
    finally:
        conn.close()


def set_active(path, staff_id, active):
    conn = _write(path)
    try:
        with conn:
            return conn.execute("UPDATE staff SET active = ? WHERE staff_id = ?",
                                (1 if active else 0, normalise_id(staff_id))).rowcount > 0
    finally:
        conn.close()


def list_staff(path):
    conn = _write(path)
    try:
        return conn.execute("SELECT staff_id, name, active, created_at FROM staff ORDER BY staff_id").fetchall()
    finally:
        conn.close()
