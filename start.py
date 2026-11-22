"""
Starts the whole system
"""
import argparse
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DASHBOARD_PORT = int(os.environ.get("NURSECALL_PORT", "5000"))
PATIENT_PORT = int(os.environ.get("NURSECALL_PATIENT_PORT", "5050"))
HTTPS = os.environ.get("NURSECALL_HTTPS", "0") == "1"
STOP_FILE = ROOT / "database" / "stop"      # tells detect.py to stop cleanly
CLOSE_WAIT = 5        # seconds after the window says "closing" (a refresh comes back sooner than this)
SILENT_LIMIT = 10     # no heartbeat from the patient window for this long = it was closed
SCHEME = "https" if HTTPS else "http"

BROWSERS = [   # used to open the patient screen as a full-screen app window
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


# The two screens installed as Edge apps (edge://apps)
EDGE_APP_PATIENT = os.environ.get("NURSECALL_EDGE_APP_PATIENT", "gdaniabjflpiihlcldahhibcennmknph")   # localhost:5050
EDGE_APP_STATION = os.environ.get("NURSECALL_EDGE_APP_STATION", "hcpbgopekdckciiebemnhbnmgdohknkc")   # localhost:5000


def edge_path():
    for path in BROWSERS[:2]:
        if Path(path).exists():
            return path
    return None


def open_edge_app(app_id, full_screen=False):
    """Opens one of the installed Edge apps. Returns False if Edge or the app ID isn't available."""
    edge = edge_path()
    if not (app_id and edge):
        return False
    args = [edge, "--profile-directory=Default", f"--app-id={app_id}"]
    if full_screen:
        args.append("--start-fullscreen")
    subprocess.Popen(args)
    return True


def wait_for(url, timeout=30):
    context = ssl._create_unverified_context() if url.startswith("https") else None   # self-made certificate
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2, context=context)
            return True
        except OSError:
            time.sleep(0.5)
    return False


def open_window(url, full_screen=False, app_id=None):
    """Opens a page as its own app-style window (no tabs or address bar), so the two screens stay separate"""
    if open_edge_app(app_id, full_screen):
        return
    for path in BROWSERS + [shutil.which("chromium"), shutil.which("google-chrome")]:
        if path and Path(path).exists():
            args = [path, "--new-window", f"--app={url}"]
            args.append("--start-fullscreen" if full_screen else "--window-size=1366,860")
            subprocess.Popen(args)
            return
    webbrowser.open(url)   # fallback: normal browser window (press F11 for full screen)


def open_in_browser(url):
    """Opens the nurse dashboard: as its installed Edge app if there is one, otherwise as a browser tab."""
    if open_edge_app(EDGE_APP_STATION):
        return
    webbrowser.open(url, new=2)


def camera_off():
    """Camera off until staff press Start on the bedside setup screen (at launch, and when the patient window closes)."""
    settings = ROOT / "database" / "bedside.json"
    try:
        data = json.loads(settings.read_text())
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and data.get("room"):
        settings.write_text(json.dumps({"room": data["room"], "camera": False}))


def window_info(base_url):
    context = ssl._create_unverified_context() if base_url.startswith("https") else None
    try:
        with urllib.request.urlopen(f"{base_url}/api/window", timeout=2, context=context) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def window_closed(base_url):
    """True once that app's window has been closed (not just refreshed or hidden behind another window)."""
    w = window_info(base_url)
    if not w or not w.get("seen"):
        return False               # the window hasn't opened yet
    closing, silent = w.get("closing_for"), w.get("since_poll") or 0
    return (closing is not None and closing >= CLOSE_WAIT) or silent >= SILENT_LIMIT


def window_open(base_url):
    w = window_info(base_url)
    return bool(w and w.get("seen") and w.get("closing_for") is None and (w.get("since_poll") or 0) < 4)


def stop(proc, name):
    if proc and proc.poll() is None:
        try:
            proc.wait(timeout=8)          # Ctrl+C reaches it too; give it time to save and close
        except subprocess.TimeoutExpired:
            print(f"Stopping {name}...")
            proc.terminate()


def main():
    parser = argparse.ArgumentParser(description="Start the sign language nurse call system.")
    parser.add_argument("--no-station", action="store_true", help="don't open the nurse dashboard in the browser")
    parser.add_argument("--no-browser", action="store_true", help="don't open any browser windows")
    parser.add_argument("--keep-running", action="store_true", help="don't stop when the patient window is closed")
    args = parser.parse_args()

    patient_base = f"http://localhost:{PATIENT_PORT}"
    station_base = f"{SCHEME}://localhost:{DASHBOARD_PORT}"
    if window_info(patient_base) is not None:
        # Already running: just reopen the windows that are closed.
        print("The nurse call system is already running.")
        if not window_open(patient_base):
            print("Opening the patient screen again.")
            open_window(patient_base + "/", full_screen=True, app_id=EDGE_APP_PATIENT)
        if not args.no_station and not window_open(station_base):
            print("Opening the nurse dashboard again.")
            time.sleep(1)
            open_in_browser(station_base + "/station")
        return

    python = sys.executable
    web = ROOT / "dashboard"
    STOP_FILE.unlink(missing_ok=True)       # left over from last time
    camera_off()
    print("Starting sign detection...")
    detect = subprocess.Popen([python, str(ROOT / "src" / "detect.py")], cwd=ROOT)
    print("Starting the patient screen and the nurse dashboard...")
    patient = subprocess.Popen([python, "patient_app.py"], cwd=web)
    dashboard = subprocess.Popen([python, "app.py"], cwd=web)
    programs = {"sign detection": detect, "patient screen": patient, "nurse dashboard": dashboard}

    patient_url = patient_base + "/"
    dashboard_url = station_base + "/station"
    if not (wait_for(patient_url) and wait_for(station_base + "/login")):
        print("The web apps didn't start. Is Flask installed?  pip install flask")
    else:
        if not args.no_browser:
            open_window(patient_url, full_screen=True, app_id=EDGE_APP_PATIENT)
            if not args.no_station:
                time.sleep(1)
                open_in_browser(dashboard_url)
        print()
        print(f"  Patient screen:   {patient_url}   (full screen window)")
        print(f"  Nurse dashboard:  {dashboard_url}   (its own window, sign in as a nurse)")
        print("  Switch between the two windows with Alt+Tab.")
        if not args.keep_running:
            print("  Closing the patient screen window turns the camera off (run Start Nurse Call again to reopen it).")
            if not args.no_station:
                print("  Closing the nurse dashboard window keeps the system running (run Start Nurse Call again to reopen it).")
        print("  No nurse account yet?  In the dashboard folder:  python manage_staff.py add nurse01")
        print()
    print("Press Ctrl+C to stop everything.\n")

    try:
        patient_closed = False
        station_closed = False
        while True:
            if not args.keep_running:
                if args.no_station or args.no_browser:
                    if window_closed(patient_base):        # no dashboard window: the patient window stops it all
                        print("\nPatient screen closed: stopping the system...")
                        break
                else:
                    if not station_closed and window_closed(station_base):
                        station_closed = True
                        print("\nNurse dashboard closed: the system keeps running.\n"
                              "Run Start Nurse Call again to reopen it, or press Ctrl+C here to stop everything.")
                    elif station_closed and window_open(station_base):
                        station_closed = False
                        print("Nurse dashboard opened again.")
                    if not patient_closed and window_closed(patient_base):
                        patient_closed = True
                        camera_off()
                        print("\nPatient screen closed: camera off. The nurse dashboard keeps monitoring the "
                              "patient unit and nurse station.\nRun Start Nurse Call again to reopen the patient screen.")
                    elif patient_closed and window_open(patient_base):
                        patient_closed = False
                        print("Patient screen opened again (press Start on the setup screen to turn the camera on).")
            for name, proc in list(programs.items()):
                if proc.poll() is not None:
                    print(f"\n{name.capitalize()} has stopped (see the messages above).")
                    del programs[name]
            if not programs:
                break
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        # Ask detection to stop cleanly first (it marks itself offline and releases the camera)
        STOP_FILE.parent.mkdir(exist_ok=True)
        STOP_FILE.touch()
        stop(detect, "sign detection")
        for name, proc in [("patient screen", patient), ("nurse dashboard", dashboard)]:
            if proc.poll() is None:
                proc.terminate()
                stop(proc, name)
        STOP_FILE.unlink(missing_ok=True)
        print("Stopped.")


if __name__ == "__main__":
    main()