"""Views of a thing, in a made-up world of boxes: from the side asked for, whole, and not where it no longer is."""
import math

from agent.runtime import Runtime
from agent.views import around
from box_world import box, BoxModel, BoxWorld
from agent.sandbox import Sandbox
from contracts.agent import AimAt, Lost, Point
from contracts.fakes import FakeSkills
import pytest

@pytest.fixture
async def sandbox():
    async with Sandbox() as box_:
        yield box_


CAR = box(20, 0, 1.5, 2.5, 1.2)


def flying(*boxes, wanted, at=(0, 0, 6), tilt=-15):
    drone = BoxWorld(*boxes, at=at)
    drone.heading, drone.tilt = 0.0, tilt
    return drone, Runtime(drone, BoxModel(drone, *wanted))


async def test_a_view_from_behind_leads_round_the_thing():
    drone, runtime = flying(CAR, box(26, 0, .3, 9, 9), wanted=[CAR])
    car, = await runtime.find('car')
    await runtime.view_from(car, 4, 90, 1)
    spot = around(car, 4.7, 90, 1)
    assert math.dist((drone.position.north, drone.position.east), (spot.north, spot.east)) < 1.2 and drone.nearest > 2.3


async def test_a_thing_that_moved_away_is_lost():
    drone, runtime = flying(CAR, wanted=[CAR])
    car, = await runtime.find('car')

    def gone(place):
        if place[0] > 5:
            drone.boxes.clear()
            runtime.model.wanted.clear()
    drone.on_the_way = gone
    with pytest.raises(Lost, match='car is no longer where it was seen'):
        await runtime.view_from(car, 5, 180, 3)
    assert not await runtime.known('car')


async def test_a_thing_that_moved_a_little_is_followed():
    drone, runtime = flying(CAR, wanted=[CAR])
    car, = await runtime.find('car')

    def shifted(place):
        if place[0] > 5:
            drone.boxes[:] = runtime.model.wanted[:] = [box(20, 3, 1.5, 2.5, 1.2)]
    drone.on_the_way = shifted
    await runtime.view_from(car, 5, 180, 3)
    assert drone.position.east == pytest.approx(3, abs=.8)


async def test_what_is_cut_off_is_looked_at_from_farther_away_and_the_drone_comes_back():
    near = box(5, 0, .5, 5, 4)
    drone, runtime = flying(near, wanted=[near], at=(1.6, 0, 3), tilt=0)
    thing, = await runtime.find('sign')
    assert not thing.cut_off and thing.size_m == pytest.approx(5, abs=.5)
    assert (drone.position.north, drone.position.east, drone.heading, drone.tilt) == pytest.approx((1.6, 0, 0, 0), abs=.3)


async def test_the_views_round_a_wide_thing_keep_clear_of_its_sides():
    wide = box(25, 0, 3, 12, 3)
    drone, runtime = flying(wide, wanted=[wide], at=(8, 0, 4), tilt=0)
    thing, = await runtime.find('shed')
    views = await runtime.ring(thing, 3, [3.0], 4)
    assert min(math.dist((v.point.north, v.point.east), (thing.north, thing.east)) for v in views) >= thing.size_m / 2 + 3.3
    for view in views:
        await runtime.go_to(view.point, view.aim)
    assert drone.nearest > 2.3


async def test_nothing_is_photographed_again_when_it_fits():
    drone, runtime = flying(CAR, wanted=[CAR])
    await runtime.drone.aim(AimAt(heading=0, tilt=-15))
    await runtime.find('car')
    assert drone.photos == 1


async def test_the_distance_between_two_places_or_things_is_along_the_ground():
    drone, runtime = flying(CAR, box(32, 0, 1.5, 2.5, 1.2), wanted=[CAR])
    car, = await runtime.find('car')
    here, there = Point(north=0, east=0, up=9), Point(north=3, east=4, up=0)
    assert await runtime.distance(here, there) == pytest.approx(5)  # heights do not count
    assert await runtime.distance(car, here) == pytest.approx(math.hypot(car.north, car.east), abs=.01)
    assert await runtime.distance(there, car) == await runtime.distance(car, there)


async def test_a_program_looks_all_round_in_one_line(sandbox):
    result = await sandbox.run('seen = look_around("thing")\ndone(f"{len(seen)} seen", seen, [])\n', FakeSkills(things=(Point(north=9, east=1, up=1),)))
    assert result.event.kind == 'done' and result.event.note == '1 seen'


async def test_the_distance_of_a_thing_to_itself_is_a_mistake_of_the_program():
    drone, runtime = flying(CAR, wanted=[CAR])
    car, = await runtime.find('car')
    with pytest.raises(ValueError, match='the same thing'):
        await runtime.distance(car, car)


async def test_a_program_that_measures_a_thing_against_itself_is_refused_in_rehearsal(sandbox):
    from agent.rehearsal import problems, rehearse
    from contracts.agent import Limits
    from contracts.fakes import FENCE
    program = ('take_off(5)\nthings = look_around("thing")\none = max(things, key=lambda t: t.confidence)\n'
               'two = one\nanswer = f"{distance(one, two):.1f} m"\nreply = ask_user(answer, ["Come back", "Stay here"])\n'
               'go_to(Point(north=0, east=0, up=5))\nland()\ndone(answer, [], [])\n')
    assert any('the same thing' in p for p in problems(await rehearse(sandbox, program, Limits(geofence=FENCE))))
