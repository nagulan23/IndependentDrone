"""Each fake keeps its contract, and the exported schemas are the current ones."""
import json
from pathlib import Path

from contracts import agent, companion, gateway, schema
from contracts.agent import Fly, Limits, Move, Point
from contracts.fakes import (
    FakeDroneService, FakeMissionManager, FakeModel, FakeSkills, FakeSupervisor, FENCE, ProgramEnded,
)
from pydantic import ValidationError
import pytest

HERE = Point(north=1, east=2, up=5)


def test_the_exported_schemas_are_current():
    saved = (Path(__file__).parent.parent / 'schemas.json').read_text()
    assert saved == schema.schemas(), 'run: uv run python -m contracts.schema > contracts/schemas.json'


def test_a_field_the_other_side_does_not_know_is_refused():
    with pytest.raises(ValidationError):
        Point(north=1, east=2, up=3, latitude=47)


def test_nothing_to_say_about_a_candidate_is_left_out_not_null():
    c = {'id': 1, 'north_meters': 1.0, 'east_meters': 2.0, 'latitude': 47.0, 'longitude': 8.0, 'sightings': 3,
         'frame': '/candidates/1.jpg', 'crop': '/candidates/1/crop.jpg'}
    assert gateway.Candidate(**c).model_dump() == c
    assert companion.Candidates(candidates=[c]).model_dump() == {'candidates': [c]}


def test_every_fake_has_every_call_of_its_contract():
    assert isinstance(FakeSkills(), agent.Skills)
    assert isinstance(FakeModel(), agent.ModelClient)
    assert isinstance(FakeDroneService(), agent.DroneService)
    assert isinstance(FakeSupervisor(), agent.Supervisor)
    assert isinstance(FakeMissionManager(print), agent.MissionManager)


async def test_the_drone_service_flies_within_the_limits():
    drone = FakeDroneService()
    await drone.fly(Fly(point=Point(north=10, east=0, up=200), face=Point(north=10, east=5, up=2)))
    state = await drone.state()
    assert (state.position.north, state.position.up) == (10, 30)
    assert drone.heading == 90
    await drone.move(Move(forward=2))
    assert (await drone.look()).position.east == pytest.approx(2)
    assert state.battery_percent < 100
    with pytest.raises(agent.LimitReached):
        await drone.fly(Fly(point=Point(north=60, east=0, up=5)))
    assert (await drone.state()).position.north == pytest.approx(10)


async def test_the_supervisor_stops_short_of_an_obstacle():
    supervisor = FakeSupervisor(obstacles=(HERE,))
    with pytest.raises(agent.Blocked):
        await supervisor.allow(Point(north=1, east=1, up=5))
    assert (await supervisor.state()).state == 'blocked'
    assert await supervisor.allow(Point(north=9, east=9, up=5))
    assert (await supervisor.state()).state == 'clear'


async def test_the_model_gives_its_recorded_answers_and_no_more():
    decision = agent.Decision(description='Look.', program='look()')
    model = FakeModel(decisions=(decision,))
    assert await model.decide('find the car') is decision
    assert model.asked == [('decide', 'find the car')]
    with pytest.raises(AssertionError):
        await model.decide('again')


@pytest.mark.parametrize('things', [(), (HERE,), (HERE, HERE, HERE)])
def test_a_program_can_be_rehearsed(things):
    skills = FakeSkills(things)
    with pytest.raises(ProgramEnded) as ended:
        try:
            found = skills.find('red car', skills.look())
            assert len(found) == len(things)
            for sighting in found:
                for view in skills.ring(sighting, 5, [3, 6], 4):
                    skills.go_to(view.point, view.aim)
                skills.sweep(skills.area(sighting), 0.4)
            assert skills.known('red car') == found
            skills.done('found' if found else 'not found', found, [])
        except Exception:
            pytest.fail('the end of a program must not be caught by the program')
    assert ended.value.event.kind == 'done'


def test_a_program_that_never_ends_runs_out_of_calls():
    skills = FakeSkills()
    with pytest.raises(agent.LimitReached):
        while True:
            skills.look()


async def test_the_mission_manager_asks_and_reports():
    messages = []
    manager = FakeMissionManager(messages.append)
    started = await manager.start(agent.MissionRequest(request='find my car'))
    assert messages[-1].type == 'ASK'
    await manager.reply(agent.UserReply(id=started.id, text='2'))
    assert [m.data.state for m in messages if m.type == 'AGENT_UPDATE'] == ['planning', 'flying', 'asking', 'done']
    assert messages[-1].data.report.startswith('found\n')


def test_the_starting_limits_are_those_of_the_design():
    limits = Limits(geofence=FENCE)
    assert (limits.height_max_m, limits.home_radius_m, limits.speed_mps, limits.obstacle_stop_m) == (30, 80, 5, 2)


def test_the_limits_file_on_the_vm_keeps_the_contract():
    path = Path(__file__).parents[2] / 'simulation/worlds/companion.limits.json'
    limits = Limits(**json.loads(path.read_text()))
    assert set(json.loads(path.read_text())) == set(Limits.model_fields)
    assert agent.SupervisorState(state='clear', nearest_m=None, limits=limits, age_ms=50).limits.speed_mps == 5
