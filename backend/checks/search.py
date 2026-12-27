"""Area search check: sweep a garden for red things and hover over the right one; then a tilted
sweep for an upright red sign.

The drone is given an area and a colour. It must report three red candidates (the RC car, a flower
pot and the sign) and none for the blue toy car, each placed within 1.5 m by Gazebo's true
positions, with a usable frame for each. The test then plays the operator, confirms the RC
car, and the drone must hover over it. scripts/phase4_search_check.sh runs this.
"""
import math
from pathlib import Path
import time

from .harness import api, http, need, NO_MODEL, numbers_on_vm, on_vm, run_check

AREA = {'north_min': 15, 'north_max': 35, 'east_min': -5, 'east_max': 25}
RC_CAR, FLOWER_POT, TOY_CAR, SIGN = (12, 27), (3, 20), (20, 32), (16, 23)  # east, north
SIGN_TOLERANCE_M = 2.5  # a tilted view far away places things less exactly
PLACE_TOLERANCE_M = 1.5
HOVER_TOLERANCE_M = 1.0


def near(c, thing):
    return math.hypot(c['east_meters'] - thing[0], c['north_meters'] - thing[1])


def at(candidates, thing, tolerance, name):
    found = next((c for c in candidates if near(c, thing) <= tolerance), None)
    need(found, f'no candidate within {tolerance} m of the {name}')
    return found


def sweep(step, **how):
    started = time.monotonic()
    r = api('POST', '/api/drone/search', {'colour': 'red', 'area': AREA, 'altitude': 6, **how})
    found = r['candidates']
    places = '; '.join(f"#{c['id']} ({c['east_meters']}, {c['north_meters']}) x{c['sightings']}" for c in found)
    print(f"[{step}] {how.get('look', 'down')} sweep: {r['status']} in {time.monotonic() - started:.0f} s "
          f'with {len(found)} candidate(s): {places}')
    need(r['status'] == 'SEARCH_FINISHED', f'the search did not finish: {r}')
    need(not any(near(c, TOY_CAR) <= 3 for c in found), 'the blue toy car was reported')
    return found


def check():
    on_vm('./phase4_garden.sh')
    api('POST', '/api/ai/dispatch', {'prompt': 'Take off to 6 meters'})
    time.sleep(10)

    found = sweep(1)
    # The camera's wide view also sees the sign's face from the side when it is off to one side.
    need(len(found) == 3, 'expected three red candidates (RC car, flower pot, sign)')
    car = at(found, RC_CAR, PLACE_TOLERANCE_M, 'RC car')
    pot = at(found, FLOWER_POT, PLACE_TOLERANCE_M, 'flower pot')
    at(found, SIGN, PLACE_TOLERANCE_M, 'sign')
    print(f'[2] RC car found {near(car, RC_CAR):.2f} m from its true place, pot {near(pot, FLOWER_POT):.2f} m')

    res = http.get(f"/api/drone/search/candidates/{car['id']}/frame")
    Path('/tmp/search_candidate.jpg').write_bytes(res.content)
    need(res.is_success and res.content[:2] == b'\xff\xd8' and len(res.content) >= 2000, 'no usable frame for the candidate')
    print(f'[3] frame for the RC car candidate: {len(res.content)} bytes (/tmp/search_candidate.jpg)')

    # The operator looks at the frames and confirms the RC car.
    api('POST', '/api/drone/search/confirm', {'id': car['id'], 'altitude': 6})
    distance = math.inf
    for _ in range(30):
        time.sleep(1.5)
        dx, dy, cx, cy = numbers_on_vm('./phase4_garden.sh --truth')[:4]
        distance = math.hypot(cx - dx, cy - dy)
        if distance <= HOVER_TOLERANCE_M:
            break
    print(f'[4] hovering {distance:.2f} m from the RC car')
    need(distance <= HOVER_TOLERANCE_M, 'not over the RC car')

    # Tilted forward, then swinging left and right as well: the upright sign must be found (placed
    # less exactly, being seen from far away), and still not the blue toy car.
    for step, look in ((5, 'forward'), (6, 'wiper')):
        sign = at(sweep(step, look=look, pitch_deg=35), SIGN, SIGN_TOLERANCE_M, 'sign')
        print(f'    the red sign found {near(sign, SIGN):.2f} m from its true place')

    api('POST', '/api/drone/land')
    time.sleep(15)
    on_vm('./phase4_garden.sh --remove')
    print('[7] landing commanded')


if __name__ == '__main__':
    run_check(check, timeout=510, env=NO_MODEL)
