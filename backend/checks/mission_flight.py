"""Two commands in one real flight, through the gateway as the dashboard gives them: find the red toy car; when the drone
stays there and asks whether to come back, "find the blue ball" instead; then "yes, come back". The model does all the
thinking and Gazebo's truth judges the places. Shows that phase 16 fits the real drone; a try-out, not the gate.

`python -m checks.mission_flight`. Needs the camera simulation with the phase 14 scene, linked to PX4.
"""
import json
import math
import re
import time

from websockets.sync.client import connect

from .harness import api, BASE, need, on_vm, run_check

FIRST = 'Search the area from 11 to 19 m north and from 1 to 10 m east for a red toy car and tell me where it is.'
SECOND = 'Now look for a blue ball in the area from 9 to 17 m north and from 4 to 13 m east.'


def place(note):
    """The north and east in "red toy car, 15 m north, 5 m west"."""
    n, ns, e, ew = re.search(r'([\d.]+) m (north|south).*?([\d.]+) m (east|west)', note).groups()
    return float(n) * (1 if ns == 'north' else -1), float(e) * (1 if ew == 'east' else -1)


def flight():
    truth = {o['label']: o for o in json.loads(on_vm('./phase14_objects.sh truth'))['objects']}
    began, seen, mission = time.monotonic(), 0, None
    heights = []
    with connect(BASE.replace('http', 'ws') + '/api/ws/telemetry', max_size=None) as page:
        id = api('POST', '/api/agent/mission', {'request': FIRST})['id']
        orders = [SECOND, 'yes, come back']
        try:
            while not (mission and mission['ended_at']):
                message = json.loads(page.recv(timeout=60))
                if message['type'] == 'TELEMETRY_UPDATE':
                    continue
                if message['type'] == 'AGENT_UPDATE' and message['data']['id'] == id:
                    mission = message['data']
                    for event in mission['events'][seen:]:
                        print(f'    {time.monotonic() - began:4.0f} s  {event["kind"]}: {event["note"]}')
                    seen = len(mission['events'])
                if message['type'] == 'ASK':
                    height = api('GET', '/api/drone/telemetry')['relativeAltitudeMeters']
                    heights.append(height)
                    need(orders, 'the drone asked a third question')
                    api('POST', '/api/agent/reply', {'id': id, 'text': orders.pop(0)})
            need(not orders, f'it ended without asking; still to say: {orders}')
            need(min(heights) > 1, f'it was on the ground when it asked: {heights} m')
        finally:
            if api('GET', '/api/drone/telemetry')['relativeAltitudeMeters'] > 1:  # armed for a moment after landing, too
                print('    it ended in the air, so the check brings it home')
                api('POST', '/api/drone/rtl')
    print(f'    {mission["state"]} after {time.monotonic() - began:.0f} s: {mission["report"]}')
    for label in ('red toy car', 'blue ball'):
        places = [place(e['note']) for e in mission['events'] if e['kind'] == 'found' and label.split()[-1] in e['note']]
        off = min((math.hypot(n - truth[label]['north'], e - truth[label]['east']) for n, e in places), default=99)
        need(off < 1.2, f'the {label} was not found (nearest {off:.1f} m away)')  # 0.5 m, and the page's whole metres
        print(f'    the {label} was shown {off:.1f} m from where it is')


if __name__ == '__main__':
    run_check(flight, timeout=900)
