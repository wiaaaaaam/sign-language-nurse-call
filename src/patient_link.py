import re
import threading
import time

import serial
from serial.tools import list_ports

from config import PATIENT_PORT

BAUD = 115200
# USB chips used on ESP32 boards: CH340 (1A86), CP210x (10C4), Espressif native (303A)
ESP32_USB_VIDS = {0x1A86, 0x10C4, 0x303A}
MAX_TEXT = 31               # message text the board can carry
ROOM_PATTERN = re.compile(r"^[A-Za-z0-9]{1,7}$")

# Keeps the message on one line, in characters the LCD can show
def clean_text(text):
    text = "".join(c if 32 <= ord(c) < 127 else " " for c in str(text))
    return " ".join(text.split())[:MAX_TEXT]


class PatientLink:
    """USB link to the patient unit

    Callbacks (all optional), run on the reply-listener thread:
      on_delivery(request_id, delivered, delivery_ms)   message reached / didn't reach the nurse station
      on_ack(request_id)                                nurse pressed the acknowledge button
      on_station(reachable)                             answer to check_station()
    """

    def __init__(self, on_delivery=None, on_ack=None, on_station=None):
        self.ser = None
        self.port = None
        self.room = None                 # the room the board is using, read from the board
        self.on_delivery = on_delivery
        self.on_ack = on_ack
        self.on_station = on_station
        self._results = {}               # request_id -> (delivered: bool, time)
        self._sent_at = {}               # request_id -> when it was sent (for latency)
        self._room_reply = None
        self._room_event = threading.Event()
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._reconnecting = False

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
        """Asks the board 'PING' and waits for 'PONG <room>'.
        Returns (True, room) if it answered, (False, None) if not."""
        ser.reset_input_buffer()
        deadline = time.time() + 3
        next_ping = 0
        while time.time() < deadline:
            if time.time() >= next_ping:
                ser.write(b"PING\n")
                next_ping = time.time() + 0.5
            line = ser.readline().decode(errors="ignore").strip()
            if line == "PONG" or line.startswith("PONG "):
                return True, line[5:].strip() or None
        return False, None

    def connect(self, quiet=False):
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
                if not quiet:
                    print(f"  {port}: can't open ({e}). "
                          f"Is the Arduino Serial Monitor still open? Close it.")
                continue
            try:
                found, room = self._is_patient_unit(ser)
            except (OSError, serial.SerialException):
                found, room = False, None
            if found:
                self.ser, self.port, self.room = ser, port, room
                threading.Thread(target=self._read_replies, args=(ser,), daemon=True).start()
                return True
            ser.close()
        return False

    def reconnect_async(self):
        """Looks for the patient unit again in the background, so the camera never freezes while it searches."""
        if self.ser or self._reconnecting:
            return
        self._reconnecting = True

        def run():
            try:
                if self.connect(quiet=True):
                    print(f"[patient unit] reconnected on {self.port} (board room {self.room})")
            finally:
                self._reconnecting = False

        threading.Thread(target=run, daemon=True).start()

    def _lost(self, ser):
        """The board was unplugged: forget it and free the port so it can be opened again."""
        if self.ser is ser:
            self.ser = None
            print("[patient unit] disconnected - messages will not reach the nurse station")
        try:
            ser.close()
        except Exception:
            pass

    # Sending
    def _write(self, line):
        ser = self.ser
        if not ser:
            return False
        try:
            with self._write_lock:
                ser.write(f"{line}\n".encode())
            return True
        except (OSError, serial.SerialException):
            self._lost(ser)
            return False

    def send(self, request_id, text):
        """Sends one message to the nurse station. Returns False if the board isn't connected."""
        with self._lock:
            self._sent_at[request_id] = time.perf_counter()
        return self._write(f"MSG {request_id} {clean_text(text)}")

    def set_room(self, room, timeout=2.0):
        """Tells the board which room it is in. Returns True once the board confirms."""
        room = str(room).strip().upper()
        if not ROOM_PATTERN.match(room) or not self.ser:
            return False
        self._room_event.clear()
        if not self._write(f"ROOM {room}"):
            return False
        if self._room_event.wait(timeout) and self._room_reply == room:
            self.room = room
            return True
        return False

    def check_station(self):
        """Asks the board whether the nurse station is reachable; the answer arrives via on_station."""
        return self._write("CHECK")

    # Replies
    def _call(self, callback, *args):
        """Runs a callback without letting an error stop the reply listener."""
        if callback:
            try:
                callback(*args)
            except Exception as e:
                print(f"[patient unit] error handling reply: {e}")

    def _read_replies(self, ser):
        while self.ser is ser:
            try:
                line = ser.readline().decode(errors="ignore").strip()
            except (OSError, serial.SerialException, TypeError, AttributeError):
                self._lost(ser)
                return
            if not line:
                continue
            word, _, rest = line.partition(" ")

            if word in ("OK", "FAIL") and rest.isdigit():
                request_id, delivered = int(rest), word == "OK"
                with self._lock:
                    self._results[request_id] = (delivered, time.time())
                    sent = self._sent_at.pop(request_id, None)
                delivery_ms = (time.perf_counter() - sent) * 1000 if sent else None
                print(f"        #{request_id} {'delivered to nurse station' if delivered else 'NOT delivered - is the nurse station on?'}")
                self._call(self.on_delivery, request_id, delivered, delivery_ms)
            elif word == "ACK" and rest.isdigit():
                print(f"[nurse station] acknowledged #{rest}")
                self._call(self.on_ack, int(rest))
            elif word == "STATION":
                self._call(self.on_station, rest == "OK")
            elif line.startswith("ROOM OK "):
                self._room_reply = line[8:].strip()
                self._room_event.set()
            elif line == "ROOM ERROR":
                self._room_reply = None
                self._room_event.set()
            elif word not in ("PONG", "READY"):
                print(f"[patient unit] {line}")

    def result(self, request_id, since=0):
        """True = delivered, False = failed, None = no reply yet."""
        with self._lock:
            r = self._results.get(request_id)
        if r and r[1] >= since:
            return r[0]
        return None

    def close(self):
        ser, self.ser = self.ser, None
        if ser:
            ser.close()


# Test mode:  python src/patient_link.py [room]
if __name__ == "__main__":
    import sys

    link = PatientLink(on_ack=lambda rid: print(f"Got acknowledgement for message #{rid}!"),
                       on_station=lambda ok: print("Nurse station reachable" if ok else "Nurse station NOT reachable"))
    print("Looking for the patient unit...")
    if not link.connect():
        raise SystemExit("Patient unit not found. Check it's plugged in, running "
                         "patient_unit2.ino, and the Arduino Serial Monitor is closed.")
    print(f"Connected on {link.port} (room {link.room}).")
    if len(sys.argv) > 1:
        print(f"Setting room to {sys.argv[1]}:", "confirmed" if link.set_room(sys.argv[1]) else "FAILED")
    link.check_station()
    time.sleep(1)
    print("Sending a test 'Water' message as #9999...")
    sent_at = time.time()
    link.send(9999, "Water")
    while time.time() - sent_at < 3 and link.result(9999) is None:
        time.sleep(0.05)
    print({True: "Delivered!", False: "Not delivered.", None: "No reply."}[link.result(9999)])
    if link.result(9999):
        print("Press the button on the nurse station within 20 seconds...")
        time.sleep(20)
    link.close()