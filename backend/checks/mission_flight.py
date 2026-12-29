"""Two commands in one real flight, through the gateway as the dashboard gives them: find the red toy car; when the drone
stays there and asks whether to come back, "find the blue ball" instead; then "yes, come back". The model does all the
thinking and Gazebo's truth judges the places. Shows that phase 16 fits the real drone; a try-out, not the gate.

`python -m checks.mission_flight`. Needs the camera simulation with the phase 14 scene, linked to PX4. With `pick`, one command
instead: "find my red toy car" where there are two behind a wall 7 m high. The drone has to go round or over the wall, ask which one
with numbered pictures, and go to the one that is picked by its number. That also needs `phase17_truth.sh place mission` and `start`.
"""
import json
import math
import re
import sys
import time

from websockets.sync.client import connect

from .harness import api, BASE, need, on_vm, run_check

FIRST = 'Search the area from 11 to 19 m north and from 1 to 10 m east for a red toy car and tell me where it is.'
MINE = 'I left my red toy car on the lawn. Find it in the area from 11 to 20 m north and from 1 to 9 m east.'
SECOND_CAR = 17.5, 2.5  # of phase17_truth.py
SECOND = 'Now look for a blue ball in the area from 9 to 17 m north and from 4 to 13 m east.'


def place(note):
    """The north and east in "red toy car, 15 m north, 5 m west"."""
    n, ns, e, ew = re.search(r'([\d.]+) m (north|south).*?([\d.]+) m (east|west)', note).groups()
    return float(n) * (1 if ns == 'north' else -1), float(e) * (1 if ew == 'east' else -1)


def fly(request, orders, on_ask=lambda question: None):
    """One mission to its end. Each question is answered with the next of `orders`, or with what that makes of the question."""
    began, seen, mission, heights = time.monotonic(), 0, None, []
    with connect(BASE.replace('http', 'ws') + '/api/ws/telemetry', max_size=None) as page:
        id = api('POST', '/api/agent/mission', {'request': request})['id']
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
                    on_ask(message['data'])
                    need(orders, 'the drone asked one question more than expected')
                    order = orders.pop(0)
                    api('POST', '/api/agent/reply', {'id': id, 'text': order(message['data']) if callable(order) else order})
            need(not orders, f'it ended without asking; {len(orders)} still to say')
            need(min(heights) > 1, f'it was on the ground when it asked: {heights} m')
        finally:
            if api('GET', '/api/drone/telemetry')['relativeAltitudeMeters'] > 1:  # armed for a moment after landing, too
                print('    it ended in the air, so the check brings it home')
                api('POST', '/api/drone/rtl')
    print(f'    {mission["state"]} after {time.monotonic() - began:.0f} s: {mission["report"]}')
    return mission


def flight():
    truth = {o['label']: o for o in json.loads(on_vm('./phase14_objects.sh truth'))['objects']}
    mission = fly(FIRST, [SECOND, 'yes, come back'])
    for label in ('red toy car', 'blue ball'):
        places = [place(e['note']) for e in mission['events'] if e['kind'] == 'found' and label.split()[-1] in e['note']]
        off = min((math.hypot(n - truth[label]['north'], e - truth[label]['east']) for n, e in places), default=99)
        need(off < 1.2, f'the {label} was not found (nearest {off:.1f} m away)')  # 0.5 m, and the page's whole metres
        print(f'    the {label} was shown {off:.1f} m from where it is')


def pick():
    since = on_vm('./phase17_truth.sh here').split()[0]
    last = []

    def number(question):
        options = question['options']
        print(f'           options: {[(o["n"], o["label"]) for o in options]}')
        pictured = [o for o in options if o['image']]
        need(len(pictured) >= 2, f'it did not ask with numbered pictures: {question["question"]}')
        off, n = min((math.dist(place(o['label']), SECOND_CAR), o['n']) for o in pictured)
        need(off < 1.2, f'none of the pictures is of the second car (nearest {off:.1f} m away)')
        return str(n)

    def where(question):
        last[:] = [float(v) for v in on_vm('./phase17_truth.sh here').split()[1:]]
    fly(MINE, [number, 'yes, come back'], where)
    off = math.dist(last[:2], SECOND_CAR)
    print(f'    after the pick it stayed {off:.2f} m beside the middle of that car, {last[2]:.1f} m up')
    need(off < 1.5, 'the drone did not go to the car that was picked')
    away, thing, *_ = on_vm(f'./phase17_truth.sh nearest {since}').split()
    print(f'    never nearer than {away} m to anything ({thing})')
    need(float(away) >= 2, 'it came too close')


if __name__ == '__main__':
    run_check(pick if 'pick' in sys.argv else flight, timeout=900)
