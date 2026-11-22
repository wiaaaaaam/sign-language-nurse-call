# Smart Sign Language Nurse Call System

A low-cost assistive prototype that lets deaf and hard-of-hearing patients call a nurse **using sign language**.
A bedside camera recognises the patient's sign, and the request (e.g. *Water*, *Pain*) is sent wirelessly to a
nurse station that shows the room and request on an LCD, sounds a buzzer, and waits for a nurse to press the
acknowledge button. Nurses can also follow every request on a web dashboard, and the patient sees on screen
when their message has been seen.

---

## How it works

```
 ┌──────────────────────────── Bedside ─────────────────────────────┐        ┌──────── Nurse station ────────┐
 │                                                                    │        │                               │
 │  Camera ──► MediaPipe ──► LSTM model ──► detect.py ──USB──► ESP32 ─┼─ESP-NOW┼──► ESP32 ──► LCD 1602 (I2C)   │
 │            (hand + pose   (classifies    (confirms     (patient    │wireless│    (nurse      Buzzer           │
 │             landmarks)    the sign)      the sign)      unit)      │        │     station)   Acknowledge btn  │
 │                                              │                     │        └───────────────┬───────────────┘
 │                                         SQLite database            │                        │ acknowledgement
 │                                              │                     │◄───────────────────────┘
 │                              Patient screen  ·  Nurse dashboard    │
 └────────────────────────────────────────────────────────────────────┘
```

1. **MediaPipe** (Hand Landmarker + Pose Landmarker) extracts 258 landmark values per frame, measured
   relative to the shoulders so the patient's position doesn't matter.
2. An **LSTM network** classifies the last 30 frames into one of the trained signs.
   An **Idle** class (no sign) prevents false alarms during normal movement.
3. A sign is only sent when the model is at least 85% confident for 10 frames in a row.
4. The request is saved in **SQLite** and sent over **USB** to the **patient ESP32**, which adds the room
   number and sends it to the **nurse station ESP32** using **ESP-NOW** (direct radio link, no Wi-Fi router).
5. The nurse station **queues** requests (first come, first served), shows `ROOM 3: WATER` and beeps until
   a nurse presses the button. The acknowledgement goes back to the bedside and is recorded.
6. Two web apps read the database:
   - **Patient screen**: live camera view, the message's progress (recognised → sent → seen by nurse).
   - **Nurse dashboard**: live requests, system status and an activity log (sign-in required).

## Signs

| Class | Purpose |
|---|---|
| Help | Patient needs assistance |
| Medicine | Patient needs medication |
| Pain | Patient is in pain |
| Water | Patient needs water |
| Idle | No sign (background class, never sends a request) |

New signs can be added by recording and retraining. The database, screens and nurse station handle any text.

## Hardware

| Component | Qty |
|---|---|
| ESP32 DevKit V1 (ESP32-WROOM-32, CH340, 30-pin) | 2 |
| LCD 1602 with I2C backpack (PCF8574) | 1 |
| Active buzzer (SFM-20B, 3–24 V) | 1 |
| 12 mm tactile push button | 1 |
| 830-point breadboards, jumper wires (M-M, M-F) | — |
| USB Type-C data cables | 2 |
| Laptop with camera (a bedside tablet in deployment) | 1 |

### Nurse station wiring

| Part | Pin | ESP32 pin |
|---|---|---|
| LCD 1602 I2C | GND | GND |
| | VCC | VIN (5 V) |
| | SDA | D21 |
| | SCL | D22 |
| Buzzer | Red (+) | D25 |
| | Black (−) | GND |
| Push button | One leg | D26 |
| | Diagonal leg | GND |

The patient unit needs no wiring. It only connects to the laptop by USB.

## Setup

**Python side** (Python 3.13, Windows):

```bash
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python src/download_models.py
python dashboard/manage_staff.py add nurse01     # create a nurse account (asks for a name and password)
```

**ESP32 side** (Arduino IDE 2 with the *esp32 by Espressif Systems* board package):

1. Install the **LiquidCrystal I2C** library (by Frank de Brabander).
2. Upload `esp32/nurse_station2/nurse_station2.ino` to the nurse station board.
3. Put the nurse station's MAC address in `esp32/patient_unit2/patient_unit2.ino` (`nurseMac[]`)
   and upload it to the patient board. The room is set later from the bedside setup screen.
4. Close the Arduino Serial Monitor before running Python.

## Usage

Double-click **`Start Nurse Call.bat`** (or run `python start.py`). It starts sign detection and both web apps,
and opens:

- the **patient screen** (full screen): staff enter the room and their staff ID and password, then press **Start**
- the **nurse dashboard**: `http://localhost:5000/station`

Press **Ctrl+C** in the terminal to stop everything.

Other tools:

```bash
python src/collect_data.py --sign Water --count 30   # record training data
python src/train.py                                  # train the model -> models/ and results/
python src/patient_link.py 12                        # test the hardware link without the camera
python src/analyse_evaluation.py                     # timing results (when EVALUATION_MODE is on)
python dashboard/manage_staff.py list                # nurse accounts: add, list, password, disable, enable
```

More on the web apps (HTTPS, demo data, settings): [`dashboard/RUNNING.md`](dashboard/RUNNING.md).

## Tests

```bash
python -m pytest -q src/tests                 # recognition rules, landmarks, database
cd dashboard && python -m pytest -q tests     # web apps, sign-in and security
```

## Results

| Metric | Value |
|---|---|
| Dataset | 480 sequences (90 per sign, 120 Idle), 30 frames each |
| Split | 70% train / 15% validation / 15% test |
| Test accuracy | 97.2% (macro F1-score 97.2%) |
| Time per frame | 58.1 ms MediaPipe + 8.0 ms LSTM |
| ESP-NOW delivery | 10.8 ms |
| Sign to nurse station | 1.2 s on average |

See `results/` for the confusion matrix, classification report and training curves.

## Tech stack

Python · TensorFlow / Keras · MediaPipe Tasks · OpenCV · scikit-learn · Flask · SQLite · pyserial ·
ESP32 (Arduino / C++) · ESP-NOW · LiquidCrystal I2C

## Privacy and security

- Only landmark coordinates are used. No video or images are recorded or stored.
- The camera image is shown only on the bedside device and never leaves it.
- Nurse passwords are stored only as salted hashes; repeated wrong passwords lock sign-in for a minute.
- Recorded training data (`data/`) and the databases (`database/`) are excluded from this repository.
