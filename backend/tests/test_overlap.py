"""look_around turns and takes the next photo while the model judges the last one."""
import asyncio
import time

import pytest

from agent.runtime import AHEAD
from box_world import box
from test_confirm import flying


def slow(drone, model, turn=.05, think=.1):
    """A turn and a judging that each take time; `log` says when each began and ended, in order."""
    log, aim, see = [], drone.aim, model.see

    async def slow_aim(command):
        log.append('turn')
        await asyncio.sleep(turn)
        await aim(command)

    async def slow_see(image, question, schema):
        log.append('judge begins')
        await asyncio.sleep(think)
        log.append('judge ends')
        return await see(image, question, schema)
    drone.aim, model.see = slow_aim, slow_see
    return log


THINGS = (box(15, 0, 1.5, 2.5, 1.2), box(0, 15, 2.5, 1.5, 1.2), box(-15, 0, 1.5, 2.5, 1.2))


async def test_the_drone_turns_on_while_the_model_judges():
    drone, runtime, model, told = flying(*THINGS)
    log = slow(drone, model)
    began = time.monotonic()
    found = await runtime.look_around('thing')
    took = time.monotonic() - began
    assert len(found) == 3
    assert took < 8 * (.05 + .1) * .8, took  # a turn and a judging after each other would take 1.2 s; the longer of the two takes 0.8 s
    first_end = log.index('judge ends')
    assert log[:first_end].count('turn') >= 2  # it turned on before the first judging was over


async def test_the_drone_is_never_more_than_a_few_photos_ahead_of_the_model(monkeypatch):
    drone, runtime, model, told = flying(*THINGS)
    judged = []
    see = model.see

    async def counting(image, question, schema):
        await asyncio.sleep(.1)
        judged.append(drone.photos)  # photos taken by the time this judging ends
        return await see(image, question, schema)
    model.see = counting
    await runtime.look_around('thing')
    assert all(taken - n <= AHEAD + 1 for n, taken in enumerate(judged, 1)), judged


async def test_the_model_answers_one_question_at_a_time():
    drone, runtime, model, told = flying(*THINGS)
    log = slow(drone, model, turn=0, think=.05)
    await runtime.look_around('thing')
    inside = 0
    for event in log:
        if event == 'judge begins':
            inside += 1
        elif event == 'judge ends':
            inside -= 1
        assert 0 <= inside <= 1


async def test_a_photo_that_cannot_be_judged_ends_the_turn_cleanly():
    drone, runtime, model, told = flying(*THINGS)
    see, calls = model.see, []

    async def breaks(image, question, schema):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError('the model did not answer')
        return await see(image, question, schema)
    model.see = breaks
    try:
        await runtime.look_around('thing')
        assert False, 'it should have raised'
    except RuntimeError as error:
        assert 'did not answer' in str(error)
    await asyncio.sleep(.05)
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done() and 'judging' in repr(t)]


async def test_what_is_found_is_what_one_photo_after_the_other_finds():
    drone, runtime, model, told = flying(*THINGS)
    together = sorted((round(s.north), round(s.east)) for s in await runtime.look_around('thing'))
    drone, other, model, told = flying(*THINGS)
    one_by_one = []
    for heading in range(0, 360, 45):
        await other.aim((heading, -15))
        one_by_one += await other.find('thing')
    assert together == sorted({(round(s.north), round(s.east)) for s in one_by_one})


async def test_what_is_too_far_to_measure_is_gone_to_after_the_turn_and_the_drone_comes_back():
    import math
    from agent.runtime import Runtime
    from box_world import BoxModel, BoxWorld
    far = box(34, 0, 2, 2, 8)
    drone = BoxWorld(far, at=(0, 0, 10))
    drone.heading, drone.tilt = 0.0, -10
    runtime = Runtime(drone, BoxModel(drone, far), tell=(told := []).append)
    found = await runtime.look_around('thing')
    assert len(found) == 1 and found[0].north == pytest.approx(34, abs=3) and not told
    assert math.dist((drone.position.north, drone.position.east, drone.position.up), (0, 0, 10)) < 1.5  # it came back to where it turned
