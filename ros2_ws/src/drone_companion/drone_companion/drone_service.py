"""The drone service (CONTRACT.md, "Drone service"): move, aim and state for the Mac, over HTTP on port 8100.

It has no link to PX4. Every movement goes to the supervisor on this computer, which trims, refuses
or stops it. A movement's request is answered when it has ended. Every request counts as a sign of
life from the Mac, so while a movement runs the Mac asks for GET /state at least once a second.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import time
import urllib.error
import urllib.request

PORT = 8100
SUPERVISOR = 'http://127.0.0.1:8101'
SKILL_TIMEOUT_S = 90.0
TILT_TIMEOUT_S = 6.0
STOP_TIMEOUT_S = 10.0
FIELDS = {'/fly': {'point', 'face'}, '/move': {'forward', 'right', 'up'}, '/aim': {'heading', 'tilt'}}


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

    def __init__(self, supervisor=SUPERVISOR, poll=0.1):
        self.supervisor = supervisor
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
        """One request from the Mac; gives the answer or raises Failed."""
        self.ask('POST', '/contact', {})
        if (method, path) == ('GET', '/state'):
            flight = self.flight()
            return {k: flight[k] for k in ('battery_percent', 'minutes_left', 'position', 'limits')}
        if method != 'POST' or path not in FIELDS:
            raise Failed(404, {'error': 'not found'})
        if not isinstance(body, dict) or set(body) - FIELDS[path]:
            raise Failed(400, {'error': f'{path} takes only {", ".join(sorted(FIELDS[path]))}'})
        return {'/fly': self.fly, '/move': self.move, '/aim': self.aim}[path](body)

    def flight(self):
        flight = self.ask('GET', '/flight')
        if flight['position'] is None or flight['battery_percent'] is None:
            raise lost('PX4 gives no position or battery yet')
        return flight

    def fly(self, body):
        point = place(body.get('point'), 'point')
        face = None
        if body.get('face') is not None:
            to = place(body['face'], 'face')
            face = math.degrees(math.atan2(to['east'] - point['east'], to['north'] - point['north'])) % 360
        return self.go(point, face)

    def move(self, body):
        """Forward, right and up from here; the nose ends where it was."""
        forward, right, up = (number(body.get(k, 0), k) for k in ('forward', 'right', 'up'))
        flight = self.flight()
        here, turn = flight['position'], math.radians(flight['heading'])
        return self.go({'north': here['north'] + forward * math.cos(turn) - right * math.sin(turn),
                        'east': here['east'] + forward * math.sin(turn) + right * math.cos(turn),
                        'up': here['up'] + up}, flight['heading'])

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
            self.go(self.flight()['position'], heading)
        end = time.monotonic() + TILT_TIMEOUT_S
        while tilt is not None:
            now = self.flight()['tilt']
            if now is not None and abs(now - tilt) < 3:
                break
            if time.monotonic() > end:
                raise lost(f'the camera did not reach {tilt:g} degrees')
            time.sleep(self.poll)
        return {}

    def go(self, point, face):
        end = time.monotonic() + STOP_TIMEOUT_S
        while self.flight()['stopping'] and time.monotonic() < end:  # the supervisor refuses until it is done
            time.sleep(self.poll)
        id = self.ask('POST', '/fly', {'point': point, 'face': face})['id']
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
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    return Handler


def main():
    print(f'Drone service on port {PORT}', flush=True)
    ThreadingHTTPServer(('0.0.0.0', PORT), make_handler(DroneService())).serve_forever()


if __name__ == '__main__':
    main()
