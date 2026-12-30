"""A search that reacts to what it finds: over the phase 14 scene (a toy car 15 m north and 5 m east, a blue car, a red car and a van),
`search` stops at a clear match, and a search for one particular thing asks and goes on when told to keep looking. Real drone and model, no gateway.

`python -m checks.react_flight`, about 8 minutes. Needs the camera simulation with `phase14_objects.sh place`, linked to PX4, and Ollama with the model.
Part 1: `search('toy car', 'first')` must end early at the toy car with views left, in under 60 % of the time of a whole turn (measured first).
Part 2: `search('toy car', 'mine')` with a user who says "Keep looking" at every find must visit every view, and report nothing it was told to leave.
"""
import asyncio
import math
import time

from agent.drone import DroneClient
from agent.model import LocalModel
from agent.runtime import Runtime
from contracts.agent import Point, Reply

WHAT = 'toy car'
TOY = (15.0, 5.0)  # north, east, from the scene script
MOST_OF_A_TURN = .6


async def fly():
    asked, failed = [], []

    async def ask(question, options, wait_s):
        asked.append(options[0])
        print(f'    asked: {question}')
        return Reply(choice='Keep looking')
    runtime = Runtime(DroneClient(), LocalModel(), tell=print, ask=ask)
    try:
        async with runtime.drone.in_touch():
            await runtime.take_off(6)
            began = time.monotonic()
            await runtime.look_around(WHAT)
            whole = time.monotonic() - began
            print(f'    a whole turn: {whole:.0f} s')
            runtime.sightings = type(runtime.sightings)()
            runtime.reacted, runtime.checked, runtime.refused = set(), set(), []
            began = time.monotonic()
            first = await runtime.search(WHAT, 'first')
            early = time.monotonic() - began
            print(f'    first: {first.stopped}, {len(first.things)} things, {first.left} views left, {early:.0f} s')
            for s in first.things:
                print(f'      {s.id}: {s.north:.1f} N {s.east:.1f} E, {s.size_m:.1f} m')
            if not (first.stopped == 'early' and first.left > 0):
                failed.append('it did not stop at a clear match')
            elif math.dist((first.things[0].north, first.things[0].east), TOY) >= 2.0:
                failed.append('what it stopped at is not the toy car')
            if early >= MOST_OF_A_TURN * whole:
                failed.append(f'stopping early took {early:.0f} s of a turn of {whole:.0f} s')
            for s in first.unsure:
                print(f'      unsure: {s.id}: {s.north:.1f} N {s.east:.1f} E, {s.size_m:.1f} m')
            runtime.sightings = type(runtime.sightings)()
            runtime.reacted, runtime.checked, runtime.refused = set(), set(), []
            mine = await runtime.search(WHAT, 'mine')
            print(f'    mine: {mine.stopped}, {len(mine.things)} things, {mine.left} views left, asked {len(asked)} times')
            if not asked:
                failed.append('it never asked')
            if not (mine.stopped == 'finished' and mine.left == 0):
                failed.append('it did not go on after "Keep looking"')
            if len({o.id for o in asked}) != len(asked):
                failed.append('it offered one thing twice')
            if {o.id for o in asked} & {s.id for s in mine.things}:
                failed.append('it reported what the user turned down')
            assert not failed, '; '.join(failed)
    finally:
        await runtime.go_to(Point(north=0, east=0, up=5))
        await runtime.land()


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(fly(), 1200))
    print('[react_flight] PASS')
