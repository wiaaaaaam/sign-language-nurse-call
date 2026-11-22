"""Table definitions, shared by database.py and the dashboard's seed_demo.py.
No imports, so it can be loaded from anywhere"""

NURSECALL_SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    room_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    room_label   TEXT NOT NULL UNIQUE,            -- e.g. 'Room 12'
    active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS requests (
    request_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id          INTEGER NOT NULL REFERENCES rooms(room_id),
    message          TEXT NOT NULL,               -- what the patient signed, e.g. 'Water'
    status           TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'acknowledged')),
    delivered        INTEGER,                     -- 1 = reached nurse station, 0 = failed, NULL = sending
    created_at       TEXT NOT NULL,
    acknowledged_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_requests_status ON requests(status, created_at);

CREATE TABLE IF NOT EXISTS system_status (
    component  TEXT PRIMARY KEY,                  -- detector / patient_unit / nurse_station
    status     TEXT NOT NULL CHECK (status IN ('online', 'offline')),
    last_seen  TEXT NOT NULL
);

-- Nurse accounts for the dashboard (and for staff-only actions at the bedside).
-- Passwords are stored only as salted hashes, never as plain text.
CREATE TABLE IF NOT EXISTS staff (
    staff_id       TEXT PRIMARY KEY,               -- e.g. 'nurse01' (stored lower-case)
    name           TEXT NOT NULL,                  -- shown on the dashboard, e.g. 'Aisha'
    password_hash  TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL
);

-- What the bedside camera is doing right now, for the patient screen
CREATE TABLE IF NOT EXISTS bedside_state (
    room_label  TEXT PRIMARY KEY,
    state       TEXT NOT NULL,                    -- watching / hands / recognising / already
    message     TEXT,                             -- the sign being recognised, if any
    updated_at  TEXT NOT NULL
);
"""

EVALUATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    notes       TEXT
);

-- Every prediction the model makes while evaluation mode is on
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL REFERENCES sessions(session_id),
    timestamp       TEXT NOT NULL,
    predicted_sign  TEXT NOT NULL,
    confidence      REAL NOT NULL,
    landmark_ms     REAL NOT NULL,                -- MediaPipe time for this frame
    inference_ms    REAL NOT NULL                 -- LSTM time for this frame
);

-- Every confirmed message sent to the patient unit
CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES sessions(session_id),
    request_id   INTEGER,                         -- matches requests.request_id in nursecall.db
    sign         TEXT NOT NULL,
    timestamp    TEXT NOT NULL,
    delivered    INTEGER NOT NULL,
    delivery_ms  REAL                             -- laptop -> nurse station, end to end
);

"""
