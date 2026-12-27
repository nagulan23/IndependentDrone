"""Phase 5 check, with the real language and vision models: one typed command makes the drone
take off, sweep for a white van, and return the van ahead of a red car and a person.

scripts/phase5_search_check.sh runs this.
"""
import json
import math
from pathlib import Path
import time

from .harness import api, http, need, numbers_on_vm, run_check

COMMAND = ('Take off to 8 meters, then find the white van. '
           'Search the area from 15 to 35 m north and from 5 m west to 25 m east at 8 meters.')
PLACE_TOLERANCE_M = 2.0


def check():
    van_e, van_n, _, _, car_e, car_n = numbers_on_vm('./phase5_objects.sh --truth')[:6]

    def off(c, east, north):
        return math.hypot(c['east_meters'] - east, c['north_meters'] - north)

    def rank(candidates, east, north):
        return next((i for i, c in enumerate(candidates) if off(c, east, north) <= PLACE_TOLERANCE_M), None)

    started = time.monotonic()
    plan = api('POST', '/api/ai/dispatch', {'prompt': COMMAND})
    print(f"[1] {plan['message']} in {time.monotonic() - started:.0f} s: {json.dumps(plan['actions'])}")
    search = plan['results'][-1] if plan['results'] else {}
    need(search.get('status') == 'SEARCH_FINISHED', f'no finished search: {search}')
    found = search['candidates']
    for c in found:
        print(f"    #{c['id']} at {c['east_meters']} E {c['north_meters']} N: "
              f"{c['vision']['verdict']} (likelihood {c['vision']['likelihood']})")
    van, car = rank(found, van_e, van_n), rank(found, car_e, car_n)
    need(van is not None and car is not None, 'the van and the red car must both be candidates')
    need(van == 0, f'the van is ranked {van + 1}, not first')
    need(found[0]['vision']['verdict'] != 'unlikely', 'the van is first, but judged unlikely to be one')
    need(found[car]['vision']['verdict'] == 'unlikely', 'the red car is not ruled out')
    print(f'[2] the van is first, {off(found[0], van_e, van_n):.2f} m from its true place; the red car is number {car + 1}')
    picture = http.get(f"/api/drone/search/candidates/{found[0]['id']}/frame")
    need(picture.is_success, 'no frame for the van')
    Path('/tmp/ranked_van.jpg').write_bytes(picture.content)
    api('POST', '/api/drone/land')
    time.sleep(8)
    print('[3] landing commanded; the frame is in /tmp/ranked_van.jpg')


if __name__ == '__main__':
    run_check(check, timeout=420)
