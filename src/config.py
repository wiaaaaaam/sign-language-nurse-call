from pathlib import Path

# Paths
ROOT = Path(__file__).resolve().parent.parent   # the project folder
DATA_DIR = ROOT / "data"                         # recorded keypoints
MODELS_DIR = ROOT / "models"                     # MediaPipe + trained models

HAND_MODEL = MODELS_DIR / "hand_landmarker.task"
POSE_MODEL = MODELS_DIR / "pose_landmarker_lite.task"
SIGN_MODEL = MODELS_DIR / "sign_model.keras"

# Signs
# "Idle" = no sign
SIGNS = ["Idle", "Help", "Medicine", "Pain", "Water"]

# Recording
SEQUENCE_LENGTH = 30       # frames per recording
SEQUENCES_PER_SIGN = 60    # recordings per sign

# Camera
CAMERA_INDEX = 0

# Live detection
CONFIDENCE_THRESHOLD = 0.85
CONFIRM_FRAMES = 10
ALERT_COOLDOWN = 5 

# Patient unit
PATIENT_PORT = None