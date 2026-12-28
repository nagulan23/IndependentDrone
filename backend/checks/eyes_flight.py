"""Flies the drone round the phase 14 scene and keeps every photo with its depth, place and the truth.

`python -m checks.eyes_flight [folder]` writes <id>.jpg, <id>.png, looks.json and truth.json (default
/tmp/phase14_photos). `checks.eyes` scores the model on such a folder.
"""
import asyncio
import json
import math
from pathlib import Path
import sys
import time

from agent.drone import DroneClient
from agent.eyes import Eyes
from contracts.agent import AimAt, Fly, Point

from .harness import api, need, NO_MODEL, on_vm, run_check, wait_for

FOLDER = Path('/tmp/phase14_photos')
# name: camera at (north, east, up), looking at (north, east, up). Flown in this order, in straight lines that stay clear.
VIEWS = {
    'garden south': ((14, -9, 4), (22, -6.5, .7)),
    'garden west': ((21, -16, 3.5), (22, -6.5, .7)),
    'dead palm east': ((22, -17, 6.5), (22, -24, 5.5)),
    'dead palm south': ((15, -24, 6), (22, -24, 5.5)),
    'front west': ((24, -5, 2.5), (31, -2.5, 1.3)),
    'front middle': ((21, 0, 3), (31, 0, 1.5)),
    'front east': ((24, 5, 2.5), (31, 2.5, 1.3)),
    'van west': ((24, 5.5, 3.5), (28, 14, 1)),
    'lawn south': ((9, 5, 5), (14.5, 6, 0)),
    'lawn above': ((13.5, 6.5, 8), None),  # the search height: straight down
    'lawn east': ((15, 12, 4), (14.5, 6.5, 0)),
    'van south': ((18, 14, 4), (28, 14, 1)),
    'ripe palm west': ((22, 19, 6.5), (22, 26, 5.5)),
    'ripe palm south': ((15, 26, 6), (22, 26, 5.5)),
}


def point(place):
    return Point(**dict(zip(('north', 'east', 'up'), place)))


async def fly_round(eyes, folder):
    looks = {}
    for name, (at, aim) in VIEWS.items():
        began = time.monotonic()
        tilt = -90 if aim is None else math.degrees(math.atan2(aim[2] - at[2], math.hypot(aim[0] - at[0], aim[1] - at[1])))
        await eyes.drone.fly(Fly(point=point(at), face=None if aim is None else point(aim)))
        await eyes.drone.aim(AimAt(tilt=tilt))
        photo = await eyes.look()
        (folder / f'{photo.id}.jpg').write_bytes(eyes.pictures[photo.id])
        (folder / f'{photo.id}.png').write_bytes(await eyes.drone.depth(photo.id))
        looks[name] = eyes.looks[photo.id].model_dump()
        p = photo.position
        print(f'    {name}: photo {photo.id} from {p.north:.1f} N {p.east:.1f} E {p.up:.1f} up, '
              f'heading {photo.heading:.0f}, tilt {photo.tilt:.0f}; {time.monotonic() - began:.0f} s')
    (folder / 'looks.json').write_text(json.dumps(looks, indent=1))


def fly(folder=FOLDER):
    """Needs the gateway linked to PX4 (harness.run_check)."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'truth.json').write_text(on_vm('./phase14_objects.sh truth'))
    api('POST', '/api/drone/takeoff', {'altitude': 5})
    time.sleep(1)
    wait_for('5 m', lambda t: t['relativeAltitudeMeters'] > 4.5 and t['flightMode'] == 'HOLD', 60)
    try:
        asyncio.run(fly_round(Eyes(DroneClient(), None), folder))
    finally:
        api('POST', '/api/drone/rtl')
    need(len(list(folder.glob('*.jpg'))) >= len(VIEWS), 'photos are missing')


if __name__ == '__main__':
    where = Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER
    run_check(lambda: fly(where), timeout=300, env=NO_MODEL)
