"""Finding a way round things that are seen only on the way, in a made-up world of boxes."""
import math

from agent.pilot import Pilot
from agent.space import grown, Space
from box_world import box, BoxWorld, distance, LIMITS
from contracts.agent import Blocked, LimitReached, Point
import numpy as np
import pytest

HOUSE = box(20, 0, 6, 14, 3.2)
WALL = box(12, 0, .3, 8, 6)


def at(north, east, up):
    return Point(north=north, east=east, up=up)


def off(drone, place):
    return math.dist((drone.position.north, drone.position.east, drone.position.up), (place.north, place.east, place.up))


@pytest.mark.parametrize('boxes, start, goal', [
    ([], (0, 0, 5), at(20, 5, 8)),
    ([WALL], (0, 0, 3), at(24, 0, 3)),
    ([HOUSE], (10, 0, 3), at(30, 0, 3)),
    ([box(12, -5, .3, 14, 25), box(24, 5, .3, 14, 25)], (0, 0, 5), at(36, 0, 5)),  # too high to fly over
    ([box(14, 0, .3, 14, 25), box(9, -7, 10, .3, 25), box(9, 7, 10, .3, 25)], (9, 0, 5), at(24, 0, 5)),  # out of a pocket
])
async def test_it_arrives_without_coming_close(boxes, start, goal):
    drone = BoxWorld(*boxes, at=start)
    await Pilot(drone).fly(goal)
    assert off(drone, goal) < 1 and drone.nearest > 2.5


async def test_it_flies_straight_in_the_open():
    drone = BoxWorld()
    await Pilot(drone).fly(at(40, 10, 9))
    assert len(drone.path) <= 5 and drone.photos == 0  # 25 m at a time
    assert sum(math.dist(a, b) for a, b in zip(drone.path, drone.path[1:])) < 1.05 * math.dist(drone.path[0], (40, 10, 9))


async def test_what_hangs_overhead_is_seen_before_climbing():
    roof = box(0, 0, 7, 7, 8.2, 8)
    drone = BoxWorld(roof, at=(0, 0, 3))
    await Pilot(drone).fly(at(0, 0, 13))
    assert off(drone, at(0, 0, 13)) < 1 and drone.nearest > 2


async def test_under_a_roof_far_away_and_out_again():
    posts = [box(4 + n, -30 + e, .2, .2, 8) for n in (5, -5) for e in (5, -5)]
    drone = BoxWorld(box(4, -30, 10.4, 10.4, 8.1, 7.9), *posts, HOUSE, box(0, 11, 9, .3, 7), at=(22, 19.5, 5))
    pilot = Pilot(drone)
    await pilot.fly(at(4, -30, 3))
    assert off(drone, at(4, -30, 3)) < 1
    await pilot.fly(at(4, -30, 13))
    assert off(drone, at(4, -30, 13)) < 1 and drone.nearest > 2


async def test_a_place_too_close_to_something_is_refused_or_moved_a_little():
    drone = BoxWorld(WALL)
    with pytest.raises(Blocked, match='within 3 m'):
        await Pilot(drone).fly(at(11, 0, 4))
    await Pilot(drone).fly(at(8.3, 0, 4))
    assert off(drone, at(8.3, 0, 4)) < 1 and drone.nearest > 2.5


async def test_no_way_and_out_of_bounds():
    ring = [box(20, 0, .3, 20, 20), box(40, 0, .3, 20, 20), box(30, -10, 20, .3, 20), box(30, 10, 20, .3, 20)]
    drone = BoxWorld(*ring)
    drone.supervisor.limits = LIMITS.model_copy(update={'home_radius_m': 45, 'height_max_m': 15})  # less room to try
    with pytest.raises(Blocked):
        await Pilot(drone).fly(at(30, 0, 5))
    with pytest.raises(LimitReached, match='geofence'):
        await Pilot(BoxWorld()).fly(at(100, 0, 5))


async def test_something_that_appears_on_the_way_is_flown_round():
    drone = BoxWorld()

    def appear(place):
        if place[0] > 3 and not drone.boxes:
            drone.boxes.append(box(16, 0, .3, 8, 20))
    drone.on_the_way = appear
    await Pilot(drone).fly(at(30, 0, 5))
    assert off(drone, at(30, 0, 5)) < 1


async def test_a_stop_that_the_map_does_not_explain_is_passed_on():
    drone = BoxWorld()
    drone.no_way = lambda place: place[0] > 5
    with pytest.raises(Blocked, match='2.7 m'):
        await Pilot(drone).fly(at(20, 0, 5))


def test_things_grow_to_the_sides_and_up():
    things = np.zeros((40, 40, 20), bool)
    things[20, 20, 10] = True
    out = grown(things, 3.0, 2.5)
    assert out[20, 26, 10] and out[24, 24, 10] and not out[25, 25, 10] and not out[20, 28, 10]
    assert out[20, 20, 15] and not out[20, 20, 16]


async def test_a_thin_pole_stays_on_the_map():
    pole = box(10, 1, .3, .3, 9)
    drone, pilot = BoxWorld(pole, at=(0, 0, 4)), None
    pilot = Pilot(drone)
    for _ in range(12):
        await pilot.look_round()
    assert (pilot.space.filled > 0).sum() >= 8
    await pilot.fly(at(20, 1, 4))
    assert drone.nearest > 2.5 and distance((10, 1, 4), [pole]) == 0


def test_the_map_covers_the_limits():
    space = Space(LIMITS)
    for corner in LIMITS.geofence:
        assert space.cells([(*corner, 1)])[1].all()
