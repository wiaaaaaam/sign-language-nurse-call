import argparse
import sqlite3
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import EVALUATION_DB   # noqa: E402

IDLE = "Idle"


def ts(text):
    return datetime.fromisoformat(text)


def open_db():
    if not EVALUATION_DB.exists():
        raise SystemExit(f"No evaluation database at {EVALUATION_DB}. Run a session with EVALUATION_MODE = True first.")
    return sqlite3.connect(f"file:{EVALUATION_DB.as_posix()}?mode=ro", uri=True)


def list_sessions(conn):
    rows = conn.execute(
        """SELECT s.session_id, s.started_at, s.ended_at,
                  (SELECT COUNT(DISTINCT request_id) FROM deliveries d WHERE d.session_id = s.session_id)
           FROM sessions s ORDER BY s.session_id""").fetchall()
    print("Session  Started               Ended                 Requests")
    for sid, started, ended, n in rows:
        print(f"{sid:>7}  {started:<20}  {ended or '(still open)':<20}  {n:>8}")


def mean(values):
    return statistics.mean(values) if values else float("nan")


def analyse(conn, session):
    preds = conn.execute(
        "SELECT timestamp, predicted_sign, landmark_ms, inference_ms FROM predictions "
        "WHERE session_id = ? ORDER BY prediction_id", (session,)).fetchall()
    if not preds:
        raise SystemExit(f"Session {session} has no predictions.")
    times = [ts(p[0]) for p in preds]
    signs = [p[1] for p in preds]

    # The first attempt to deliver each request (later rows are reminders or re-sends)
    first = {}
    for request_id, sign, stamp, delivered, delivery_ms in conn.execute(
            "SELECT request_id, sign, timestamp, delivered, delivery_ms FROM deliveries "
            "WHERE session_id = ? ORDER BY delivery_id", (session,)):
        first.setdefault(request_id, (sign, ts(stamp), delivered, delivery_ms))

    print(f"\nSession {session}: {len(first)} requests, {len(preds)} predictions\n")
    print(" No.  Request  Recognised   Sent at       Delivered  Time to send (s)")
    send_times, delivery_times = [], []
    for n, (request_id, (sign, sent, delivered, delivery_ms)) in enumerate(sorted(first.items()), 1):
        # Walk back from the moment it was sent to the first frame of the sign (the frame after Idle)
        i = max(k for k, t in enumerate(times) if t <= sent) if times[0] <= sent else None
        start = None
        if i is not None:
            while i >= 0 and signs[i] != IDLE:
                start = times[i]
                i -= 1
        seconds = (sent - start).total_seconds() if start else None
        if delivered and seconds is not None:
            send_times.append(seconds)
        if delivered:
            delivery_times.append(delivery_ms)
        shown = f"{seconds:.2f}" if seconds is not None else "-"
        print(f"{n:>4}  {request_id:>7}  {sign:<11}  {sent:%H:%M:%S}      {'yes' if delivered else 'NO':<9}  {shown:>8}")

    # Processing time per frame (the first prediction is left out: TensorFlow warms up on it)
    landmark = [p[2] for p in preds[1:]]
    inference = [p[3] for p in preds[1:]]
    gaps = [(b - a).total_seconds() for a, b in zip(times[1:], times[2:])]
    gaps = [g for g in gaps if g < 1.0]          # leave out pauses (camera off, setup screen)

    print("\nSummary")
    print(f"  Requests delivered:               {len(delivery_times)} of {len(first)}")
    if send_times:
        print(f"  Time to send (sign start -> nurse station): mean {mean(send_times):.2f} s, "
              f"min {min(send_times):.2f} s, max {max(send_times):.2f} s")
    print(f"  Landmark extraction (MediaPipe):  mean {mean(landmark):.1f} ms per frame")
    print(f"  Sign recognition (LSTM):          mean {mean(inference):.1f} ms per frame")
    if gaps:
        print(f"  Frame rate:                       {1 / mean(gaps):.1f} frames per second")
    if delivery_times:
        print(f"  Delivery over ESP-NOW:            mean {mean(delivery_times):.1f} ms "
              f"(first attempt of each delivered request)")


def main():
    parser = argparse.ArgumentParser(description="Timing results from evaluation.db")
    parser.add_argument("--session", type=int, help="session number (default: the latest)")
    parser.add_argument("--list", action="store_true", help="list the sessions and stop")
    args = parser.parse_args()

    conn = open_db()
    if args.list:
        list_sessions(conn)
        return
    session = args.session or conn.execute("SELECT MAX(session_id) FROM sessions").fetchone()[0]
    if session is None:
        raise SystemExit("No sessions yet. Run the system with EVALUATION_MODE = True first.")
    analyse(conn, session)


if __name__ == "__main__":
    main()