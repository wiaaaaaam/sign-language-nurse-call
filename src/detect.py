import json
import time
from collections import deque


import threading

import cv2
import numpy as np


import database as db
from camera_stream import CameraStream
from config import (ALERT_COOLDOWN, BEDSIDE_SETTINGS, STOP_FILE, CAMERA_INDEX, CAMERA_STREAM_PORT,
                    CONFIDENCE_THRESHOLD, CONFIRM_FRAMES, EVALUATION_MODE,
                    MODELS_DIR, SEQUENCE_LENGTH, SHOW_DEBUG_WINDOW, SIGN_MODEL)
from landmarks import LandmarkExtractor, draw_landmarks, extract_keypoints
from patient_link import ROOM_PATTERN, PatientLink


IDLE_SIGN = "Idle"
HEARTBEAT_SECONDS = 5      # how often the dashboard is told the system is running
SETTINGS_CHECK_SECONDS = 1 # how often the setup screen's room choice is checked
OUT_OF_VIEW_SECONDS = 2    # patient not visible this long
ALREADY_SECONDS = 5        # how long "Already sent: waiting for nurse" stays up
RECOGNISING_FRAMES = 3     # frames of the same sign before "Recognising…" shows
IN_VIEW_MIN_FRAMES = 20    # of the last 30 frames, how many must show the patient properly
SHOULDER_VISIBILITY = 0.5  # both shoulders must be at least this visible to count as "in view"
PRINT_PROBABILITIES = False  # testing: print the percentages in the terminal twice a second
BAR_COLORS = [(160, 160, 160), (16, 117, 245), (117, 245, 16), (245, 117, 16),
              (200, 50, 200), (50, 200, 200), (200, 200, 50), (100, 100, 255)]



#True if the patient's body is properly in the frame: a body is found and both shoulders are visible.
def body_in_view(pose):
    if not pose.pose_landmarks:
        return False
    lm = pose.pose_landmarks[0]
    for p in (lm[0], lm[11], lm[12]):          # nose (head) and both shoulders
        # inside the picture, not guessed beyond its edge (small margin)
        if not (0.02 <= p.x <= 0.98 and 0.02 <= p.y <= 0.98):
            return False
    return min(lm[11].visibility or 0.0, lm[12].visibility or 0.0) >= SHOULDER_VISIBILITY



# Decides when a prediction is stable enough to count as a real sign
class Confirmer:


    def __init__(self):
        self.candidate = None
        self.streak = 0
        self.last_alert = {}
        self.holding = None      # sign just sent and still being held


    # Returns the sign to alert on, or None
    def update(self, sign, confidence):
        if sign == IDLE_SIGN or confidence < CONFIDENCE_THRESHOLD:
            self.candidate, self.streak, self.holding = None, 0, None
            return None


        if sign == self.holding:
            return None
        self.holding = None


        if sign == self.candidate:
            self.streak += 1
        else:
            self.candidate, self.streak = sign, 1


        if self.streak >= CONFIRM_FRAMES:
            self.streak = 0
            now = time.time()
            if now - self.last_alert.get(sign, 0) >= ALERT_COOLDOWN:
                self.last_alert[sign] = now
                self.candidate, self.holding = None, sign
                return sign
        return None




# What the bedside setup screen saved
def read_settings():
    try:
        data = json.loads(BEDSIDE_SETTINGS.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

# The room chosen on the bedside setup screen, or None
def read_settings_room():
    room = str(read_settings().get("room", "")).strip().upper()
    return room if ROOM_PATTERN.match(room) else None

# The camera is only on after staff press Start on the bedside setup screen
def camera_wanted():
    return bool(read_settings_room()) and read_settings().get("camera", True) is True



# Keeps the room in step with the setup screen and tells the patient screen what the camera is doing
class Bedside:


    def __init__(self, link):
        self.link = link
        self.room = None
        self._settings_mtime = None
        self._published = None
        self._last_board_try = 0.0


    def sync_room(self, force=False):
        try:
            mtime = BEDSIDE_SETTINGS.stat().st_mtime
        except OSError:
            mtime = None
        if force or mtime != self._settings_mtime:
            self._settings_mtime = mtime
            # The room always comes from the bedside setup screen (staff choose it there)
            room = read_settings_room() or self.room
            if room and room != self.room:
                self.room = room
                db.ensure_room(room)
                self._published = None
                print(f"Room: {room}")

        # The board must use the same room, so the nurse station LCD matches the screens
        if self.room and self.link.ser and self.link.room != self.room and time.time() - self._last_board_try > 5:
            self._last_board_try = time.time()
            if self.link.set_room(self.room):
                print(f"Patient unit set to room {self.room}")
            else:
                print(f"Could not set the patient unit to room {self.room} (it says {self.link.room}) - will retry")


    def publish(self, state, message=None):
        if (state, message) != self._published:
            self._published = (state, message)
            db.set_bedside_state(self.room, state, message)




# Drawing (debug window only)
def draw_probabilities(frame, labels, probs):
    for i, (label, p) in enumerate(zip(labels, probs)):
        y = 60 + i * 35
        color = BAR_COLORS[i % len(BAR_COLORS)]
        cv2.rectangle(frame, (0, y), (int(p * 200), y + 28), color, -1)
        cv2.putText(frame, f"{label} {p:.0%}", (5, y + 21),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)




def draw_status(frame, text, color):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, 0), (w, 45), color, -1)
    cv2.putText(frame, text, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)




def main():
    labels_file = MODELS_DIR / "labels.json"
    if not SIGN_MODEL.exists() or not labels_file.exists():
        raise SystemExit("No trained model found. Train one first:  python src/train.py")


    labels = json.loads(labels_file.read_text())


    # Database
    db.init_databases()
    session = db.start_session("live detection") if EVALUATION_MODE else None
    prediction_log = db.PredictionLogger(session) if session else None
    if session:
        print(f"EVALUATION MODE: logging to evaluation.db (session {session})")
    message_text = {}   # request_id -> message, for the evaluation log


    def on_delivery(request_id, delivered, delivery_ms):
        db.set_delivered(request_id, delivered)
        db.set_status("nurse_station", "online" if delivered else "offline")
        if session:
            db.log_delivery(session, request_id, message_text.get(request_id, ""), delivered, delivery_ms)


    def on_ack(request_id):
        if db.acknowledge(request_id):
            print(f"        message #{request_id} marked as seen by nurse")


    station = {"reachable": None, "resend_all": False}


    def on_station(reachable):
        db.set_status("nurse_station", "online" if reachable else "offline")
        if reachable and station["reachable"] is not True:
            station["resend_all"] = True
        station["reachable"] = reachable


    def resend(rows, why):
        for request_id, message in rows:
            print(f"        re-sending #{request_id} {message} ({why})")
            message_text[request_id] = message
            link.send(request_id, message)


    print(f"Signs: {', '.join(labels)}")
    print("Looking for the patient unit...")
    link = PatientLink(on_delivery=on_delivery, on_ack=on_ack, on_station=on_station)
    if link.connect():
        print(f"Patient unit connected on {link.port} (board room {link.room})")
    else:
        print("Patient unit NOT found - messages will be saved but marked 'not delivered'.")
    bedside = Bedside(link)
    bedside.sync_room(force=True)

    # Patient unit + nurse station status for the dashboard. Runs on its own from launch to exit,
    # whether the camera is on or off (and while the sign model is still loading).
    hardware_stop = threading.Event()

    def check_hardware():
        db.set_status("patient_unit", "online" if link.ser else "offline")
        if link.ser:
            if bedside.room:
                if station["resend_all"]:
                    station["resend_all"] = False
                    resend(db.waiting_requests(bedside.room), "nurse station reachable")
                elif station["reachable"]:
                    resend(db.waiting_requests(bedside.room, only_undelivered=True), "not delivered yet")
            link.check_station()
        else:
            station["reachable"] = None   # unknown until the patient unit is back
            link.reconnect_async()        # unplugged? keep looking for it

    def hardware_loop():
        while not hardware_stop.is_set():
            try:
                check_hardware()
            except Exception as e:      # never let a status check stop the bedside unit
                print(f"[status] {e}")
            hardware_stop.wait(HEARTBEAT_SECONDS)

    db.set_status("detector", "offline")    # not watching until the camera is on
    hardware = threading.Thread(target=hardware_loop, daemon=True)
    hardware.start()

    print("Loading the sign model...")
    import tensorflow as tf
    from tensorflow import keras
    model = keras.models.load_model(SIGN_MODEL)

    @tf.function(input_signature=[tf.TensorSpec((1, SEQUENCE_LENGTH, None), tf.float32)])
    def predict(x):
        return model(x, training=False)


    stream = CameraStream(CAMERA_STREAM_PORT)
    if stream.start():
        print(f"Camera stream for the patient screen: http://127.0.0.1:{CAMERA_STREAM_PORT}/camera.mjpg")


    window = deque(maxlen=SEQUENCE_LENGTH)
    in_view = deque(maxlen=SEQUENCE_LENGTH)   
    confirmer = Confirmer()
    last_alert, last_alert_time = None, 0.0
    last_body_seen = time.time()
    already_until, already_message = 0.0, None
    last_heartbeat, last_settings_check = 0.0, 0.0
    last_print = 0.0


    cap = None
    print("Running. Press Ctrl+C to stop.")
    try:
        with LandmarkExtractor() as extractor:
            while True:
                # Camera OFF until staff press Start on the bedside setup screen (also during Change Room)
                if not camera_wanted():
                    if cap is not None:
                        cap.release()
                        cap = None
                        stream.update(None)
                        window.clear()
                        in_view.clear()
                        confirmer = Confirmer()
                        db.set_status("detector", "offline")
                        if SHOW_DEBUG_WINDOW:
                            cv2.destroyAllWindows()   # close the percentage window with the camera, so it doesn't hang
                            cv2.waitKey(1)
                    print("Camera off - waiting for Start on the bedside setup screen.")
                    stopping = False
                    while not camera_wanted():
                        if STOP_FILE.exists():
                            stopping = True
                            break
                        if time.time() - last_heartbeat >= HEARTBEAT_SECONDS:
                            last_heartbeat = time.time()
                            db.set_status("detector", "offline")   # camera off: not watching
                            bedside.sync_room()
                        time.sleep(0.5)
                    if stopping:
                        print("Stop requested.")
                        break

                if cap is None:
                    bedside.sync_room(force=True)
                    bedside.publish("watching")
                    cap = cv2.VideoCapture(CAMERA_INDEX)
                    if not cap.isOpened():
                        print(f"Camera {CAMERA_INDEX} could not be opened. Is another program using it?")
                        break
                    print(f"Camera on - watching room {bedside.room}.")
                    last_body_seen, last_heartbeat = time.time(), 0.0

                ok, frame = cap.read()
                if not ok:
                    print("The camera stopped sending images.")
                    break
                frame = cv2.flip(frame, 1)
                stream.update(frame)
                view = frame.copy() if SHOW_DEBUG_WINDOW else None


                t0 = time.perf_counter()
                pose, hands = extractor.process(frame)
                landmark_ms = (time.perf_counter() - t0) * 1000
                window.append(extract_keypoints(pose, hands))
                in_view.append(body_in_view(pose))
                if in_view[-1]:
                    last_body_seen = time.time()   # otherwise the screen shows "Keep your hands in view"
                if view is not None:
                    draw_landmarks(view, pose, hands)


                recent = list(in_view)[-CONFIRM_FRAMES:]
                out_of_view = sum(in_view) < IN_VIEW_MIN_FRAMES or not all(recent)
                if len(window) == SEQUENCE_LENGTH and out_of_view:
                    # Patient not properly in view: never send a message - treat it as Idle without asking the model.
                    confirmer.update(IDLE_SIGN, 1.0)   # also drops any half-recognised sign
                    if PRINT_PROBABILITIES and time.time() - last_print >= 0.5:
                        last_print = time.time()
                        print("  (not in view - nothing can be sent)")
                elif len(window) == SEQUENCE_LENGTH:
                    x = np.expand_dims(np.array(window, dtype=np.float32), axis=0)
                    t1 = time.perf_counter()
                    probs = predict(x).numpy()[0]
                    inference_ms = (time.perf_counter() - t1) * 1000
                    best = int(np.argmax(probs))
                    sign, confidence = labels[best], float(probs[best])
                    if prediction_log:
                        prediction_log.log(sign, confidence, landmark_ms, inference_ms)
                    if view is not None:
                        draw_probabilities(view, labels, probs)
                    if PRINT_PROBABILITIES and time.time() - last_print >= 0.5:
                        last_print = time.time()
                        print("  " + "  ".join(f"{l} {p:4.0%}" for l, p in zip(labels, probs))
                              + f"   -> {sign}")


                    alert = confirmer.update(sign, confidence)
                    if alert:
                        request_id = db.add_request(bedside.room, alert)
                        stamp = time.strftime('%H:%M:%S')
                        if request_id is None:
                            print(f"[ALERT] {stamp}  {alert}  (already waiting for a nurse - reminding the nurse station)")
                            already_until, already_message = time.time() + ALREADY_SECONDS, alert
                            # Send the waiting one again: if the station lost it, it gets it back;
                            # if not, the station just beeps again as a reminder.
                            waiting_id = db.waiting_request(bedside.room, alert)
                            if waiting_id:
                                message_text[waiting_id] = alert
                                link.send(waiting_id, alert)
                        else:
                            print(f"[ALERT] {stamp}  {alert}  (room {bedside.room}, message #{request_id})")
                            message_text[request_id] = alert
                            if not link.send(request_id, alert):
                                db.set_delivered(request_id, False)
                        last_alert, last_alert_time = alert, time.time()


                # Tell the patient screen what the camera is doing
                now = time.time()
                if now < already_until:
                    bedside.publish("already", already_message)
                elif confirmer.candidate and confirmer.streak >= RECOGNISING_FRAMES:
                    bedside.publish("recognising", confirmer.candidate)
                elif now - last_body_seen > OUT_OF_VIEW_SECONDS:
                    bedside.publish("hands")
                else:
                    bedside.publish("watching")


                # Room changes from the setup screen, and the dashboard's status pills
                if now - last_settings_check >= SETTINGS_CHECK_SECONDS:
                    last_settings_check = now
                    bedside.sync_room()
                    if STOP_FILE.exists():     # start.py: the patient screen was closed
                        print("Stop requested - turning the camera off.")
                        break
                    if not camera_wanted():    # setup screen opened (Change Room): camera off
                        continue
                if now - last_heartbeat >= HEARTBEAT_SECONDS:
                    last_heartbeat = now
                    db.set_status("detector", "online")


                if view is not None:
                    if now - last_alert_time < 3:
                        draw_status(view, f"SENT: {last_alert}", (0, 160, 0))
                    elif len(window) < SEQUENCE_LENGTH:
                        draw_status(view, "Starting...", (100, 100, 100))
                    elif out_of_view:
                        draw_status(view, "NOT IN VIEW - nothing will be sent", (80, 80, 200))
                    elif confirmer.candidate:
                        draw_status(view, f"Detecting {confirmer.candidate}... "
                                          f"{confirmer.streak}/{CONFIRM_FRAMES}", (0, 140, 255))
                    else:
                        draw_status(view, f"Watching - room {bedside.room}", (0, 150, 0))
                    cv2.imshow("Sign detection - debug (press q to quit)", view)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        hardware_stop.set()
        hardware.join(timeout=2)
        link.close()
        if cap is not None:
            cap.release()
        stream.stop()
        if SHOW_DEBUG_WINDOW:
            cv2.destroyAllWindows()
        db.set_status("detector", "offline")
        db.set_status("patient_unit", "offline")
        if prediction_log:
            prediction_log.flush()
        if session:
            db.end_session(session)




if __name__ == "__main__":
    main()
