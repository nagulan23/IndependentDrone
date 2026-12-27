"""Phase 3 self-check: start the gateway, then drive PX4 through its HTTP and WebSocket API.

Needs PX4 running on drone-vm and linked to this Mac (scripts/phase3_check.sh does both).
"""
import json

from websockets.sync.client import connect

from .harness import api, need, PORT, run_check, wait_for

TAKEOFF_M = 5


def check():
    start = api('GET', '/api/drone/telemetry')
    print('[1] connected, telemetry:', json.dumps(start))
    need(start['latitude'] and start['longitude'], 'no GPS position in telemetry')

    with connect(f'ws://127.0.0.1:{PORT}', proxy=None) as ws:
        while (message := json.loads(ws.recv(timeout=5)))['type'] != 'TELEMETRY_UPDATE':
            pass
    print('[2] WebSocket telemetry ok, altitude', message['data']['relativeAltitudeMeters'])

    print('[3]', api('POST', '/api/drone/takeoff', {'altitude': TAKEOFF_M}))
    up = wait_for('climb', lambda t: t['relativeAltitudeMeters'] >= TAKEOFF_M - 0.5, 30)
    print(f"[4] altitude {up['relativeAltitudeMeters']:.2f} m, armed {up['isArmed']}, mode {up['flightMode']}")

    print('[5]', api('POST', '/api/drone/land'))
    down = wait_for('landing', lambda t: t['relativeAltitudeMeters'] < 0.3, 40)
    print(f"[6] landed, altitude {down['relativeAltitudeMeters']:.2f} m")


if __name__ == '__main__':
    run_check(check, timeout=100)
