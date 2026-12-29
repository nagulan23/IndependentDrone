"""Programs in the sandbox: what they can do, what stops them, and pausing. No model and no drone."""
import asyncio
import json
import subprocess
import sys

from agent.sandbox import Sandbox
from agent.skill_api import PRELUDE, SKILLS, STUBS
from contracts.agent import Blocked, Budgets, Event, Lost, Point, Skills
from contracts.fakes import FakeSkills
import pytest

HERE = Point(north=3, east=4, up=1)


@pytest.fixture
async def sandbox():
    async with Sandbox(Budgets(program_compute_s=.3, skill_calls=20)) as box:
        yield box


async def run(sandbox, program, skills=None, **more):
    return await sandbox.run(program, skills or FakeSkills([HERE]), **more)


async def test_a_program_calls_skills_and_gives_its_findings(sandbox):
    program = '''
for thing in find("gate"):
    view_from(thing, 5, 90, 3)
    if judge("Is it open?", thing).answer == "yes":
        done(f"Yes, at {thing.north:.0f}, {thing.east:.0f}", [thing], [View(Point(1, 2, 3), Point(4, 5, 6)), "the back"])
done("No", [], [])
go_to(Point(0, 0, 5))
'''
    assert await sandbox.check(program) == []
    result = await run(sandbox, program)
    assert (result.event.kind, result.event.note) == ('done', 'Yes, at 3, 4')
    assert [c.skill for c in result.calls] == ['find', 'view_from', 'judge', 'done']  # nothing after done
    assert result.calls[1].args['target']['north'] == 3 and result.findings.evidence[0].label == 'gate'
    assert result.findings.not_checked[0].aim.up == 6 and result.findings.not_checked[1] == 'the back'


async def test_what_a_program_changes_is_what_the_skill_gets(sandbox):
    skills = FakeSkills([HERE])
    await run(sandbox, 'v = ring(find("a")[0], 5, [3], 4)[0]\nv.point.up = 9\ngo_to(v.point, v.aim)', skills)
    assert skills.position.up == 9


@pytest.mark.parametrize('program, reason', [
    ('while True:\n    pass', 'time limit'),
    ('try:\n    while True:\n        pass\nexcept BaseException:\n    done("caught", [], [])', 'time limit'),
    ('x = []\nwhile True:\n    x.append("a" * 100000)', 'memory limit'),
    ('x = "a" * 10 ** 9', 'memory limit'),
    ('open("/etc/passwd").read()', 'not: open /etc/passwd'),
    ('try:\n    open("/etc/passwd")\nexcept Exception:\n    done("caught", [], [])', 'not: open /etc/passwd'),
    ('import pathlib\npathlib.Path("/etc/passwd").read_text()', 'only the skills'),
    ('import socket\nsocket.socket()', 'not: import socket'),
    ('import subprocess', 'not: import subprocess'),
    ('import time\ntime.sleep(60)', 'only the skills'),
    ('fly_to(Point(1, 2, 3))', 'not: fly_to'),
    ('_call("format_disk", {})', 'no such skill'),
    ('_call(3, {})', 'not: _call'),
    ('_call("look")', 'not: _call'),
    ('while True:\n    try:\n        look()\n    except:\n        pass', 'more than 20 skill calls'),
    ('go_to(Point(1, 2, float("nan")))', 'not finite'),
    ('go_to("home")', 'go_to: '),
    ('aim(Heading(400))', 'less than 360'),
    ('x = 1\ny = [x][4]', 'line 2: IndexError'),
    ('done(', 'EOF'),
])
async def test_a_bad_program_is_stopped(sandbox, program, reason):
    result = await run(sandbox, program)
    assert result.event.kind == 'error' and reason in result.event.note
    assert not result.saved and (await run(sandbox, 'done("still works", [], [])')).event.kind == 'done'


async def test_computing_adds_up_between_skill_calls(sandbox):
    result = await run(sandbox, 'while True:\n    state()\n    for i in range(5_000_000):\n        pass')
    assert 'time limit' in result.event.note and 0 < len(result.calls) < 20


@pytest.mark.parametrize('program, problem', [
    ('goto(Point(1, 2, 3))', 'line 1, `goto(Point(1, 2, 3))`: Name `goto` used when not defined'),
    ('x = 1\ngo_to((1, 2, 3))', 'line 2, `go_to((1, 2, 3))`: Argument to function `go_to` is incorrect'),
    ('cars = find("a")\nif cars:\n    done(f"{cars.north}", [cars], [])', 'line 3, `done(f"{cars.north}", [cars], [])`: this is a list'),
    ('judge("open?", 3)', 'Argument to function `judge` is incorrect'),
    ('find("a")[0].colour', 'has no attribute `colour`'),
    ('if find("a")[0].recess_m > 1:\n    look()', 'not supported'),  # it can be None
    ('done()', 'answer'),
    ('if (', 'EOF'),
    ('def look() -> Photo:\n    ...\nlook()', 'look: already there'),
])
async def test_the_type_check_names_the_line(sandbox, program, problem):
    found = await sandbox.check(program)
    assert len(found) == 1 and problem in found[0]


async def test_a_misspelled_skill_is_found_before_an_endless_loop_can_run(sandbox):
    assert 'fnd' in (await sandbox.check('while True:\n    fnd("a")'))[0]
    assert await sandbox.check('while True:\n    pass') == []  # its types are fine; a rehearsal stops it


class Trouble(FakeSkills):
    def __init__(self, error):
        super().__init__()
        self.error = error

    async def go_to(self, point, face=None):
        raise self.error


async def test_a_skill_that_fails_can_be_caught_by_name(sandbox):
    program = '''
try:
    go_to(Point(1, 1, 5))
except Lost as error:
    done("lost", [], [])
except Blocked as error:
    checkpoint(f"in the way: {error}")
'''
    result = await run(sandbox, program, Trouble(Blocked('a wall')))
    assert (result.event.kind, result.event.note) == ('checkpoint', 'in the way: a wall')
    caught = await run(sandbox, 'try:\n    go_to(Point(1, 1, 5))\nexcept SkillError:\n    done("ok", [], [])', Trouble(Lost('x')))
    assert caught.event.kind == 'done'


@pytest.mark.parametrize('error, kind, note', [
    (Blocked('a wall'), 'blocked', 'Blocked: a wall'), (Lost('no fix'), 'surprise', 'Lost: no fix'),
    (RuntimeError('Ollama: gone'), 'error', 'go_to failed: Ollama: gone')])
async def test_a_failure_nobody_catches_is_an_event(sandbox, error, kind, note):
    result = await run(sandbox, 'go_to(Point(1, 1, 5))\ndone("x", [], [])', Trouble(error))
    assert (result.event.kind, result.event.note) == (kind, note)


async def test_a_skill_that_hangs_is_given_up():
    class Slow(FakeSkills):
        async def go_to(self, point, face=None):
            await asyncio.sleep(30)
    async with Sandbox(Budgets(skill_call_s=.05)) as box:
        result = await run(box, 'go_to(Point(1, 1, 5))', Slow())
    assert result.event.kind == 'surprise' and 'longer than' in result.event.note


async def test_waiting_for_a_skill_is_not_computing(sandbox):
    class Slow(FakeSkills):
        async def go_to(self, point, face=None):
            await asyncio.sleep(.5)
    assert (await run(sandbox, 'go_to(Point(1, 1, 5))\ndone("x", [], [])', Slow())).event.kind == 'done'


COUNTING = '''
total = 0
for thing in find("gate"):
    total += 1
    move(1, 0, 0)
done(f"{total}", known("gate"), [])
'''
RESUME = '''
import asyncio, sys
from agent.sandbox import Sandbox
from contracts.agent import Point
from contracts.fakes import FakeSkills
async def main():
    skills = FakeSkills([Point(north=1, east=1, up=1)] * 3)
    skills.find("gate")
    async with Sandbox() as box:
        result = await box.resume(sys.stdin.read(), skills)
    print(result.model_dump_json())
asyncio.run(main())
'''


async def test_a_paused_program_goes_on_in_another_process(sandbox):
    skills, message = FakeSkills([HERE] * 3), Event(at=0, kind='user_message', note='hurry')
    paused = await run(sandbox, COUNTING, skills, pause=lambda: message if len(skills.calls) == 2 else None)
    assert paused.event == message and [c.skill for c in paused.calls] == ['find', 'move']  # the second move is still due
    other = subprocess.run([sys.executable, '-c', RESUME], input=paused.saved, capture_output=True, text=True, timeout=30)
    result = json.loads(other.stdout)
    assert result['event']['note'] == '3' and len(result['findings']['evidence']) == 3
    assert [c['skill'] for c in result['calls']] == ['find', 'move', 'move', 'move', 'known', 'done']


async def test_a_resumed_program_keeps_what_it_used_of_its_limits(sandbox):
    paused = await run(sandbox, 'state()\nwhile True:\n    pass', pause=lambda: Event(at=0, kind='battery_low', note=''))
    assert 'time limit' in (await sandbox.resume(paused.saved, FakeSkills())).event.note
    calls = iter(range(100))
    looks = 'while True:\n    look()'
    paused = await run(sandbox, looks, pause=lambda: Event(at=0, kind='battery_low', note='') if next(calls) == 15 else None)
    assert len((await sandbox.resume(paused.saved, FakeSkills())).calls) == 20


def test_the_program_sees_every_skill_of_the_contract():
    names = {n for n in vars(Skills) if not n.startswith('_')}
    assert names == set(SKILLS) and all(f'def {n}(' in STUBS and f'def {n}(' in PRELUDE for n in names)
    assert all(doc for _, _, doc in SKILLS.values())


async def test_evidence_may_be_one_thing_a_photo_or_nothing(sandbox):
    for given, count in (('find("a")[0]', 1), ('look()', 1), ('[look(), None]', 1), ('None', 0)):
        assert await sandbox.check(f'done("x", {given})') == []
        assert len((await run(sandbox, f'done("x", {given})')).findings.evidence) == count


@pytest.mark.parametrize('program, advice', [
    ('dog = find("dog")\nif dog:\n    dog = max(dog, key=lambda d: d.confidence)\ndone("x", [dog] if dog else [], [])', 'without [ ] around it'),
    ('find("door", Photo(position=Point(1, 2, 3), heading=0, tilt=0))', 'only made by look()'),
])
async def test_the_advice_fits_the_mistake(sandbox, program, advice):
    assert advice in (await sandbox.check(program))[0]


async def test_a_pick_that_can_be_words_is_explained(sandbox):
    wrong = await sandbox.check('dogs = known("dog")\nif dogs:\n    dog = dogs[0]\n    picked = ask_user("Which one?", dogs).choice\n'
                                '    if picked:\n        dog = picked\n    go_to(Point(dog.north, dog.east, 5))\ndone("Dog.", [], [])')
    assert 'isinstance(picked, Sighting)' in wrong[0]


async def test_a_name_that_can_still_be_a_list_is_explained(sandbox):
    program = 'tree = None\nif known("tree"):\n    tree = max(known("tree"), key=lambda t: t.top_m)\nif not tree:\n    tree = find("tree")\nif tree:\n    look() if tree.top_m > 3 else None\n'
    assert 'under a new name' in (await sandbox.check(program))[0]


async def test_an_error_after_the_last_line_and_views_taken_for_things_are_told():
    async with Sandbox() as sandbox:
        assert await sandbox.check('take_off(5)\nif known("a"):\n')
        wrong = await sandbox.check('best = max(sweep(rectangle("1 m south to 5 m north", "1 m west to 5 m east"), 1.0), key=lambda v: v.confidence)\ndone("x", [], [])')
        assert 'give views to fly to' in wrong[0]


async def test_a_program_asks_for_the_distance_instead_of_working_it_out(sandbox):
    drone = FakeSkills()
    result = await sandbox.run('d = distance(Point(north=0, east=0, up=5), Point(north=3, east=4, up=0))\ndone(f"{d:.1f} m", [], [])\n', drone)
    assert result.event.kind == 'done' and result.event.note == '5.0 m'


async def test_heights_can_be_compared_because_a_height_is_always_a_number(sandbox):
    program = ('things = find("tree")\ntaller = max(things, key=lambda t: t.height_m)\n'
               'if len(things) > 1 and things[0].height_m > things[1].height_m:\n    taller = things[0]\ndone("x", taller, [])\n')
    assert await sandbox.check(program) == []
