"""The drone service (CONTRACT.md, "Drone service"): take off, land, move, aim, photos, lidar and state for the Mac, over HTTP on port 8100.

It has no link to PX4. Every movement goes to the supervisor on this computer, which trims, refuses
or stops it. A movement's request is answered when it has ended. Every request counts as a sign of
life from the Mac, so while a movement runs the Mac asks for GET /state at least once a second.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request

PORT = 8100
SUPERVISOR = 'http://127.0.0.1:8101'
SKILL_TIMEOUT_S = 90.0
TILT_TIMEOUT_S = 6.0
STOP_TIMEOUT_S = 10.0
FIELDS = {'/take_off': {'up'}, '/land': set(), '/fly': {'point', 'face'}, '/move': {'forward', 'right', 'up'}, '/aim': {'heading', 'tilt'}, '/look': set()}


class Failed(Exception):
    """An answer that is not a success: (HTTP status, body)."""

    def __init__(self, status, body):
        super().__init__(body)
        self.status, self.body = status, body


def lost(reason):
    return Failed(409, {'error': 'Lost', 'reason': reason})


def number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Failed(400, {'error': f'{name} must be a number'})
    return float(value)


def place(value, name):
    if not isinstance(value, dict) or set(value) != {'north', 'east', 'up'}:
        raise Failed(400, {'error': f'{name} needs north, east and up'})
    return {k: number(v, f'{name}.{k}') for k, v in value.items()}


class DroneService:

    def __init__(self, supervisor=SUPERVISOR, poll=0.1, camera=None):
        self.supervisor = supervisor
        self.camera = camera  # a PhotoNode
        self.poll = poll

    def ask(self, method, path, body=None):
        request = urllib.request.Request(
            self.supervisor + path, method=method, data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise Failed(error.code, json.load(error)) from None
        except OSError:
            raise lost('the safety supervisor does not answer') from None

    def handle(self, method, path, body):
        """One request from the Mac; gives the answer (bytes for a picture) or raises Failed."""
        self.ask('POST', '/contact', {})
        if (method, path) == ('GET', '/state'):
            flight = self.flight()
            return {k: flight[k] for k in ('battery_percent', 'minutes_left', 'flying', 'position', 'limits')}
        if (method, path) == ('GET', '/scan'):
            scan = self.camera.scan() if self.camera else 'the drone service runs without a lidar'
            if isinstance(scan, str):
                raise lost(scan)
            return scan
        file = re.fullmatch(r'/photos/(\d+)(\.jpg|/depth\.png)', path)
        if method == 'GET' and file:
            data = self.camera and self.camera.store.get(*file.groups())
            if not data:
                raise Failed(404, {'error': 'no such photo; only the last ones are kept'})
            return data
        if method != 'POST' or path not in FIELDS:
            raise Failed(404, {'error': 'not found'})
        if not isinstance(body, dict) or set(body) - FIELDS[path]:
            raise Failed(400, {'error': f'{path} takes only {", ".join(sorted(FIELDS[path])) or "an empty body"}'})
        return {'/take_off': self.take_off, '/land': self.land, '/fly': self.fly, '/move': self.move, '/aim': self.aim, '/look': self.look}[path](body)

    def flight(self):
        flight = self.ask('GET', '/flight')
        if flight['position'] is None or flight['battery_percent'] is None:
            raise lost('PX4 gives no position or battery yet')
        return flight

    def take_off(self, body):
        return self.go('/take_off', up=number(body.get('up'), 'up'))

    def land(self, body):
        return self.go('/land')

    def fly(self, body):
        point = place(body.get('point'), 'point')
        face = None
        if body.get('face') is not None:
            to = place(body['face'], 'face')
            face = math.degrees(math.atan2(to['east'] - point['east'], to['north'] - point['north'])) % 360
        return self.go('/fly', point=point, face=face)

    def move(self, body):
        """Forward, right and up from here; the nose ends where it was."""
        forward, right, up = (number(body.get(k, 0), k) for k in ('forward', 'right', 'up'))
        flight = self.flight()
        here, turn = flight['position'], math.radians(flight['heading'])
        return self.go('/fly', point={'north': here['north'] + forward * math.cos(turn) - right * math.sin(turn),
                        'east': here['east'] + forward * math.sin(turn) + right * math.cos(turn),
                        'up': here['up'] + up}, face=flight['heading'])

    def aim(self, body):
        """The drone turns, the gimbal tilts. What is left out or null stays as it is."""
        heading, tilt = body.get('heading'), body.get('tilt')
        if heading is not None and not 0 <= number(heading, 'heading') < 360:
            raise Failed(400, {'error': 'heading must be from 0 to under 360'})
        if tilt is not None and not -90 <= number(tilt, 'tilt') <= 90:
            raise Failed(400, {'error': 'tilt must be from -90 to 90'})
        if tilt is not None:
            self.ask('POST', '/tilt', {'tilt': tilt})
        if heading is not None:
            self.go('/fly', point=self.flight()['position'], face=heading)
        end = time.monotonic() + TILT_TIMEOUT_S
        while tilt is not None:
            now = self.flight()['tilt']
            if now is not None and abs(now - tilt) < 3:
                break
            if time.monotonic() > end:
                raise lost(f'the camera did not reach {tilt:g} degrees')
            time.sleep(self.poll)
        return {}

    def look(self, body):
        photo = self.camera.take() if self.camera else 'the drone service runs without a camera'
        if isinstance(photo, str):
            raise lost(photo)
        return photo

    def go(self, path, **where):
        end = time.monotonic() + STOP_TIMEOUT_S
        while self.flight()['stopping'] and time.monotonic() < end:  # the supervisor refuses until it is done
            time.sleep(self.poll)
        id = self.ask('POST', path, where)['id']
        end = time.monotonic() + SKILL_TIMEOUT_S
        while time.monotonic() < end:
            flight = self.ask('GET', '/flight')
            target = flight['target']
            if target['id'] != id:
                raise lost('another target replaced this one')
            if target['state'] == 'arrived':
                return {}
            if target['state'] == 'failed' and not flight['stopping']:  # ready for the next command
                raise Failed(409, {'error': target['error'], 'reason': target['reason']})
            time.sleep(self.poll)
        here = self.flight()
        if path == '/fly':
            self.ask('POST', '/fly', {'point': here['position'], 'face': here['heading']})  # stay here
        raise lost(f'did not arrive in {SKILL_TIMEOUT_S:g} s')


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            try:
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                except ValueError:
                    raise Failed(400, {'error': 'the request is not valid JSON'}) from None
                status, reply = 200, service.handle(self.command, self.path, body)
            except Failed as failed:
                status, reply = failed.status, failed.body
            data, kind = json.dumps(reply).encode() if isinstance(reply, dict) else reply, 'application/json'
            if data is reply:
                kind = 'image/png' if self.path.endswith('.png') else 'image/jpeg'
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    return Handler


def main():
    import rclpy  # not needed by the tests
    from drone_companion.photo_node import PhotoNode
    rclpy.init()
    camera = PhotoNode()
    server = ThreadingHTTPServer(('0.0.0.0', PORT), make_handler(DroneService(camera=camera)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f'Drone service on port {PORT}', flush=True)
    rclpy.spin(camera)


if __name__ == '__main__':
    main()
