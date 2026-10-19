import json
import time
from collections import deque


import cv2
import numpy as np
import tensorflow as tf
from tensorflow import keras


from config import (ALERT_COOLDOWN, CAMERA_INDEX, CONFIDENCE_THRESHOLD, CONFIRM_FRAMES,
                    MODELS_DIR, SEQUENCE_LENGTH, SIGN_MODEL)
from landmarks import LandmarkExtractor, draw_landmarks, extract_keypoints
from patient_link import PatientLink


IDLE_SIGN = "Idle"
BAR_COLORS = [(160, 160, 160), (16, 117, 245), (117, 245, 16), (245, 117, 16),
              (200, 50, 200), (50, 200, 200), (200, 200, 50), (100, 100, 255)]




class Confirmer:
    """Decides when a prediction is stable enough to count as a real sign."""


    def __init__(self):
        self.candidate = None
        self.streak = 0
        self.last_alert = {}


    def update(self, sign, confidence):
        """Returns the sign to alert on, or None."""
        if sign == IDLE_SIGN or confidence < CONFIDENCE_THRESHOLD:
            self.candidate, self.streak = None, 0
            return None


        if sign == self.candidate:
            self.streak += 1
        else:
            self.candidate, self.streak = sign, 1


        if self.streak >= CONFIRM_FRAMES:
            self.streak = 0
            now = time.time()
            if now - self.last_alert.get(sign, 0) >= ALERT_COOLDOWN:
                self.last_alert[sign] = now
                return sign
        return None




# Drawing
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


    model = keras.models.load_model(SIGN_MODEL)
    labels = json.loads(labels_file.read_text())


    # Compiling the prediction
    @tf.function(input_signature=[tf.TensorSpec((1, SEQUENCE_LENGTH, None), tf.float32)])
    def predict(x):
        return model(x, training=False)


    window = deque(maxlen=SEQUENCE_LENGTH)
    confirmer = Confirmer()
    last_alert, last_alert_time = None, 0.0


    print(f"Signs: {', '.join(labels)}")
    print("Looking for the patient unit...")
    link = PatientLink()
    if link.connect():
        print(f"Patient unit connected on {link.port}")
    else:
        print("Patient unit NOT found - alerts will only be shown on screen.")


    cap = cv2.VideoCapture(CAMERA_INDEX)
    with LandmarkExtractor() as extractor:
        while cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)


            pose, hands = extractor.process(frame)
            window.append(extract_keypoints(pose, hands))
            draw_landmarks(frame, pose, hands)


            if len(window) == SEQUENCE_LENGTH:
                x = np.expand_dims(np.array(window, dtype=np.float32), axis=0)
                probs = predict(x).numpy()[0]
                best = int(np.argmax(probs))
                sign, confidence = labels[best], float(probs[best])


                draw_probabilities(frame, labels, probs)


                alert = confirmer.update(sign, confidence)
                if alert:
                    print(f"[ALERT] {time.strftime('%H:%M:%S')}  {alert}")
                    last_alert, last_alert_time = alert, time.time()
                    link.send(alert)


            if time.time() - last_alert_time < 3:
                delivered = link.result(last_alert, last_alert_time)
                if not link.ser:
                    draw_status(frame, f"ALERT: {last_alert} (no patient unit)", (0, 0, 200))
                elif delivered is None:
                    draw_status(frame, f"SENDING: {last_alert}...", (0, 140, 255))
                elif delivered:
                    draw_status(frame, f"DELIVERED: {last_alert}", (0, 160, 0))
                else:
                    draw_status(frame, f"NOT DELIVERED: {last_alert}", (0, 0, 200))
            elif len(window) < SEQUENCE_LENGTH:
                draw_status(frame, "Starting...", (100, 100, 100))
            elif confirmer.candidate:
                draw_status(frame, f"Detecting {confirmer.candidate}... "
                                   f"{confirmer.streak}/{CONFIRM_FRAMES}", (0, 140, 255))
            else:
                draw_status(frame, "Watching", (0, 150, 0))


            cv2.imshow("Sign detection (press q to quit)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break


    link.close()
    cap.release()
    cv2.destroyAllWindows()




if __name__ == "__main__":
    main()

