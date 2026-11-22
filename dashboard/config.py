"""Settings for the two Nurse Call web apps.

  app.py           Nurse dashboard
  patient_app.py   Bedside patient screen

"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)          # the project folder (dashboard/ sits inside it)
DATABASE_DIR = os.path.join(PROJECT_DIR, "database")

# SQLite database written by src/detect.py. The web apps only read it
# (manage_staff.py is the only thing here that writes, to add nurse accounts).
NURSECALL_DB = os.environ.get("NURSECALL_DB", os.path.join(DATABASE_DIR, "nursecall.db"))

# Room chosen on the bedside setup screen read by detect.py which passes it on to the patient unit
BEDSIDE_SETTINGS = os.environ.get("NURSECALL_BEDSIDE", os.path.join(DATABASE_DIR, "bedside.json"))

# Prototype bar for previewing screen states (off unless NURSECALL_DEMO=1)
DEMO_MODE = os.environ.get("NURSECALL_DEMO", "0") != "0"

# How often pages fetch fresh data, in milliseconds.
POLL_INTERVAL_MS = 2000

# A part of the system counts as offline if it hasn't reported in this long.
# detect.py reports every 5 seconds.
STATUS_TIMEOUT_SECONDS = 15

# Static header label for the station dashboard.
WARD_LABEL = "Ward 4B · Nurse Station"

# A waiting message gets the NEW highlight for this many seconds after it arrives.
NEW_HIGHLIGHT_SECONDS = 8

# ---------------------------------------------------------------- Nurse dashboard (app.py)
HOST = os.environ.get("NURSECALL_HOST", "127.0.0.1")
PORT = int(os.environ.get("NURSECALL_PORT", "5000"))

# Nurses stay signed in for one shift
SESSION_HOURS = 12
# After this many wrong passwords from one device, sign-in is locked for LOGIN_LOCK_SECONDS.
LOGIN_MAX_TRIES = 5
LOGIN_LOCK_SECONDS = 60

# Encrypted connection (HTTPS) for the dashboard
DASHBOARD_HTTPS = os.environ.get("NURSECALL_HTTPS", "0") == "1"

# ---------------------------------------------------------------- Patient app (patient_app.py)
PATIENT_HOST = "127.0.0.1"
PATIENT_PORT = int(os.environ.get("NURSECALL_PATIENT_PORT", "5050"))

# After staff press Start the patient screen says "Camera starting…", not "not running"
CAMERA_STARTUP_SECONDS = 60

# Live camera image for the patient screen, streamed by detect.py on this laptop.
CAMERA_STREAM_URL = os.environ.get("NURSECALL_CAMERA_URL", "http://127.0.0.1:5001/camera.mjpg") or None

# Signs sessions so they can't be forged. Created automatically on first run; keep it out of GitHub.
SECRET_KEY_FILE = os.path.join(DATABASE_DIR, ".secret_key")