"""Views, the skill runtime on a fake drone, rehearsal, and writing programs with a recorded model."""
import math

from agent.model import LocalModel
from agent.rehearsal import problems, Rehearsal, rehearse
from agent.runtime import Runtime
from agent.sandbox import Sandbox
from agent.views import aim_from, outline, rectangle, sweep
from agent.writing import BLOCK, EXAMPLES, first_summary, in_metres, read_answer, write_program
from contracts.agent import Decision, Heading, LimitReached, Limits, Point, Reply, Sighting, Skills, State, Tilt
from contracts.fakes import FakeDroneService, FakeModel, FENCE
import numpy as np
import pytest

LIMITS = Limits(geofence=FENCE)
THING = Sighting(id=1, label='box', confidence=.9, north=10, east=0, up=1, size_m=1, top_m=2, photo='1')


@pytest.fixture
async def sandbox():
    async with Sandbox() as box:
        yield box


def corners(area):
    return (min(p.north for p in area.outline), max(p.north for p in area.outline),
            min(p.east for p in area.outline), max(p.east for p in area.outline))


@pytest.mark.parametrize('north_south, east_west, box', [
    ('15 to 35 m north', '5 m west to 25 m east', (15, 35, -5, 25)),
    ('12 to 30 m south', 'from 4 metres to 20 metres west', (-30, -12, -20, -4)),
    ('20 m south to 5.5 m north', '0 to 12 m east', (-20, 5.5, 0, 12)),
    ('-20 to 5', '-3 to 3', (-20, 5, -3, 3))])
def test_an_area_in_the_users_words(north_south, east_west, box):
    assert corners(rectangle(north_south, east_west)) == box


@pytest.mark.parametrize('words', ['10 m north', '5 m west to 9 m east', 'everywhere', '5 to 5 m north', '1 to 2 to 3 m north'])
def test_words_that_are_no_stretch_are_refused(words):
    with pytest.raises(ValueError):
        rectangle(words, '1 to 2 m east')


@pytest.mark.parametrize('height', [None, 7])
def test_a_sweep_leaves_no_gap_and_flies_no_higher_than_the_object_can_be_seen(height):
    found = sweep(rectangle('20 m south to 13 m north', '7 to 31 m east'), .5, LIMITS, height)
    up = found[0].point.up
    assert up == pytest.approx(height or .5 * 1108.5 / 48)
    half = up * 360 / 1108.5, up * 640 / 1108.5
    for north in np.linspace(-20, 13, 34):
        for east in np.linspace(7, 31, 25):
            assert any(abs(v.point.north - north) <= half[0] + .01 and abs(v.point.east - east) <= half[1] + .01 for v in found)


def test_a_sweep_that_cannot_work_says_so():
    lawn = rectangle('0 to 30 m north', '0 to 20 m east')
    for size, height in ((.05, None), (.15, None), (.3, 20)):  # below the lowest height, too many photos, too high
        with pytest.raises(LimitReached):
            sweep(lawn, size, LIMITS, height)
    assert max(v.point.up for v in sweep(lawn, 9, LIMITS)) == 30


@pytest.mark.parametrize('target, heading, tilt', [
    (Point(north=10, east=0, up=5), 0, 0), (Point(north=0, east=10, up=-5), 90, -45), (Point(north=0, east=0, up=0), 77, -90)])
def test_aiming_at_a_place(target, heading, tilt):
    assert aim_from(Point(north=0, east=0, up=5), target, 77) == pytest.approx((heading, tilt))


def test_the_outline_of_a_lawn_leaves_out_the_shed_on_it():
    norths, easts = (v.ravel() for v in np.mgrid[0:10:.1, 0:6:.1])
    ups = np.where((norths > 8) & (easts > 4), 2.5, 0.0)
    ups[::7] = np.nan
    assert corners(outline(norths, easts, ups)) == pytest.approx((0, 9.9, 0, 5.9), abs=.2)
    assert outline(norths, easts, np.full(norths.shape, np.nan)) is None


class Drone(FakeDroneService):
    def __init__(self):
        super().__init__()
        self.path = []

    async def fly(self, command):
        await super().fly(command)
        self.path.append((self.position.north, self.position.east, self.position.up))


async def test_flying_climbs_first_and_comes_down_last():
    drone = Drone()
    runtime = Runtime(drone, FakeModel())
    assert isinstance(Rehearsal(LIMITS), Skills)
    await runtime.go_to(Point(north=10, east=0, up=12), Point(north=10, east=0, up=0))
    assert drone.path == [(0, 0, 12), (10, 0, 12)] and drone.tilt == -90
    await runtime.go_to(Point(north=0, east=0, up=4))
    assert drone.path[2:] == [(0, 0, 12), (0, 0, 4)]
    await runtime.view_from(THING, 5, 90, 1)
    assert drone.path[-1] == pytest.approx((10, 5, 1.5)) and (drone.heading, drone.tilt) == pytest.approx((270, 0))


async def test_every_way_to_aim():
    drone = Drone()
    runtime = Runtime(drone, FakeModel())
    for target, now in ((Heading(degrees=90), (90, 0)), (Tilt(degrees=-30), (90, -30)), ((-10, -5), (350, -5)),
                        (THING, (0, math.degrees(math.atan2(-4, 10))))):
        await runtime.aim(target)
        assert (drone.heading, drone.tilt) == pytest.approx(now)


async def test_a_program_flies_the_real_skills(sandbox):
    drone, said = Drone(), []

    async def ask(question, options, wait_s):
        said.append((question, options, wait_s))
        return Reply(text='2', choice=options[1])
    program = '''
views = sweep(rectangle("5 to 15 m north", "5 m west to 5 m east"), 1.0)
for view in views:
    go_to(view.point, view.aim)
tell_user("half way")
reply = ask_user("Which?", ["left", "right"], 9999)
done(f"{len(views)} {reply.choice}", [], [])
'''
    result = await sandbox.run(program, Runtime(drone, FakeModel(), tell=said.append, ask=ask))
    assert result.event.note == '1 right' and said == ['half way', ('Which?', ['left', 'right'], 120)]
    assert drone.position.north == 10


async def test_the_worked_examples_are_fit_to_fly(sandbox):
    programs = BLOCK.findall(EXAMPLES)
    assert len(programs) == 4
    for program in programs:
        assert await sandbox.check(program) == []
        assert problems(await rehearse(sandbox, program, LIMITS)) == []


@pytest.mark.parametrize('program, problem', [
    ('thing = find("a")[0]\ndone("x", [thing], [])', 'when there is nothing to find: line 1: IndexError'),
    ('a, b = find("a") or [1, 2]\ndone("x", [], [])', 'when there is one thing to find'),
    ('if len(find("a")) > 1:\n    choice = ask_user("Which?", ["l"]).choice\n    print(choice.upper())\ndone("x", [], [])',
     'when there are three things to find: line 3: AttributeError'),
    ('find("a")', 'without done()'),
    ('go_to(Point(200, 0, 5))\ndone("x", [], [])', 'outside the area'),
    ('for i in range(9):\n    find("a")\ndone("x", [], [])', 'called 9 times without flying or aiming'),
    ('if not known("house"):\n    done("There is no house", [], [])\ndone("x", [], [])', 'known("house") is always empty'),
    ('for i in range(70):\n    aim((i, 0))\n    find("a")\ndone("x", [], [])', '70 photos'),
])
async def test_a_rehearsal_finds_what_goes_wrong(sandbox, program, problem):
    assert problem in ' '.join(problems(await rehearse(sandbox, program, LIMITS)))


def test_the_program_is_read_from_the_answer():
    text = 'It looks.\nYes counts.\n\n```python\nlook()\n```\nGood luck!'
    assert read_answer(text) == Decision(description='It looks.\nYes counts.', program='look()\n')
    assert read_answer('```\nlook()').program == 'look()\n'
    for text in ('I cannot.', '```python\n```'):
        with pytest.raises(ValueError):
            read_answer(text)


def test_the_model_never_sees_latitude_and_longitude():
    home = (47.0, 8.0)
    for place in ('latitude 47.001, longitude 7.999', '47.001, 7.999', 'lat 47.001 lon 7.999', '47.001° 7.999°'):
        assert in_metres(f'Go to {place} at 12 m', home) == 'Go to the point 111.3 m north and 75.9 m west at 12 m'
    assert in_metres('Search 10.5 to 20.5 m north', home) == 'Search 10.5 to 20.5 m north'


async def test_a_wrong_program_goes_back_with_the_reason(sandbox):
    summary = first_summary('Find it', State(battery_percent=90, minutes_left=13, position=Point(north=0, east=0, up=5), limits=LIMITS))
    bad, good = Decision(description='', program='fnd("it")\n'), Decision(description='', program='done("ok", [], [])\n')
    model = FakeModel(decisions=(bad, good))
    written = await write_program(model, sandbox, summary, LIMITS)
    assert written.decision == good and len(written.tries) == 2 and len(written.rehearsals) == 4
    again = model.asked[1][1]
    assert again.startswith(summary) and 'Name `fnd` used when not defined' in again and 'fnd("it")\n```' in again
    written = await write_program(FakeModel(decisions=(bad, bad, bad, good)), sandbox, summary, LIMITS)
    assert written.decision is None and len(written.tries) == 3


async def test_the_model_is_asked_for_a_program(fake_ollama):
    seen = fake_ollama(lambda _: {'message': {'content': 'Looks.\n```python\nlook()\n```'}})
    assert (await LocalModel('m').decide('Request: look')).program == 'look()\n'
    assert seen[0]['options']['num_ctx'] == 4096 and 'format' not in seen[0]
    assert seen[0]['messages'][0]['role'] == 'system' and seen[0]['messages'][1]['content'] == 'Request: look'
