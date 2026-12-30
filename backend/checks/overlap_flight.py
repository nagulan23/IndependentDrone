"""Turning while the model judges: a full turn on the spot is flown twice over the phase 14 scene, once with the drone waiting for the
model after each photo (`AHEAD = 0`) and once as the runtime does it, and both must find the toy car (as Gazebo has it), the
second in less time and with no more doubles than the first.

`python -m checks.overlap_flight`, about 6 minutes. Needs the camera simulation with `phase14_objects.sh place`, linked to PX4, and Ollama
with the model. The first photo of each run is taken after the drone has aimed, so the two runs start alike.
"""
import asyncio
import math
import time

from agent import runtime as runtime_module
from agent.drone import DroneClient
from agent.model import LocalModel
from agent.runtime import Runtime
from contracts.agent import Point

WHAT = 'toy car'
# what the scene has, from the scene scripts (north, east): the toy car, the blue car, the red car, the van
THINGS = [(15, 5), (-7, 8), (5, -12), (28, 14)]
MUST = [(15, 5)]  # what the model has to find when asked for a 'toy car': the others are cars and a van, which it may or may not call that
NEAR_M = 3.0  # a find this near to one of them is that thing; a car is 4 m long and its middle moves a little with the side it is seen from
LEAST_GAIN = .15  # of the time of the sequential turn; one photo takes about 8 s to turn and stop and 10 s to judge


async def turn(runtime):
    began = time.monotonic()
    found = await runtime.look_around(WHAT)
    where = sorted((round(s.north), round(s.east)) for s in found)
    for photo in runtime.looks.values():
        print(f'      photo {photo.photo_id}: aimed {photo.heading:.1f} degrees, tilt {photo.tilt:.1f}, at {photo.position.north:.2f} N {photo.position.east:.2f} E')
    for s in found:
        print(f'      {s.id}: {s.north:.1f} N {s.east:.1f} E, {s.size_m:.1f} m across, cut off {s.cut_off}, seen in {len(runtime.sightings.seen[s.id])} photos')
    return time.monotonic() - began, where


def judged(found):
    """(what must be found and was not, the finds that are no more than a second find of one thing of the scene)"""
    missed = [t for t in MUST if not any(math.dist(t, f) <= NEAR_M for f in found)]
    doubles = len(found) - len({min(range(len(THINGS)), key=lambda i: math.dist(THINGS[i], f)) for f in found})
    return missed, doubles


async def fly():
    runtime = Runtime(DroneClient(), LocalModel(), tell=print)
    try:
        async with runtime.drone.in_touch():
            await runtime.take_off(6)
            runtime_module.AHEAD = 0
            slow, there = await turn(runtime)
            print(f'    one after the other: {slow:.0f} s, found {there}')
            runtime_module.AHEAD = 2
            runtime.sightings = type(runtime.sightings)()  # starts again, so that the second turn finds everything anew
            fast, here = await turn(runtime)
            print(f'    turning while it judges: {fast:.0f} s, found {here}')
            (missed_slow, doubles_slow), (missed_fast, doubles_fast) = judged(there), judged(here)
            print(f'    missed: {missed_slow} and {missed_fast}; doubles: {doubles_slow} and {doubles_fast}')
            assert not missed_slow and not missed_fast, 'the toy car was not found'
            assert doubles_fast <= doubles_slow, 'turning while it judges made more doubles'
            assert fast <= (1 - LEAST_GAIN) * slow, f'only {100 * (1 - fast / slow):.0f} % faster'
            print(f'    {100 * (1 - fast / slow):.0f} % faster')
    finally:
        await runtime.go_to(Point(north=0, east=0, up=5))
        await runtime.land()


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(fly(), 900))
    print('[overlap_flight] PASS')
