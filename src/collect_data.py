import argparse
import time

import cv2
import numpy as np

from config import CAMERA_INDEX, DATA_DIR, SEQUENCE_LENGTH, SEQUENCES_PER_SIGN, SIGNS
from landmarks import LandmarkExtractor, draw_landmarks, extract_keypoints

WINDOW = "Data collection"
BREAK_SECONDS = 1.5          # pause between recordings to reset your hands
IDLE_SIGN = "Idle"           # hands are allowed to be missing only for this one

YELLOW, ORANGE, RED, GREEN = (0, 255, 255), (0, 165, 255), (0, 0, 255), (0, 200, 0)


class Quit(Exception):
    pass


def put(frame, text, line, color=YELLOW):
    cv2.putText(frame, text, (10, 30 * line), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)


def next_index(sign_dir):
    nums = [int(p.stem) for p in sign_dir.glob("*.npy") if p.stem.isdigit()]
    return max(nums) + 1 if nums else 0


def count_existing(sign_dir):
    return len(list(sign_dir.glob("*.npy")))


class Recorder:
    def __init__(self, cap, extractor):
        self.cap = cap
        self.extractor = extractor

    def frame(self):
        ok, frame = self.cap.read()
        if not ok:
            raise RuntimeError("Could not read from the camera.")
        frame = cv2.flip(frame, 1)
        pose, hands = self.extractor.process(frame)
        draw_landmarks(frame, pose, hands)
        return frame, pose, hands

    def show(self, frame):
        cv2.imshow(WINDOW, frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            raise Quit
        return key

    def wait_for_start(self, sign, have, target):
        """Returns True to start, False to skip this sign."""
        while True:
            frame, _, _ = self.frame()
            put(frame, f"Next sign: {sign}   ({have}/{target} recorded)", 1)
            put(frame, "SPACE = start   S = skip   Q = quit", 2)
            key = self.show(frame)
            if key == ord(" "):
                return True
            if key == ord("s"):
                return False

    def pause(self):
        while True:
            frame, _, _ = self.frame()
            put(frame, "PAUSED - press SPACE to continue", 1, ORANGE)
            if self.show(frame) == ord(" "):
                return

    def countdown(self, text, seconds=BREAK_SECONDS, color=ORANGE):
        end = time.time() + seconds
        while time.time() < end:
            frame, _, _ = self.frame()
            put(frame, text, 1, color)
            put(frame, "P = pause   Q = quit", 2, color)
            if self.show(frame) == ord("p"):
                self.pause()

    def record(self, title):
        """Records one sequence. Returns (keypoints, frames_without_hands, frames_without_body)."""
        frames, no_hands, no_body = [], 0, 0
        while len(frames) < SEQUENCE_LENGTH:
            frame, pose, hands = self.frame()
            frames.append(extract_keypoints(pose, hands))
            no_hands += not hands.hand_landmarks
            no_body += not pose.pose_landmarks
            put(frame, f"RECORDING {title}", 1, RED)
            put(frame, f"Frame {len(frames)}/{SEQUENCE_LENGTH}", 2, RED)
            self.show(frame)
        return np.array(frames, dtype=np.float32), no_hands, no_body


def collect_sign(rec, sign, count):
    sign_dir = DATA_DIR / sign
    sign_dir.mkdir(parents=True, exist_ok=True)
    have = count_existing(sign_dir)
    todo = count if count is not None else max(0, SEQUENCES_PER_SIGN - have)
    target = have + todo

    if todo == 0:
        print(f"{sign}: already has {have} recordings, nothing to do.")
        return
    if not rec.wait_for_start(sign, have, target):
        print(f"{sign}: skipped.")
        return

    done = 0
    while done < todo:
        number = have + done + 1
        rec.countdown(f"Get ready: {sign}   ({number}/{target})")
        seq, no_hands, no_body = rec.record(f"{sign}  {number}/{target}")

        half = SEQUENCE_LENGTH / 2
        if no_body > half:
            rec.countdown("Body not visible - discarded, try again", 2, RED)
            continue
        if sign != IDLE_SIGN and no_hands > half:
            rec.countdown("Hands not visible - discarded, try again", 2, RED)
            continue

        np.save(sign_dir / f"{next_index(sign_dir)}.npy", seq)
        done += 1

    rec.countdown(f"{sign} finished!", 1.5, GREEN)
    print(f"{sign}: recorded {done}, now has {have + done}.")


def main():
    parser = argparse.ArgumentParser(description="Record sign language training data.")
    parser.add_argument("--sign", choices=SIGNS, help="record only this sign")
    parser.add_argument("--count", type=int, help="record this many MORE sequences")
    args = parser.parse_args()

    signs = [args.sign] if args.sign else SIGNS
    cap = cv2.VideoCapture(CAMERA_INDEX)

    try:
        with LandmarkExtractor() as extractor:
            rec = Recorder(cap, extractor)
            for sign in signs:
                collect_sign(rec, sign, args.count)
    except Quit:
        print("Stopped. Everything recorded so far is saved.")
    finally:
        cap.release()
        cv2.destroyAllWindows()

    print("\nRecordings per sign:")
    for sign in SIGNS:
        sign_dir = DATA_DIR / sign
        print(f"  {sign:<10} {count_existing(sign_dir) if sign_dir.exists() else 0}")


if __name__ == "__main__":
    main()