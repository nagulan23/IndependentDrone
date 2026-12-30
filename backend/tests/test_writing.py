"""Views, the skill runtime on a fake drone, rehearsal, and writing programs with a recorded model."""
import math
import re

from agent.model import LocalModel
from agent.rehearsal import problems, Rehearsal, rehearse
from agent.runtime import Runtime
from agent.sandbox import Sandbox
from agent.views import aim_from, outline, rectangle, sweep
from agent.writing import BLOCK, EXAMPLES, examples_for, RULES, first_summary, in_metres, next_summary, read_answer, write_program
from box_world import BoxWorld
from contracts.agent import Blocked, Decision, Heading, LimitReached, Limits, Point, Reply, Sighting, Skills, State, Tilt
from contracts.fakes import FakeModel, FENCE
import numpy as np
import pytest

LIMITS = Limits(geofence=FENCE)
AIR = State(battery_percent=90, minutes_left=13, flying=True, position=Point(north=0, east=0, up=5), limits=LIMITS)
GROUND = AIR.model_copy(update={'flying': False, 'position': Point(north=0, east=0, up=0)})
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


async def test_flying_ends_at_the_place_and_looks_where_it_should():
    drone = BoxWorld()
    runtime = Runtime(drone, FakeModel())
    assert isinstance(Rehearsal(LIMITS), Skills)
    await runtime.go_to(Point(north=10, east=0, up=12), Point(north=10, east=0, up=0))
    assert drone.path[-1] == pytest.approx((10, 0, 12)) and drone.tilt == -90
    await runtime.go_to(Point(north=0, east=0, up=4))
    assert drone.path[-1] == pytest.approx((0, 0, 4))
    await runtime.view_from(THING, 5, 90, 1)
    assert drone.path[-1] == pytest.approx((10, 5, 1.8)) and (drone.heading, drone.tilt) == pytest.approx((270, math.degrees(math.atan2(-.8, 5))))
    await runtime.aim(Heading(degrees=90))
    await runtime.move(2, 1, 0)
    assert drone.path[-1] == pytest.approx((9, 7, 1.8)) and drone.heading == pytest.approx(90)


async def test_every_way_to_aim():
    drone = BoxWorld()
    runtime = Runtime(drone, FakeModel())
    for target, now in ((Heading(degrees=90), (90, 0)), (Tilt(degrees=-30), (90, -30)), ((-10, -5), (350, -5)),
                        (THING, (0, math.degrees(math.atan2(-4, 10))))):
        await runtime.aim(target)
        assert (drone.heading, drone.tilt) == pytest.approx(now)


async def test_a_program_flies_the_real_skills(sandbox):
    drone, said = BoxWorld(), []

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
    assert drone.position.north == pytest.approx(10)


async def test_the_worked_examples_are_fit_to_fly(sandbox):
    for _, example in EXAMPLES:
        (program,), start = BLOCK.findall(example), AIR if 'already flying' in example else GROUND
        assert await sandbox.check(program) == []
        rehearsals = await rehearse(sandbox, program, AIR.limits, start)
        assert problems(rehearsals) == [], program
        for case, drone, _ in rehearsals:  # a question comes where the thing is, and only "Stay here" keeps the drone there
            if drone.asked_at:
                assert drone.flying == case.endswith('last answer')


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
    assert problem in ' '.join(problems(await rehearse(sandbox, program, LIMITS, AIR)))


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
    summary = first_summary('Find it', GROUND)
    bad, good = Decision(description='', program='fnd("it")\n'), Decision(description='', program='done("ok", [], [])\n')
    model = FakeModel(decisions=(bad, good))
    written = await write_program(model, sandbox, summary, GROUND)
    assert written.decision == good and len(written.tries) == 2 and len(written.rehearsals) == 5
    again = model.asked[1][1]
    assert again.startswith(summary) and 'Name `fnd` used when not defined' in again and 'fnd("it")\n```' in again
    written = await write_program(FakeModel(decisions=(bad, bad, bad, good)), sandbox, summary, GROUND)
    assert written.decision is None and len(written.tries) == 3


async def test_the_model_is_asked_for_a_program(fake_ollama):
    seen = fake_ollama(lambda _: {'message': {'content': 'Looks.\n```python\nlook()\n```'}})
    assert (await LocalModel('m').decide('Request: look')).program == 'look()\n'
    assert seen[0]['options']['num_ctx'] == 4096 and 'format' not in seen[0]
    assert seen[0]['messages'][0]['role'] == 'system' and seen[0]['messages'][1]['content'] == 'Request: look'


async def test_the_program_takes_off_and_lands_itself(sandbox):
    drone = BoxWorld()
    drone.flying, drone.position = False, Point(north=0, east=0, up=0)
    result = await sandbox.run('take_off(4)\nhigh = state().position.up\nland()\ndone(f"{high} {state().flying}", [], [])', Runtime(drone, FakeModel()))
    assert result.event.note == '4.0 False' and drone.position.up == 0
    for program, start, problem in (('go_to(Point(1, 1, 5))', GROUND, 'take_off(height) comes first'),
                                    ('take_off(5)', AIR, 'already in the air')):
        assert problem in ' '.join(problems(await rehearse(sandbox, program + '\ndone("x", [], [])', LIMITS, start)))


def test_the_model_is_told_where_the_drone_is():
    assert 'on the ground at its start.' in first_summary('x', GROUND)
    away = AIR.model_copy(update={'position': Point(north=-3, east=4, up=5)})
    assert 'is already flying, 5 m up, 3 m south and 4 m east of its start.' in first_summary('x', away)


async def test_known_with_words_nothing_was_looked_for_by_is_refused(sandbox):
    look = 'take_off(6)\nfor heading in range(0, 360, 45):\n    aim((heading, -20))\n    find("blue kite")\n'
    end = 'reply = ask_user("Shall I come back?", ["Come back", "Stay here"])\nif reply.choice != "Stay here":\n    go_to(Point(0, 0, 6))\n    land()\ndone("Looked.", kites, [])'

    async def wrong(program):
        return ' '.join(problems(await rehearse(sandbox, program, Limits(geofence=FENCE))))
    early = await wrong('take_off(6)\nkites = known("kite")\n' + end)
    assert 'always empty before' in early and 'look_around(' in early
    assert 'known("blue kite")' in await wrong(look + 'kites = known("kite")\n' + end)
    assert 'known(' not in await wrong(look + 'kites = known("blue kite")\n' + end)
    assert 'known(' not in await wrong('take_off(6)\nkites = look_around("blue kite")\nkites = known("blue kite")\n' + end)


async def test_flying_on_after_landing_is_explained(sandbox):
    program = ('take_off(6)\ngo_to(Point(0, 0, 6))\nland()\nreply = ask_user("Shall I come back?", ["Come back", "Stay here"])\n'
               'if reply.choice != "Stay here":\n    go_to(Point(0, 0, 6))\n    land()\ndone("No kite.", [], [])')
    wrong = ' '.join(problems(await rehearse(sandbox, program, Limits(geofence=FENCE))))
    assert 'has already landed' in wrong and 'first line' not in wrong


async def test_a_program_that_lands_only_sometimes_goes_back(sandbox):
    program = 'if find("a"):\n    land()\ndone("x", [], [])'
    assert problems(await rehearse(sandbox, program, LIMITS, AIR)) == [
        'when there is nothing to find: it comes to done() without land() and is left in the air, but when there is one thing to find it lands; put land() on the line right before done(), not inside an if or else, or leave land() out if the user asked to stay up']


async def test_judge_takes_no_open_question(sandbox):
    program = 'things = find("a")\nif things:\n    judge("How tall is it?", things[0])\ndone("x", [], [])'
    assert 'no yes-or-no question' in problems(await rehearse(sandbox, program, LIMITS, AIR))[0]


def test_an_area_with_its_directions_the_other_way_round():
    assert corners(rectangle('5 to 15 m west', '10 to 20 m north')) == (10, 20, -15, -5)


async def test_the_drone_does_not_land_on_something_tall():
    runtime = Runtime(BoxWorld(), FakeModel())
    runtime.sightings.known = lambda what=None: [THING.model_copy(update={'north': 0})]
    with pytest.raises(Blocked, match='land beside it'):
        await runtime.land()
    runtime.sightings.known = lambda what=None: [THING, THING.model_copy(update={'north': 0, 'top_m': .1})]
    await runtime.land()


async def test_a_landing_after_done_goes_back(sandbox):
    bad = Decision(description='', program='done("x", [], [])\nland()\n')
    written = await write_program(FakeModel(decisions=(bad,) * 3), sandbox, 'x', AIR)
    assert 'never reached' in written.tries[0][1][0]


async def test_a_name_without_a_value_is_explained(sandbox):
    program = 'take_off(5)\ncars = find("car")\nif cars:\n    best = cars\nland()\ndone("x", best, [])\n'
    wrong = problems(await rehearse(sandbox, program, AIR.limits, GROUND))
    assert len(wrong) == 1 and 'best never got a value on this path; give it one at the top' in wrong[0]


async def test_an_unset_name_starts_empty_and_nothing_that_flies_is_added(sandbox):
    program = 'take_off(5)\ncars = find("car")\nif cars:\n    best = cars\nland()\ndone("x", best, [])\n'
    written = await write_program(FakeModel(decisions=(Decision(description='', program=program),)), sandbox, 'x', GROUND)
    assert written.decision.program == 'best = []\n' + program and len(written.tries) == 1


async def test_staying_up_when_nothing_is_found_is_taken_only_on_the_last_try_and_said(sandbox):
    program = 'take_off(5)\ncars = find("car")\nif cars:\n    land()\ndone("x", cars, [])\n'
    written = await write_program(FakeModel(decisions=(Decision(description='Looks.', program=program),) * 3), sandbox, 'x', GROUND)
    assert len(written.tries) == 3 and all('left in the air' in wrong[0] for _, wrong in written.tries)
    assert written.decision.description == 'Looks. If it finds nothing, it stays in the air.'
    assert written.decision.program == program


def test_the_examples_shown_fit_the_request():
    def shown(request, state=GROUND):
        return re.findall('^Request: (.*)', examples_for(first_summary(request, state)), re.M)
    assert shown('Look for a cat from 3 to 9 m north and 2 to 8 m east')[-1].startswith('Fly at 7 m and count')
    assert shown('Hover over the well')[-1].startswith('Hover')
    assert shown('Take a photo of the statue')[-1].startswith('Photograph')
    assert all(len(shown(r)) == 3 for r in ('x', 'Land', 'Find the cat', 'Tell me a story'))


async def test_hovering_for_ever_without_an_answer_goes_back(sandbox):
    program = 'take_off(5)\nif ask_user("Back?", ["Come back", "Stay here"]).choice == "Come back":\n    land()\ndone("x", [], [])\n'
    assert 'nobody may answer' in problems(await rehearse(sandbox, program, AIR.limits, GROUND))[0]


async def test_a_list_stands_for_its_surest_thing_where_one_belongs(sandbox):
    program = 'take_off(5)\ncars = find("car")\nif cars:\n    view_from(cars, 3, 0, 4)\n    for v in sweep(cars, 1.0):\n        go_to(v.point)\nland()\ndone("x", cars, [])\n'
    assert await sandbox.check(program) == []
    assert problems(await rehearse(sandbox, program, AIR.limits, GROUND)) == []
    empty = 'take_off(5)\njudge("Is it red?", find("car"))\nland()\ndone("x", [], [])\n'
    assert 'empty list' in problems(await rehearse(sandbox, empty, AIR.limits, GROUND))[0]


def test_a_program_without_its_fence_is_read_too():
    read = read_answer('It flies.\n\ntake_off(5)\ncars = find("car")\nif cars:\n    land()\ndone("x", cars, [])')
    assert read.description == 'It flies.' and read.program.startswith('take_off(5)\n') and read.program.endswith('done("x", cars, [])\n')
    for words in ('I cannot do that.', 'The answer = 3 is done.'):
        with pytest.raises(ValueError):
            read_answer(words)


async def test_only_the_real_reason_goes_back(sandbox):
    """A program that breaks before its land() was also told that land() comes after done(), and put the wrong thing right."""
    bad = Decision(description='', program='take_off(5)\nsweep(rectangle("5 to 9 m north", "5 to 9 m east"), 0.5, 15)\nland()\ndone("x", [], [])\n')
    written = await write_program(FakeModel(decisions=(bad,) * 3), sandbox, 'x', GROUND)
    assert len(written.tries[0][1]) == 1 and 'Leave the height out: sweep(area, 0.5)' in written.tries[0][1][0]


async def test_a_question_only_when_something_is_found_goes_back(sandbox):
    program = ('take_off(5)\ncars = find("car")\nif cars:\n    if ask_user("Back?", ["Come back", "Stay here"]).choice != "Stay here":\n'
               '        land()\ndone("x", cars, [])\n')
    assert 'after the if and else' in problems(await rehearse(sandbox, program, AIR.limits, GROUND))[0]


def test_a_second_try_has_room_for_the_last_program_so_it_is_shown_fewer_examples():
    first = first_summary('Find the cat', GROUND)
    again = f'{first}\n\nYour last program:\n```python\ntake_off(6)\n```\n\nIt cannot be flown:\n- line 1: wrong'
    count = lambda summary: len(re.findall('^Request: ', examples_for(summary), re.M))
    assert count(first) == 3 and count(again) == 2


async def test_a_warning_of_the_type_checker_is_no_reason_to_refuse_a_program(sandbox):
    assert await sandbox.check('p = None\nif p:\n    done("a", [], [])\ndone("x", [], [])\n') == []
    assert await sandbox.check('p = None\nif p:\n    done("a", [], [])\ndone(3, [], [])\n')  # a real error beside it still is


def test_the_rules_ask_for_a_short_program_with_one_ending():
    assert '35 lines' in RULES and 'once, after all the ifs' in RULES


async def test_a_list_wrapped_again_is_told_to_take_the_one_out_of_it(sandbox):
    program = 'take_off(5)\nman = find("man")\nman = max([man], key=lambda t: t.confidence)\ndone("x", man, [])\n'
    problems = await sandbox.check(program)
    assert problems and 'max(man, key' in problems[0] and 'not max([man]' in problems[0]


def test_the_examples_fit_a_drone_in_the_air_and_the_ending_asked_for():
    on_ground = examples_for('Request: Is the shed open?\nThe drone is on the ground at its start.')
    assert 'take_off(' in on_ground and 'ask_user(' in on_ground
    flying = examples_for('Request: Is the shed open?\nThe drone is already flying, 5 m up, over its start.')
    assert 'take_off(' not in flying and 'on the ground' not in flying
    for request in ('Is the shed open? Come back and land afterwards.', 'Look for a ball, then come back', 'Is the shed open? Land at the start.'):
        home = examples_for(f'Request: {request}\nThe drone is on the ground at its start.')
        assert 'Then come back and land.' in home and '\nland()\ndone(' in home and 'ask_user(' not in home.replace('without a question', '')


def test_a_request_that_is_no_job_is_shown_that_example_last():
    shown = examples_for('Request: What is the weather like today?\nThe drone is on the ground at its start.')
    assert shown.rindex('Request: Water the flowers.') == shown.rindex('Request: ')


async def test_what_was_found_before_is_known_from_the_start(sandbox):
    program = 'cars = known("box")\ngo_to(Point(north=cars[0].north, east=cars[0].east, up=8))\ndone("I am there", cars, [])'
    assert 'always empty' in problems(await rehearse(sandbox, program, LIMITS, AIR))[0]
    assert problems(await rehearse(sandbox, program, LIMITS, AIR, [THING])) == []
    assert 'always empty' in ''.join(problems(await rehearse(sandbox, program.replace('"box"', '"dog"'), LIMITS, AIR, [THING])))


def test_a_later_summary_says_what_is_known_and_shows_how_to_use_it():
    summary = next_summary('Fly to the box again', AIR, known=[THING, THING.model_copy(update={'id': 2, 'north': -3})],
                           before=['find a box'], programs=['It looked for a box. Ended: done.'], last='blocked: a wall', left='5 programs')
    assert summary.startswith('Request: Fly to the box again\nThe drone is already flying')
    assert 'known("box"): 2' in summary and '10 m north' in summary and '3 m south' in summary and 'a wall' in summary
    shown = examples_for(summary)
    assert shown.count('Request: ') == 2 and 'known(' in shown.split('Request: ')[-1] and 'take_off' not in shown


def test_a_lost_thing_of_the_users_own_shows_the_example_that_asks_which():
    assert 'search("umbrella", "mine")' in examples_for('Request: I lost my red toy car. Find it.\nThe drone is on the ground at its start.')


@pytest.mark.parametrize('body, after, wrong', [
    ('    cars = find("car")\n', 'if cars:\n    x = cars[0]\n', True),
    ('    cars = find("car")\n    if cars:\n        break\n', 'if cars:\n    x = cars[0]\n', False),
    ('    cars = find("car")\n', 'cars = known("car")\nif cars:\n    x = cars[0]\n', False),
    ('    find("car")\n', 'cars = known("car")\n', False),
    ('    cars = find("car")\n    n = len(cars)\n', 'x = 1\n', False)])
async def test_only_the_last_photo_of_a_turn_is_kept(sandbox, body, after, wrong):
    program = f'take_off(5)\ncars = []\nfor h in range(0, 360, 90):\n    aim((h, -15))\n{body}{after}land()\ndone("x", [], [])\n'
    written = await write_program(FakeModel([Decision(description='x', program=program)] * 3), sandbox, 'Request: x', GROUND)
    assert bool([w for _, tries in written.tries for w in tries if 'last photo' in w]) == wrong


@pytest.mark.parametrize('request_, about', [('Fly to the box again', True), ('Now the other one', True), ('Find the blue ball', False),
                                             ('Go over to the blue ball and tell me how big it is', False)])
def test_the_known_example_is_shown_only_for_things_that_are_known(request_, about):
    summary = next_summary(request_, AIR, known=[THING], before=['find a box'])
    assert ('the other haystack and' in examples_for(summary)) == ('known(' in summary) == about


async def test_a_program_may_look_in_known_first_and_then_search(sandbox):
    program = 'cars = known("car")\nif not cars:\n    aim((0, -10))\n    cars = find("car")\ndone("x", cars, [])'
    assert problems(await rehearse(sandbox, program, LIMITS, AIR)) == []


@pytest.mark.parametrize('said, meant', [
    ('It is 17 m north and -9 m east of the start.', 'It is 17 m north and 9 m west of the start.'), ('-3.5 m north, 2 m east', '3.5 m south, 2 m east'),
    ('-0 m north and 4 m east', '0 m north and 4 m east'), ('Tilted -9 degrees', 'Tilted -9 degrees')])
def test_directions_are_said_without_minus_signs(said, meant):
    from agent.report import without_minus
    assert without_minus(said) == meant


async def test_things_looked_for_by_two_names_are_two_things_in_a_rehearsal(sandbox):
    program = '''men = look_around("man")
benches = look_around("bench")
answer = "I did not find both."
if men and benches:
    answer = f"They are {distance(men[0], benches[0]):.1f} m apart."
done(answer, men + benches, [])
'''
    assert problems(await rehearse(sandbox, program, LIMITS, AIR)) == []
    assert 'same thing twice' in problems(await rehearse(sandbox, program.replace('benches[0]', 'men[0]'), LIMITS, AIR))[0]
