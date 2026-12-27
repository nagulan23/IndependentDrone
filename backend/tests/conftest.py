from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from socketserver import TCPServer
import threading

import pytest


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)  # HTTPServer's own also looks up this Mac's name, which can take 30 s


@contextmanager
def http_server(answer):
    """Serve `answer(method, path, body)` -> (status, JSON or bytes) on a free port. Gives its address."""
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            sent = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            status, reply = answer(self.command, self.path, json.loads(sent) if sent else None)
            data = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = handle_any

        def log_message(self, *args):
            pass

    server = LocalServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}'
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def fake_ollama(monkeypatch):
    """`fake_ollama(reply)`: `reply(request)` gives the answer, or raises for an HTTP 404. Returns the requests seen."""
    with_servers = []

    def start(reply):
        seen = []

        def answer(method, path, body):
            seen.append(body)
            try:
                return 200, reply(body)
            except LookupError as error:
                return 404, {'error': error.args[0]}

        server = http_server(answer)
        with_servers.append(server)
        monkeypatch.setenv('OLLAMA_HOST', server.__enter__())
        return seen

    yield start
    for server in with_servers:
        server.__exit__(None, None, None)
