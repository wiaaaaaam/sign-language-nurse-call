"""
Shares the bedside camera image with the patient screen.

detect.py owns the camera, so it hands each frame to this small web server, and the
patient screen shows it from http://127.0.0.1:<port>/camera.mjpg (a standard MJPEG stream).
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

BOUNDARY = "frame"


class CameraStream:
    def __init__(self, port, fps=15, quality=75):
        self.port = port
        self.interval = 1.0 / fps
        self.quality = quality
        self._frame = None
        self._lock = threading.Lock()
        self._server = None

    def update(self, frame):
        """Called by detect.py with each new camera frame."""
        with self._lock:
            self._frame = frame

    def _jpeg(self):
        with self._lock:
            frame = self._frame
        if frame is None:
            return None
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        return buf.tobytes() if ok else None

    def start(self):
        stream = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.split("?")[0] != "/camera.mjpg":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while True:
                        jpeg = stream._jpeg()
                        if jpeg:
                            self.wfile.write(f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                                             f"Content-Length: {len(jpeg)}\r\n\r\n".encode())
                            self.wfile.write(jpeg)
                            self.wfile.write(b"\r\n")
                        time.sleep(stream.interval)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass   # the page was closed or reloaded

            def log_message(self, *args):
                pass       # keep the terminal quiet

        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError as e:
            print(f"Camera stream not started (port {self.port} busy?): {e}")
            return False
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
