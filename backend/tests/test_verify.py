"""Candidates of a search looked at again from several sides, in a made-up world of boxes."""
import asyncio
import contextlib
import math

from box_world import box, BoxWorld
from gateway.search import confirm_candidate
from gateway.verify import verify
import pytest


class World(BoxWorld):
    held = False

    @contextlib.asynccontextmanager
    async def in_touch(self):
        yield self

    async def hold(self):
        self.held = True


def candidate(id, north, east, verdict):
    return {'id': id, 'north_meters': north, 'east_meters': east, 'latitude': 47.0, 'longitude': 8.0, 'vision': {'verdict': verdict}}


async def yes(picture):
    assert picture.startswith(b'\xff\xd8')
    return {'verdict': 'likely'}


async def test_a_van_is_placed_by_all_its_sides():
    world = World(box(28, 14, 2, 5.2, 2.3), box(22, 5, 1, 1, 1), at=(0, 0, 8))
    before = [candidate(1, 28.5, 12.3, 'possible'), candidate(2, 22, 5, 'unlikely')]
    seen = []
    van, other = await verify(world, world.hold, yes, before, on_change=lambda now: seen.append(now[0]['views']))
    assert math.dist((van['north_meters'], van['east_meters']), (28, 14)) < .3 and van['size_m'] == pytest.approx(5.4, abs=.4)
    assert van['views'] == 3 and van['vision'] == {'verdict': 'likely'} and seen == [3]
    assert van['latitude'] == pytest.approx(47 - .5 / 111320, abs=3e-6) and van['longitude'] == pytest.approx(8 + 1.7 / 75922, abs=4e-6)
    assert other == before[1] and world.held and world.nearest > 2.5


async def test_what_is_not_there_or_not_seen_stays_as_the_sweep_saw_it():
    world = World(at=(0, 0, 8))
    before = [candidate(1, 20, 5, 'likely')]
    assert await verify(world, world.hold, yes, before) == before and world.held
    walled = World(box(20, 5, 14, 14, 25), at=(0, 0, 8))  # no place 8 m away from it can be reached
    assert await verify(walled, walled.hold, yes, before) == before


async def test_a_failing_model_leaves_the_first_opinion():
    async def broken(picture):
        return {'verdict': 'possible', 'error': 'model stopped'}
    world = World(box(20, 5, 2, 2, 2), at=(0, 0, 8))
    (c,) = await verify(world, world.hold, broken, [candidate(1, 20.5, 5.5, 'likely')])
    assert c['vision'] == {'verdict': 'likely'} and c['views'] == 3


async def test_an_interruption_sends_nothing_more():
    """Land pressed while the candidates are looked at: a hold after it would keep the drone in the air."""
    world = World(box(20, 5, 2, 2, 2), at=(0, 0, 8))
    asked = asyncio.Event()

    async def thinking(picture):
        asked.set()
        await asyncio.sleep(60)
    work = asyncio.create_task(verify(world, world.hold, thinking, [candidate(1, 20, 5, 'likely')]))
    await asked.wait()
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    assert not world.held


async def test_confirming_goes_to_the_place_that_was_looked_at_again():
    class Drone:
        async def fly_to(self, *args):
            self.flown = args
    drone = Drone()
    known = [{**candidate(3, 28, 14, 'likely'), 'latitude': 47.5}]
    await confirm_candidate(drone, None, 3, 5, known)
    assert drone.flown == (47.5, 8.0, 5)
