import time
import cv2
import mediapipe as mp
import numpy as np

from config import CAMERA_INDEX, HAND_MODEL, POSE_MODEL

BaseOptions = mp.tasks.BaseOptions
vision = mp.tasks.vision

NUM_POSE = 33
NUM_HAND = 21
NUM_FEATURES = NUM_POSE * 4 + NUM_HAND * 3 * 2   # 132 pose + 126 hands = 258

# Lines to draw between points
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),           # thumb
    (0, 5), (5, 6), (6, 7), (7, 8),           # index
    (5, 9), (9, 10), (10, 11), (11, 12),      # middle
    (9, 13), (13, 14), (14, 15), (15, 16),    # ring
    (13, 17), (17, 18), (18, 19), (19, 20),   # pinky
    (0, 17),
]
UPPER_BODY_CONNECTIONS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),   # shoulders + arms
    (11, 23), (12, 24), (23, 24),                       # torso
]

# Loads MediaPipe's hand and body models and runs them on each camera frame.
class LandmarkExtractor:

    def __init__(self):
        self.hands = vision.HandLandmarker.create_from_options(
            vision.HandLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=str(HAND_MODEL)),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=2,
                min_hand_detection_confidence=0.5,
                min_hand_presence_confidence=0.5,
                min_tracking_confidence=0.5,
            )
        )
        self.pose = vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=str(POSE_MODEL)),
                running_mode=vision.RunningMode.VIDEO,
                num_poses=1,
            )
        )
        self._last_ts = -1

    def _timestamp(self):
        ts = int(time.monotonic() * 1000)
        if ts <= self._last_ts:
            ts = self._last_ts + 1
        self._last_ts = ts
        return ts

    def process(self, frame_bgr):
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts = self._timestamp()
        return self.pose.detect_for_video(image, ts), self.hands.detect_for_video(image, ts)

    def close(self):
        self.hands.close()
        self.pose.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

# Turns MediaPipe's results for one frame into 258 numbers
def extract_keypoints(pose_result, hand_result):

    if not pose_result.pose_landmarks:
        return np.zeros(NUM_FEATURES, dtype=np.float32)

    pose = np.array(
        [[lm.x, lm.y, lm.z, lm.visibility or 0.0] for lm in pose_result.pose_landmarks[0]],
        dtype=np.float32,
    )
    left = np.zeros((NUM_HAND, 3), dtype=np.float32)
    right = np.zeros((NUM_HAND, 3), dtype=np.float32)

    for landmarks, handedness in zip(hand_result.hand_landmarks, hand_result.handedness):
        arr = np.array([[lm.x, lm.y, lm.z] for lm in landmarks], dtype=np.float32)
        if handedness[0].category_name == "Left":
            left = arr
        else:
            right = arr

    # Normalise x, y relative to the shoulders (points 11 and 12)
    center = (pose[11, :2] + pose[12, :2]) / 2
    scale = np.linalg.norm(pose[11, :2] - pose[12, :2]) or 1.0
    pose[:, :2] = (pose[:, :2] - center) / scale
    for hand in (left, right):
        if hand.any():
            hand[:, :2] = (hand[:, :2] - center) / scale

    return np.concatenate([pose.flatten(), left.flatten(), right.flatten()])

# Draws the detected body and hand points on the frame (for testing)
def draw_landmarks(frame, pose_result, hand_result):

    h, w = frame.shape[:2]

    def px(lm):
        return int(lm.x * w), int(lm.y * h)

    if pose_result.pose_landmarks:
        pts = pose_result.pose_landmarks[0]
        for a, b in UPPER_BODY_CONNECTIONS:
            cv2.line(frame, px(pts[a]), px(pts[b]), (255, 200, 0), 2)

    for landmarks in hand_result.hand_landmarks:
        for a, b in HAND_CONNECTIONS:
            cv2.line(frame, px(landmarks[a]), px(landmarks[b]), (0, 255, 0), 2)
        for lm in landmarks:
            cv2.circle(frame, px(lm), 3, (0, 0, 255), -1)


# Test mode
if __name__ == "__main__":
    cap = cv2.VideoCapture(CAMERA_INDEX)
    prev = time.time()

    with LandmarkExtractor() as extractor:
        while cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)   # mirror view, like a selfie camera

            pose_result, hand_result = extractor.process(frame)
            keypoints = extract_keypoints(pose_result, hand_result)
            draw_landmarks(frame, pose_result, hand_result)

            now = time.time()
            fps = 1 / (now - prev)
            prev = now
            info = (f"FPS: {fps:.0f}   Hands: {len(hand_result.hand_landmarks)}   "
                    f"Body: {'yes' if pose_result.pose_landmarks else 'no'}   "
                    f"Features: {keypoints.shape[0]}")
            cv2.putText(frame, info, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

            cv2.imshow("Landmark test (press q to quit)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    cap.release()
    cv2.destroyAllWindows()