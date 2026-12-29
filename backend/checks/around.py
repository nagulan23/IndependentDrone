"""Flies round things for real, over the phase 14 scene with a wall and a roof (phase17_truth.sh), and compares with Gazebo's truth.

`python -m checks.around [part ...]`: wall, crown, behind, cut_off, overhang, lost. Without a name all of them, which is the
phase 17 gate: every planned view reached within 1 m, never within 2 m of anything, and `Lost` when the thing is gone.
Needs the camera simulation with the scene, linked to PX4, and Ollama with the model.
"""
import asyncio
import logging
import math
from pathlib import Path
import sys
import time

from agent.drone import DroneClient
from agent.model import LocalModel
from agent.runtime import Runtime
from contracts.agent import Lost, Point
import numpy as np

from .harness import need, NO_MODEL, on_vm, run_check

REACHED_M, KEPT_M = 1.0, 2.0
PALM, VAN, BALL = (22, 26), (28, 14), (13, 8.5)


def at(north, east, up):
    return Point(north=north, east=east, up=up)


async def truth(command='here'):
    return (await asyncio.to_thread(on_vm, f'./phase17_truth.sh {command}')).split()


class Flights:
    def __init__(self, drone, runtime):
        self.drone, self.runtime = drone, runtime

    def keep_map(self, name):
        space, file = self.runtime.pilot.space, f'/tmp/phase17_{name}.npz'
        if space:
            np.savez_compressed(file, low=space.low, filled=space.filled, empty=space.empty, shut=space.shut)
        return file

    async def reach(self, what, flight, place):
        began = time.monotonic()
        await flight
        _, *here = await truth()
        off = math.dist([float(v) for v in here], (place.north, place.east, place.up))
        print(f'    {what}: {off:.2f} m from the planned place after {time.monotonic() - began:.0f} s')
        need(off < REACHED_M, f'{what}: {off:.2f} m from the planned place')

    async def to(self, what, place, face=None):
        await self.reach(what, self.runtime.go_to(place, face), place)

    async def seen(self, what, near):
        found = await self.runtime.find(what)
        if not (near_it := [s for s in found if math.dist((s.north, s.east), near) < 3]):
            photo = Path('/tmp/phase17_not_found.jpg')
            photo.write_bytes(list(self.runtime.pictures.values())[-1])
            raise RuntimeError(f'the {what} was not found, only {[(s.north, s.east) for s in found]}; the photo is {photo}')
        found = near_it
        s = min(found, key=lambda s: math.dist((s.north, s.east), near))
        print(f'    {what}: at {s.north:.1f} N {s.east:.1f} E, {s.size_m:.1f} m, seen {"in part" if s.cut_off else "whole"}')
        return s

    async def wall(self):
        await self.to('round the wall and the tree', at(0, 23, 4))

    async def crown(self):
        await self.to('before the palm', at(12, 20, 5), at(*PALM, 5))
        palm = await self.seen('palm tree', PALM)
        views = await self.runtime.ring(palm, 3, [5.0], 4)
        for number, view in enumerate(views, 1):
            await self.to(f'view {number} of the crown', view.point, view.aim)
            look = await self.drone.look()
            turn = (math.degrees(math.atan2(PALM[1] - look.position.east, PALM[0] - look.position.north)) - look.heading + 180) % 360 - 180
            need(abs(turn) < 15, f'the crown is {turn:.0f} degrees beside the middle of view {number}')

    async def behind(self):
        await self.to('before the building', at(24, 2, 4))
        await self.to('behind the building', at(42, 0, 3), at(34, 0, 1.5))

    async def cut_off(self):
        await self.to('close to the van', at(22.8, 12.6, 2), at(*VAN, 1.2))
        before = await self.drone.look()
        van = await self.seen('white van', VAN)
        need(not van.cut_off and van.size_m > 4, 'the van was never seen whole')
        after = await self.drone.look()
        need(math.dist((before.position.north, before.position.east), (after.position.north, after.position.east)) < REACHED_M
             and abs((after.heading - before.heading + 180) % 360 - 180) < 8, 'the drone did not come back to where it looked from')

    async def overhang(self):
        await self.to('under the roof', at(4, -30, 3))
        await self.to('above the roof', at(4, -30, 13))

    async def lost(self):
        await self.to('in sight of the ball', at(0, 2, 6), at(*BALL, .2))
        ball = await self.seen('blue ball', BALL)
        start = (await self.drone.state()).position

        async def take_away():
            while True:
                here = (await self.drone.state()).position
                if math.dist((here.north, here.east), (start.north, start.east)) > 2:
                    return await truth('move ball 12 -6')
                await asyncio.sleep(.3)
        moving = asyncio.create_task(take_away())
        try:
            await self.runtime.view_from(ball, 3.4, 0, 2)
        except Lost as error:
            need(moving.done(), 'the ball was given up before it was moved')
            print(f'    Lost: {error}')
        else:
            raise RuntimeError('the ball was moved away, and nobody noticed')
        finally:
            moving.cancel()
            await asyncio.gather(moving, return_exceptions=True)


PARTS = [n for n in vars(Flights) if not n.startswith('_') and n not in ('reach', 'to', 'seen', 'keep_map')]


async def fly(parts):
    drone, failed = DroneClient(), []
    flights = Flights(drone, Runtime(drone, LocalModel()))
    async with drone.in_touch():
        while (await drone.state()).flying:  # from an earlier run, still coming down
            await asyncio.sleep(1)
        await flights.runtime.take_off(4)
        try:
            for name in parts:
                began, since = time.monotonic(), int((await truth())[0])
                print(f'  {name}')
                try:
                    await getattr(flights, name)()
                except Exception as error:
                    failed.append(f'{name}: {type(error).__name__}: {error}')
                    print(f'    FAILED {failed[-1]}; what the drone had seen is in {flights.keep_map(name)}')
                away, thing, *where, places = await truth(f'nearest {since}' + (' ball' if name == 'lost' else ''))
                print(f'    never nearer than {away} m to anything ({thing}, at {" ".join(where)}); {time.monotonic() - began:.0f} s')
                need(int(places) > 10, 'the truth was not recorded')
                if float(away) < KEPT_M:
                    failed.append(f'{name}: {away} m from the {thing}')
            await flights.runtime.go_to(at(0, 0, 6), at(0, 0, 0))
        finally:
            await drone.land() if (await drone.state()).flying else None
    need(not failed, '; '.join(failed))


if __name__ == '__main__':
    logging.basicConfig(format='    [%(name)s] %(message)s')
    for name in ('pilot', 'runtime'):
        logging.getLogger(name).setLevel(logging.INFO)
    wanted = sys.argv[1:] or PARTS
    need(set(wanted) <= set(PARTS), f'the parts are {", ".join(PARTS)}')
    run_check(lambda: asyncio.run(fly(wanted)), timeout=1200, env=NO_MODEL)
