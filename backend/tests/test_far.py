"""Things the model sees but the depth camera (30 m) cannot measure: the drone goes toward them until it can, in a world of boxes."""
from io import BytesIO
import math
import re

from agent.runtime import Runtime
from box_world import box, BoxModel, BoxWorld
import numpy as np
from PIL import Image
import pytest


def flying(*things, at=(0, 0, 10), tilt=-10):
    drone = BoxWorld(*things, at=at)
    drone.heading, drone.tilt = 0.0, tilt
    runtime = Runtime(drone, BoxModel(drone, *things), tell=(told := []).append)
    return drone, runtime, told


@pytest.mark.parametrize('thing, north, east, top', [
    (box(34, 0, 2, 2, 8), 34, 0, 8),         # something tall and thin
    (box(37, 4, 10, 14, 3), 37, 4, 3),       # something wide and low
])
async def test_what_is_too_far_to_measure_is_gone_to_and_measured(thing, north, east, top):
    drone, runtime, told = flying(thing)
    found = await runtime.find('thing')
    assert len(found) == 1 and not told
    assert found[0].north == pytest.approx(north, abs=3) and found[0].east == pytest.approx(east, abs=3)
    assert found[0].top_m == pytest.approx(top, abs=1.5)
    assert math.dist((drone.position.north, drone.position.east, drone.position.up), (0, 0, 10)) < 1.5  # it came back
    assert (drone.heading, drone.tilt) == pytest.approx((0, -10), abs=1) and drone.nearest > 2.3


async def test_what_cannot_be_gone_to_is_said_to_the_user_with_how_far_it_is():
    drone, runtime, told = flying(box(34, 0, 2, 2, 8))
    drone.no_way = lambda place: place[0] > 3
    assert await runtime.find('thing') == []
    assert len(told) == 1 and re.search(r'about 3\d m away', told[0]) and 'not' in told[0]


async def test_a_photo_that_is_given_is_not_flown_from():
    drone, runtime, told = flying(box(34, 0, 2, 2, 8))
    photo = await runtime.look()
    assert await runtime.find('thing', photo) == [] and drone.photos == 1 and not told


async def test_what_is_measured_at_once_is_not_gone_to():
    drone, runtime, told = flying(box(20, 0, 2, 2, 8))
    assert len(await runtime.find('thing')) == 1 and drone.photos == 1


async def test_a_thing_whose_depth_never_comes_is_gone_to_only_so_often():
    drone, runtime, told = flying(box(34, 0, 2, 2, 8))

    async def blind(photo_id):
        out = BytesIO()
        Image.fromarray(np.zeros((720, 1280), np.uint16)).save(out, 'PNG')
        return out.getvalue()
    drone.depth = blind
    assert await runtime.find('thing') == []
    assert drone.photos <= 4 and len(told) == 1 and 'away' in told[0]
