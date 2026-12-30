"""Turning while the model judges: a full turn on the spot is flown twice over the phase 14 scene, once with the drone waiting for the
model after each photo (`AHEAD = 0`) and once as the runtime does it, and the two must find the same things, the second in less time.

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
LEAST_GAIN = .15  # of the time of the sequential turn; one photo takes about 8 s to turn and stop and 10 s to judge


async def turn(runtime):
    began = time.monotonic()
    found = await runtime.look_around(WHAT)
    return time.monotonic() - began, sorted((round(s.north), round(s.east)) for s in found)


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
            assert len(there) == len(here) and all(math.dist(a, b) <= 1 for a, b in zip(there, here)), 'the two turns found different things'
            assert fast <= (1 - LEAST_GAIN) * slow, f'only {100 * (1 - fast / slow):.0f} % faster'
            print(f'    {100 * (1 - fast / slow):.0f} % faster')
    finally:
        await runtime.go_to(Point(north=0, east=0, up=5))
        await runtime.land()


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(fly(), 900))
    print('[overlap_flight] PASS')
