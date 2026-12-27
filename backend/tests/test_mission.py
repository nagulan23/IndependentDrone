import asyncio
import time

from gateway.mission import Busy, Interrupted, MissionControl
import pytest


class World:
    """A drone and a companion that write down what they are told."""

    def __init__(self, sweeping=False):
        self.sent = []
        self.sweeping = sweeping

    async def takeoff(self):
        self.sent.append('arm')
        await asyncio.sleep(0.02)
        self.sent.append('climb')

    async def end_sweep(self):
        was, self.sweeping = self.sweeping, False
        self.sent.append('end sweep')
        return was

    async def land(self):
        self.sent.append('land')
        return 'landing'


def control(**kwargs):
    world = World(**kwargs)
    return world, MissionControl(world, world)


def steps(*tools):
    async def plan():
        return [{'tool': t, 'args': {}} for t in tools]
    return plan


async def nothing(step=None, tools=None):
    return {}


async def test_runs_the_steps_in_order_and_reports_each_state():
    _, missions = control()
    seen = []
    missions.on_change = lambda s: seen.append(' '.join([s.mission.state, *(x.state for x in s.mission.steps)]))

    async def execute(step, tools):
        return {'status': step.tool}
    _, results = await missions.run('p', steps('a', 'b'), execute)
    assert results == [{'status': 'a'}, {'status': 'b'}]
    assert seen == ['planning', 'running running waiting', 'running done running', 'done done done']
    assert not missions.busy


async def test_a_second_mission_is_refused_while_one_runs():
    _, missions = control()
    first = asyncio.create_task(missions.run('p', steps('a'), lambda s, t: asyncio.sleep(0.02)))
    await asyncio.sleep(0.001)
    with pytest.raises(Busy):
        await missions.run('q', steps('b'), nothing)
    await first
    await missions.run('q', steps('b'), nothing)


async def test_after_a_failed_step_the_rest_do_not_run():
    _, missions = control()
    ran = []

    async def execute(step, tools):
        ran.append(step.tool)
        raise RuntimeError('no car')
    with pytest.raises(RuntimeError, match='no car'):
        await missions.run('p', steps('a', 'b'), execute)
    assert ran == ['a']
    assert (missions.current.state, missions.current.error) == ('failed', 'no car')
    assert [s.state for s in missions.current.steps] == ['failed', 'waiting']


async def test_taking_over_in_the_middle_of_a_takeoff_stops_the_climb_command_from_following():
    world, missions = control()
    flight = asyncio.create_task(missions.run('p', steps('up', 'next'), lambda s, tools: tools.drone.takeoff()))
    await asyncio.sleep(0.005)
    await missions.take_over('Landing', world.land)
    with pytest.raises(Interrupted):
        await flight
    await asyncio.sleep(0.03)  # past the moment the climb would have been sent
    assert world.sent == ['arm', 'land', 'end sweep']
    assert (missions.current.state, missions.current.error) == ('stopped', 'Landing')


async def test_taking_over_while_the_plan_is_being_made_flies_nothing():
    world, missions = control()
    ran = []

    async def plan():
        await asyncio.sleep(0.015)
        return [{'tool': 'a', 'args': {}}]

    async def execute(step, tools):
        ran.append(step)
    flight = asyncio.create_task(missions.run('p', plan, execute))
    await asyncio.sleep(0.001)
    await missions.take_over('Stopped', nothing)
    with pytest.raises(Interrupted):
        await flight
    await asyncio.sleep(0.02)
    assert ran == []


async def test_the_command_is_repeated_once_a_sweep_has_been_ended():
    """The sweep's next waypoint may have overridden the first one."""
    world, missions = control(sweeping=True)
    await missions.take_over('Landing', world.land, settle=0.001)
    assert world.sent == ['land', 'end sweep', 'land']


async def test_landing_works_when_the_companion_does_not_answer_and_reports_its_own_failure():
    world, missions = control()

    async def unreachable():
        raise RuntimeError('unreachable')

    async def not_connected():
        raise RuntimeError('Vehicle not connected')
    world.end_sweep = unreachable
    assert await missions.take_over('Landing', world.land) == 'landing'
    with pytest.raises(RuntimeError, match='not connected'):
        await missions.take_over('Landing', not_connected)


async def test_a_search_keeps_its_candidates_when_another_mission_follows():
    _, missions = control()

    async def execute(step, tools):
        if step.tool != 'searchArea':
            return {}
        tools.on_progress({'phase': 'sweeping', 'waypoint': 1, 'waypoints': 4})
        assert missions.snapshot().search.state == 'sweeping'
        return {'status': 'SEARCH_FINISHED', 'target': 'white van', 'candidates': [{'id': 2}]}
    await missions.run('find', steps('searchArea'), execute)
    await missions.run('land', steps('land'), execute)
    search = missions.snapshot().search.model_dump()
    assert search.pop('startedAt') > 0
    assert search == {'missionId': 1, 'target': 'white van', 'state': 'SEARCH_FINISHED', 'candidates': [{'id': 2}]}


async def test_an_interrupted_step_that_swallows_errors_still_sends_nothing_more():
    world, missions = control()

    async def stubborn(step, tools):
        while True:
            try:
                await tools.drone.takeoff()
            except Exception:
                pass
    flight = asyncio.create_task(missions.run('p', steps('a'), stubborn))
    await asyncio.sleep(0.005)
    await missions.take_over('Stopped', nothing)
    with pytest.raises(Interrupted, match='Stopped'):
        await flight
    sent = list(world.sent)
    await asyncio.sleep(0.05)
    assert world.sent == sent


async def test_an_interrupted_mission_ends_at_once_even_while_a_step_waits_for_something_slow():
    _, missions = control()
    flight = asyncio.create_task(missions.run('p', steps('a'), lambda s, t: asyncio.sleep(5)))
    await asyncio.sleep(0.001)
    asked = time.monotonic()
    await missions.take_over('Stopped', nothing)
    with pytest.raises(Interrupted):
        await flight
    assert time.monotonic() - asked < 0.2
    assert not missions.busy


async def test_an_interrupted_search_is_shown_as_stopped():
    _, missions = control()

    async def execute(step, tools):
        tools.on_progress({'phase': 'sweeping'})
        await asyncio.sleep(5)
    flight = asyncio.create_task(missions.run('p', steps('searchArea'), execute))
    await asyncio.sleep(0.005)
    await missions.take_over('Stopped', nothing)
    with pytest.raises(Interrupted):
        await flight
    assert missions.search.state == 'stopped'
    assert missions.current.steps[0].state == 'stopped'
