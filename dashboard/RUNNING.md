# Running Sign Language Nurse Call

The interface is **two separate web apps** that share one database:

| App | File | Who uses it | Where it opens | Sign-in |
|---|---|---|---|---|
| **Patient screen** | `patient_app.py` | the patient at the bedside | only on the bedside laptop: `http://localhost:5050` | none for patients; changing the room needs a staff ID + password |
| **Nurse dashboard** | `app.py` | nurses | `http://localhost:5000` (this laptop; can be opened up to other devices, see below) | staff account required |

They open as two separate windows, and neither app has any way into the other.

## First time: create a nurse account

In the `dashboard` folder:

```sh
pip install flask
python manage_staff.py add nurse01        # asks for a name and a password (8+ characters)
python manage_staff.py list
```

Other commands: `password nurse01` (new password), `disable nurse01` (signs them out everywhere), `enable nurse01`.
Passwords are stored only as salted hashes, never as readable text. There is no sign-up page.

## Everyday use

Double-click **`Start Nurse Call.bat`** in the project folder (or run `python start.py`). It starts:

1. `src/detect.py`: camera, sign recognition, patient unit, database
2. `dashboard/patient_app.py`: opened full screen on this laptop
3. `dashboard/app.py`: the nurse dashboard, in its own window, asking a nurse to sign in

Switch between the two windows with **Alt+Tab**. `python start.py --no-station` opens only the patient screen.
Stop everything with **Ctrl+C** in the start window.

**Using another device as the nurse station:** set `HOST = "0.0.0.0"` in `config.py`, then open
`http://<laptop address>:5000/station` on that device (same Wi-Fi).

## Sign-in details

- Nurses stay signed in on a device for 12 hours (one shift); **Sign Out** is at the bottom of the sidebar.
- 5 wrong passwords from one device lock sign-in on that device for 60 seconds.
- Disabling an account signs that nurse out on every device straight away.
- Settings: `SESSION_HOURS`, `LOGIN_MAX_TRIES`, `LOGIN_LOCK_SECONDS` in `config.py`.

## HTTPS (optional)

The dashboard can use an encrypted connection:

```sh
pip install cryptography
set NURSECALL_HTTPS=1          (Windows; on Mac/Linux: export NURSECALL_HTTPS=1)
python start.py
```

It uses a self-made certificate, so each browser shows a "not private" warning the first time (Advanced → Proceed).
A hospital deployment would use a certificate from the hospital's IT instead. The patient screen never leaves the laptop, so it doesn't need HTTPS.

## How the parts connect

- **Database:** `database/nursecall.db`. `detect.py` writes it; both apps only read it (`manage_staff.py` adds accounts).
- **Room:** chosen on the bedside setup screen with a staff ID and password, saved to `database/bedside.json`. `detect.py` passes it to the patient unit within a second.
- **Camera:** streamed by `detect.py` to the patient screen from `http://127.0.0.1:5001/camera.mjpg` (this laptop only).
- **Session secret:** `database/.secret_key`, created on first run. Keep the `database/` folder out of GitHub.

## Preview without hardware (demo data)

```sh
python seed_demo.py --reset     # sample requests + a demo sign-in: staff ID "demo", password "demo1234"
python app.py                   # http://localhost:5000
python patient_app.py           # http://localhost:5050
```

Delete `database/nursecall.db` before real testing, so demo rows (and the demo account) don't mix with real ones.

## Settings (`config.py`)

- `DEMO_MODE`: shows the prototype bar for previewing every state. **Turn it off for the viva** (`NURSECALL_DEMO=0`).
- `STATUS_TIMEOUT_SECONDS`, `POLL_INTERVAL_MS`, `NEW_HIGHLIGHT_SECONDS`, `WARD_LABEL`, ports and addresses.

## Tests

```sh
pip install pytest && python -m pytest -q
```