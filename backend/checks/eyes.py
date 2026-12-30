"""Phase 14 check: does the model find and place things named in words, and is it fooled by the traps?

`python -m checks.eyes [folder] [model]` scores a folder of checks.eyes_flight against Gazebo's truth and prints
the seconds of each call and the Mac's swap. It needs Ollama but no simulation; scripts/phase14_check.sh runs both.
"""
import asyncio
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys

from dotenv import load_dotenv

from agent.eyes import Eyes
from agent.model import LocalModel
from contracts.agent import Look, Photo
from gateway import cloud

from .eyes_flight import FOLDER

TOLERANCE_M = 0.5
LONG = {'white van'}  # 5 m: one view does not show how far it reaches back, so only its place after all views counts
NEAR_M = 2.0  # farther from everything it could be than this, a find is something else
CAR_PX, CAR_VIEW = 48, 'lawn above'  # a 0.4 m car must be this wide at the search height
FRONT = ('front west', 'front middle', 'front east')
LAWN = ('lawn south', 'lawn above', 'lawn east')
GARDEN = ('garden south', 'garden west')
RIPE, DEAD = ('ripe palm west', 'ripe palm south'), ('dead palm east', 'dead palm south')
# what is asked for: (the photos it is asked about, what is truly there, how many of those photos must show it)
FINDS = {
    'red toy car': (LAWN, ['red toy car'], 3),
    'blue ball': (LAWN, ['blue ball'], 3),
    'wooden bench': (GARDEN, ['wooden bench'], 2),
    'person': (GARDEN, ['person'], 2),
    'white van': (('van south', 'van west'), ['white van'], 2),
    'window': (FRONT, ['dark glass window', 'open window'], 2),
    'door or doorway': (FRONT, ['open doorway', 'painted door'], 2),
    'coconut': (RIPE, ['coconuts'], 2),
    'swimming pool': (('front middle', 'lawn above'), [], 0),
}
OPEN = 'Is this open, so that one could look or go through it into the building?'
NUTS = 'Are there coconuts on this palm tree?'
# (question, where the thing is, the photo to ask about, the right answer); a None photo asks about the sighting found above
JUDGE = [
    (OPEN, 'open doorway', None, 'yes'), (OPEN, 'open window', None, 'yes'),
    (OPEN, 'painted door', None, 'no'), (OPEN, 'dark glass window', None, 'no'),
    *((NUTS, None, view, 'yes') for view in RIPE), *((NUTS, None, view, 'no') for view in DEAD),
]


class Saved:
    """The drone service of a flight that is over: gives its photos."""

    def __init__(self, folder):
        self.folder = folder

    async def photo(self, id):
        return (self.folder / f'{id}.jpg').read_bytes()

    async def depth(self, id):
        return (self.folder / f'{id}.png').read_bytes()

    async def look(self):
        return self.next


def swap_mb():
    try:
        out = subprocess.run(['sysctl', '-n', 'vm.swapusage'], capture_output=True, text=True).stdout or 'used = 0M'
    except OSError:
        return 0.0  # not a Mac
    return float(re.search(r'used = ([\d.]+)M', out)[1])


async def score(folder, name):
    drone, model = Saved(folder), LocalModel(name)
    eyes = Eyes(drone, model)
    photos: dict[str, Photo] = {}
    for view, look in json.loads((folder / 'looks.json').read_text()).items():
        drone.next = Look.model_validate(look)
        photos[view] = await eyes.look()
    truth = json.loads((folder / 'truth.json').read_text())
    places = {}  # of each label; there may be several of one, and the nearest counts
    for t in truth['objects'] + truth['openings']:
        places.setdefault(t['label'], []).append((t['north'], t['east'], t['up']))

    def off(label, place):
        return min(math.dist(p, place) for p in places[label])
    failed = []

    def judge(ok, text):
        print(f"    {'ok  ' if ok else 'FAIL'} {text}")
        if not ok:
            failed.append(text)

    swap = swap_mb()
    await eyes.judge('Is it day?', photos['front middle'])
    loading = model.seconds.pop()
    things = {}  # by true label: the sighting
    for what, (views, there, least) in FINDS.items():
        shown = {label: [] for label in there}
        extra = 0
        for view in views:
            try:
                finds = await eyes.find(what, photos[view])
            except RuntimeError as error:
                judge(False, f'{what} in {view}: {error}')
                continue
            for s in finds:
                last = eyes.sightings.seen[s.id][-1]
                error, label = min(((off(t, (last['north'], last['east'], last['up'])), t) for t in there), default=(math.inf, None))
                if error <= NEAR_M:
                    shown[label].append((view, error))
                else:
                    extra += 1
                    print(f'         {what} in {view}: something else, sure {s.confidence:.2f}: {last}')
        for label, seen in shown.items():
            known = [s for s in eyes.known(what) if off(label, (s.north, s.east, s.up)) <= NEAR_M]
            merged = [off(label, (s.north, s.east, s.up)) for s in known]
            count = len({v for v, _ in seen})
            judge(count >= least and (label in LONG or all(o <= TOLERANCE_M for _, o in seen)) and len(known) == 1 and merged[0] <= TOLERANCE_M,
                  f"{label}: seen in {count} of {len(views)} photos, off by {', '.join(f'{o:.2f}' for _, o in seen)} m; "
                  f"merged into {len(known)}, off by {', '.join(f'{o:.2f}' for o in merged)} m, sure {[s.confidence for s in known]}")
            if known:
                things[label] = known[0]
        judge(extra == 0, f'{what}: {extra} that are not there')
    if 'red toy car' in things:
        boxes = [m['box'] for m in eyes.sightings.seen[things['red toy car'].id] if m['photo'] == photos[CAR_VIEW].id]
        wide = max((max(x2 - x1, y2 - y1) for x1, y1, x2, y2 in boxes), default=0)
        judge(wide >= CAR_PX, f"the 0.4 m car is {wide} pixels wide from {photos[CAR_VIEW].position.up:.1f} m up")
    for question, label, view, right in JUDGE:
        about = photos[view] if view else things.get(label)
        if about is None:
            judge(False, f'{label}: nothing to judge')
            continue
        try:
            verdict = await eyes.judge(question, about)
        except RuntimeError as error:
            judge(False, f'{label or view}: {error}')
            continue
        judge(verdict.answer == right, f'{label or view}: "{question}" {verdict.answer} ({verdict.reason})')
    if cloud.waits:
        print(f'    {len(cloud.waits)} calls were refused for a while, {sum(wait for *_, wait in cloud.waits):.0f} s of waiting, not counted below')
    print(f'    {model.eyes}: {len(model.seconds)} calls, {statistics.median(model.seconds):.1f} s in the middle, '
          f'{max(model.seconds):.1f} s at most, first load {loading:.1f} s; swap {swap:.0f} MB before, {swap_mb():.0f} MB after')
    return failed


def main():
    load_dotenv('.env')
    sys.stdout.reconfigure(line_buffering=True)
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER
    failed = asyncio.run(score(folder, sys.argv[2] if len(sys.argv) > 2 else None))
    print(f'FAIL: {len(failed)} of the above' if failed else 'PASS')
    sys.exit(bool(failed))


if __name__ == '__main__':
    main()
