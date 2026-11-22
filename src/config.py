from pathlib import Path

# Paths
ROOT = Path(__file__).resolve().parent.parent   # the project folder
DATA_DIR = ROOT / "data"                         # recorded keypoints
MODELS_DIR = ROOT / "models"                     # MediaPipe + trained models

HAND_MODEL = MODELS_DIR / "hand_landmarker.task"
POSE_MODEL = MODELS_DIR / "pose_landmarker_lite.task"
SIGN_MODEL = MODELS_DIR / "sign_model.keras"

# Databases
DATABASE_DIR = ROOT / "database"
NURSECALL_DB = DATABASE_DIR / "nursecall.db"     # read by the dashboard and patient screen
EVALUATION_DB = DATABASE_DIR / "evaluation.db"   # testing data
BEDSIDE_SETTINGS = DATABASE_DIR / "bedside.json" # room number chosen on the bedside setup screen
STOP_FILE = DATABASE_DIR / "stop"                # created by start.py to stop detection cleanly

# Signs
# "Idle" = no sign
SIGNS = ["Idle", "Help", "Medicine", "Pain", "Water"]

# Recording
SEQUENCE_LENGTH = 30       # frames per recording
SEQUENCES_PER_SIGN = 90    # recordings per sign

# Camera
CAMERA_INDEX = 0
CAMERA_STREAM_PORT = 5001  # the patient screen shows the camera from http://127.0.0.1:5001/camera.mjpg

# Live detection
CONFIDENCE_THRESHOLD = 0.85
CONFIRM_FRAMES = 10
ALERT_COOLDOWN = 5

# Patient unit
PATIENT_PORT = None
DEFAULT_ROOM = "3"         # used only until a room is chosen on the setup screen

# Evaluation
EVALUATION_MODE = False
SHOW_DEBUG_WINDOW = False
