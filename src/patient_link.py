import threading
import time

import serial
from serial.tools import list_ports

from config import PATIENT_PORT

BAUD = 115200
# USB chips used on ESP32 boards: CH340 (1A86), CP210x (10C4), Espressif native (303A)
ESP32_USB_VIDS = {0x1A86, 0x10C4, 0x303A}


class PatientLink:
    def __init__(self):
        self.ser = None
        self.port = None
        self._results = {}           # sign -> (delivered: bool, time)
        self._lock = threading.Lock()

    # Connecting
    def _open(self, port):
        ser = serial.Serial()
        ser.port = port
        ser.baudrate = BAUD
        ser.timeout = 0.1
        # Keep DTR/RTS released so opening the port doesn't reset the ESP32
        try:
            ser.dtr = False
            ser.rts = False
        except (OSError, serial.SerialException):
            pass
        ser.open()
        return ser

    def _is_patient_unit(self, ser):
        """Asks the board 'PING' and waits for 'PONG'."""
        ser.reset_input_buffer()
        deadline = time.time() + 3
        next_ping = 0
        while time.time() < deadline:
            if time.time() >= next_ping:
                ser.write(b"PING\n")
                next_ping = time.time() + 0.5
            line = ser.readline().decode(errors="ignore").strip()
            if line == "PONG":
                return True
        return False

    def connect(self):
        """Finds and opens the patient unit. Returns True if connected."""
        if PATIENT_PORT:
            candidates = [PATIENT_PORT]
        else:
            ports = list(list_ports.comports())
            esp = [p.device for p in ports if p.vid in ESP32_USB_VIDS]
            candidates = esp or [p.device for p in ports]

        for port in candidates:
            try:
                ser = self._open(port)
            except (OSError, serial.SerialException) as e:
                print(f"  {port}: can't open ({e}). "
                      f"Is the Arduino Serial Monitor still open? Close it.")
                continue
            if self._is_patient_unit(ser):
                self.ser, self.port = ser, port
                threading.Thread(target=self._read_replies, daemon=True).start()
                return True
            ser.close()
        return False

    # Sending & replies
    def send(self, sign):
        if not self.ser:
            return False
        try:
            self.ser.write(f"{sign}\n".encode())
            return True
        except (OSError, serial.SerialException):
            print("[patient unit] disconnected - alerts will only show on screen")
            self.ser = None
            return False

    def _read_replies(self):
        while self.ser:
            try:
                line = self.ser.readline().decode(errors="ignore").strip()
            except (OSError, serial.SerialException, TypeError, AttributeError):
                print("[patient unit] disconnected - alerts will only show on screen")
                self.ser = None
                return
            if not line:
                continue
            if line.startswith(("OK ", "FAIL ")):
                status, sign = line.split(" ", 1)
                delivered = status == "OK"
                with self._lock:
                    self._results[sign] = (delivered, time.time())
                print(f"        {'delivered to nurse station' if delivered else 'NOT delivered - is the nurse station on?'}")
            elif line != "PONG":
                print(f"[patient unit] {line}")

    def result(self, sign, since):
        """True = delivered, False = failed, None = no reply yet."""
        with self._lock:
            r = self._results.get(sign)
        if r and r[1] >= since:
            return r[0]
        return None

    def close(self):
        ser, self.ser = self.ser, None
        if ser:
            ser.close()


# Test mode
if __name__ == "__main__":
    link = PatientLink()
    print("Looking for the patient unit...")
    if not link.connect():
        raise SystemExit("Patient unit not found. Check it's plugged in, running "
                         "patient_unit.ino, and the Arduino Serial Monitor is closed.")
    print(f"Connected on {link.port}. Sending a test 'Water' alert...")
    sent_at = time.time()
    link.send("Water")
    while time.time() - sent_at < 3 and link.result("Water", sent_at) is None:
        time.sleep(0.05)
    print({True: "Delivered!", False: "Not delivered.", None: "No reply."}
          [link.result("Water", sent_at)])
    link.close()