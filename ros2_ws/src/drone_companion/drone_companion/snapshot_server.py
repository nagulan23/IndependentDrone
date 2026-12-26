"""Serve a node's latest result and annotated frame over HTTP.

The Mac backend cannot see ROS 2 topics, so it reads results here:
GET /<name> (JSON, with age_ms) and GET /frame.jpg.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

import cv2


class SnapshotServer:

    def __init__(self, name, port, host='0.0.0.0'):
        self._lock = threading.Lock()
        self._result = None
        self._frame = None
        self._at = 0.0
        self._server = ThreadingHTTPServer((host, port), self._handler(f'/{name}'))
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def update(self, result, frame):
        with self._lock:
            self._result, self._frame, self._at = result, frame, time.monotonic()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def _snapshot(self):
        with self._lock:
            if self._result is None:
                return None, None
            age_ms = int((time.monotonic() - self._at) * 1000)
            return {**self._result, 'age_ms': age_ms}, self._frame

    def _handler(self, result_path):
        snapshot = self._snapshot

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                result, frame = snapshot()
                if self.path not in (result_path, '/frame.jpg'):
                    self.reply(404, 'application/json', b'{"error":"not found"}')
                elif result is None:
                    self.reply(503, 'application/json', b'{"error":"no camera frames yet"}')
                elif self.path == result_path:
                    self.reply(200, 'application/json', json.dumps(result).encode())
                else:
                    self.reply(200, 'image/jpeg', cv2.imencode('.jpg', frame)[1].tobytes())

            def reply(self, code, content_type, body):
                self.send_response(code)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        return Handler
