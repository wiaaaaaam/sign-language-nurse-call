import urllib.request

from config import HAND_MODEL, MODELS_DIR, POSE_MODEL

URLS = {
    HAND_MODEL: "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                "hand_landmarker/float16/latest/hand_landmarker.task",
    POSE_MODEL: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
                "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
}

MODELS_DIR.mkdir(exist_ok=True)

for path, url in URLS.items():
    if path.exists():
        print(f"Already have {path.name}, skipping.")
        continue
    print(f"Downloading {path.name} ...")
    urllib.request.urlretrieve(url, path)
    print(f"  saved to {path}")

print("Done.")