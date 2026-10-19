# Smart Sign Language Nurse Call System

A low-cost assistive prototype that lets deaf and hard-of-hearing patients call a nurse **using sign language**.
A camera recognises the patient's sign, and the request (e.g. *Water*, *Pain*) is sent wirelessly to a
nurse station that shows the room number and request type, sounds a buzzer, and waits for the nurse to acknowledge it.

---

## How it works

```
 ┌──────────────────────────── Patient side ────────────────────────────┐        ┌──────── Nurse station ────────┐
 │                                                                       │        │                               │
 │  Webcam ──► MediaPipe ──► LSTM model ──► detect.py ──USB──► ESP32  ───┼─ESP-NOW┼──► ESP32 ──► LCD 1602 (I2C)   │
 │            (hand + pose   (classifies     (confirms     (patient     │wireless│    (nurse      Buzzer           │
 │             landmarks)    the sign)       the sign)      unit)       │        │     station)   Acknowledge btn  │
 └───────────────────────────────────────────────────────────────────────┘        └───────────────────────────────┘
```

1. **MediaPipe** (Hand Landmarker + Pose Landmarker) extracts 258 landmark values per frame from the webcam.
2. An **LSTM network** classifies each 30-frame sequence into one of the trained signs.
   An **Idle** class (no sign) prevents false alarms during normal movement.
3. A sign is only accepted when the model is confident for several frames in a row.
4. The laptop sends the sign over **USB** to the **patient ESP32**, which adds the room number and
   sends it to the **nurse station ESP32** using **ESP-NOW** (direct radio link — no Wi-Fi router needed).
5. The nurse station **queues** requests (first-come, first-served), shows `ROOM 3: WATER`,
   beeps until a nurse presses the **acknowledge button**, then shows the next request.

## Signs

| Class | Purpose |
|---|---|
| Help | Patient needs assistance |
| Medicine | Patient needs medication |
| Pain | Patient is in pain |
| Water | Patient needs water |
| Idle | No sign (background class — never sends an alert) |

## Hardware

| Component | Qty |
|---|---|
| ESP32 DevKit V1 (ESP32-WROOM-32, CH340, 30-pin) | 2 |
| LCD 1602 with I2C backpack (PCF8574) | 1 |
| Active buzzer (SFM-20B, 3–24 V) | 1 |
| 12 mm tactile push button | 1 |
| 830-point breadboards, jumper wires (M-M, M-F) | — |
| USB Type-C data cables | 2 |
| Laptop with webcam | 1 |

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

The patient unit needs no wiring — it only connects to the laptop by USB.


## Setup

**Python side** (Python 3.13, Windows):

```bash
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python src/download_models.py
python src/landmarks.py          # test: camera + landmarks
```

**ESP32 side** (Arduino IDE 2 with *esp32 by Espressif Systems* board package):

1. Install the **LiquidCrystal I2C** library (by Frank de Brabander).
2. Upload `esp32/nurse_station/nurse_station.ino` to the nurse-station board.
3. Put the nurse station's MAC address in `esp32/patient_unit/patient_unit.ino`
   (`nurseMac[]`), set the room number (`ROOM`), and upload it to the patient board.
4. Close the Arduino Serial Monitor before running Python.

## Usage

```bash
python src/collect_data.py               # record training data (or --sign Water)
python src/train.py                      # train the model -> models/ and results/
python src/patient_link.py               # test the hardware link without the camera
python src/detect.py                     # run the full system
```

In `detect.py`: **Q / Esc** quit · **F** full screen on/off · **D** show model confidence.

## Results

| Metric | Value |
|---|---|
| Dataset | 300 sequences (60 per class × 5 classes), 30 frames each |
| Split | 70% train / 15% validation / 15% test |
| Test accuracy | 93.3% |

See `results/` for the confusion matrix and training curves.

## Tech stack

Python · TensorFlow / Keras · MediaPipe Tasks · OpenCV · scikit-learn · pyserial ·
ESP32 (Arduino / C++) · ESP-NOW · LiquidCrystal I2C

## Privacy

Only landmark coordinates are stored — no video or images are recorded.
Recorded training data (`data/`) is excluded from this repository.