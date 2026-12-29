"""The mission manager on a fake drone with recorded programs: plan, fly, ask, redecide, report, stop."""
import asyncio
import math
import json
import re

from agent.answers import picked
from agent.manager import Busy, MissionManager
from agent.report import checked, numbers_not_in
from contracts.agent import Blocked, Decision, MissionRequest, Point, Seen, UserReply
from contracts.fakes import FakeDroneService, FakeModel
import numpy as np
from io import BytesIO
from PIL import Image
import pytest

BACK = 'reply = ask_user("Shall I come back?", ["Come back", "Stay here"])\nif reply.choice != "Stay here":\n    go_to(Point(north=0, east=0, up=6))\n    land()\n'
FIND = 'take_off(6)\naim((0, -20))\nfind("red car")\ncars = known("red car")\nanswer = "I found no red car."\n' \
       'if cars:\n    answer = f"I found {len(cars)} red cars."\n    go_to(Point(north=cars[0].north, east=cars[0].east, up=6))\n'
SEEK = FIND + BACK + 'done(answer, cars, [])\n'
WHICH = '''take_off(6)
aim((0, -20))
find("red car")
cars = known("red car")
answer = "I found no red car."
if cars:
    car = cars[0]
    choice = ask_user("Which one?", cars).choice
    if isinstance(choice, Sighting):
        car = choice
    answer = f"The car is {car.east:.1f} m east."
go_to(Point(north=0, east=0, up=6))
land()
done(answer, cars, [])
'''
HOME = 'go_to(Point(north=0, east=0, up=6))\nland()\ndone("I am back.", [], [])\n'
REPORT = 'found\nI found 2 red cars.'


def png(array):
    out = BytesIO()
    Image.fromarray(array).save(out, 'PNG')
    return out.getvalue()


def jpeg():
    out = BytesIO()
    Image.new('RGB', (1280, 720), (90, 140, 90)).save(out, 'JPEG')
    return out.getvalue()


def lawn(up=6.0, tilt=20.0):
    """The depth of open ground seen from `up` metres at `tilt` degrees down, with what stands 8 m away in front of it."""
    below = math.sin(math.radians(tilt)) + (np.arange(720) + .5 - 360) / 1108.5 * math.cos(math.radians(tilt))
    far = np.where(below > up / 30, up / np.maximum(below, up / 30), 0)
    depth = np.repeat(far[:, None], 1280, axis=1)
    depth[288:360, 256:384] = depth[288:360, 896:1024] = 8
    return png((depth * 1000).astype(np.uint16))


FILES = jpeg(), lawn()
TWO = Seen(answer={'objects': [{'bbox_2d': [200, 400, 300, 500], 'label': 'car'}, {'bbox_2d': [700, 400, 800, 500], 'label': 'car'}]},
           likelihoods=[.9, .8])
NONE = Seen(answer={'objects': []})


class Drone(FakeDroneService):
    def __init__(self):
        super().__init__()
        self.flying, self.position, self.files = False, Point(north=0, east=0, up=0), FILES
        self.blocked, self.minutes, self.path = 0, None, []

    async def fly(self, command):
        await asyncio.sleep(.003)
        if self.blocked:
            self.blocked -= 1
            raise Blocked('something is in the way')
        await super().fly(command)
        self.path.append((round(self.position.north), round(self.position.east)))

    async def state(self):
        state = await super().state()
        return state if self.minutes is None else state.model_copy(update={'minutes_left': self.minutes})


def says(*programs):
    return [Decision(description=f'Plan {n}.', program=p) for n, p in enumerate(programs, 1)]


class World:
    def __init__(self, folder, programs, sights=(TWO,), reports=(REPORT,) * 4, choices=(), **options):
        self.drone, self.messages = Drone(), []
        self.model = FakeModel(says(*programs), sights, reports, choices)
        self.folder = folder
        self.manager = MissionManager(self.drone, self.model, self.messages.append, folder, contact_s=.01, **options)

    async def start(self, request='find the red car'):
        return (await self.manager.start(MissionRequest(request=request))).id

    @property
    def now(self):
        return [m for m in self.messages if m.type == 'AGENT_UPDATE'][-1].data

    def asks(self):
        return [m.data for m in self.messages if m.type == 'ASK']

    async def until(self, reached, seconds=5):
        async with asyncio.timeout(seconds):
            while not reached():
                await asyncio.sleep(.005)

    async def ended(self, state='done'):
        await self.until(lambda: self.messages and self.now.ended_at)
        assert self.now.state == state, self.now
        return self.now

    async def asked(self, n=1):
        await self.until(lambda: len(self.asks()) >= n)
        return self.asks()[n - 1]

    def kinds(self):
        return [e.kind for e in self.now.events]


@pytest.fixture
async def world(tmp_path, monkeypatch):
    monkeypatch.setattr('agent.runtime.SIDES', 0)  # what is found is not looked at again here; tests/test_confirm.py does that
    made = []

    def make(*programs, **options):
        made.append(World(tmp_path, programs, **options))
        return made[-1]
    yield make
    for each in made:
        await each.manager.close()


async def test_a_mission_is_planned_flown_asked_and_reported(world):
    w = world(SEEK)
    id = await w.start()
    question = await w.asked()
    assert [o.label for o in question.options] == ['Come back', 'Stay here'] and w.now.state == 'asking'
    await w.manager.reply(UserReply(id=id, text='1'))
    ended = await w.ended()
    assert ended.report.startswith('found\nI found 2 red cars.') and not w.drone.flying
    assert len(ended.pictures) == 2
    states = list(dict.fromkeys(m.data.state for m in w.messages if m.type == 'AGENT_UPDATE'))
    assert states == ['planning', 'rehearsing', 'flying', 'asking', 'reporting', 'done']
    folder = w.folder / str(id)
    assert (folder / 'request.txt').read_text().strip() == 'find the red car' and 'find("red car")' in (folder / 'plan_1.py').read_text()
    assert (folder / 'report.md').read_text().strip() == ended.report
    assert [json.loads(line)['kind'] for line in (folder / 'events.jsonl').read_text().splitlines()] == w.kinds()
    assert all(w.manager.photo(p.image.rpartition('/')[2]).startswith(b'\xff\xd8') for p in ended.pictures)
    assert w.manager.photo('../1-1.jpg') is None and w.manager.photo('1-999.jpg') is None


async def test_which_one_is_asked_with_numbered_pictures(world):
    w = world(WHICH)
    id = await w.start()
    question = await w.asked()
    assert [o.n for o in question.options] == [1, 2] and all(o.image for o in question.options)
    assert w.manager.photo(question.options[1].image.rpartition('/')[2])
    await w.manager.reply(UserReply(id=id, text='number 2'))
    await w.ended()
    assert not [c for c, _ in w.model.asked if c == 'choose']  # plain numbers need no model
    east = w.manager.skills.sightings.known('red car')[1].east
    assert f'{east:.1f} m east' in (w.folder / str(id) / 'record.txt').read_text()


async def test_nobody_answers(world):
    w = world(SEEK, longest_wait_s=.1)
    await w.start()
    ended = await w.ended()
    assert not w.drone.flying and any(e.kind == 'answered' and 'nobody' in e.note.lower() for e in ended.events)


async def test_words_that_fit_no_option_are_asked_about_once_more(world):
    w = world(SEEK, choices=('unclear', 2))
    id = await w.start()
    await w.asked()
    await w.manager.reply(UserReply(id=id, text='hmm'))
    assert 'hmm' in (await w.asked(2)).question
    await w.manager.reply(UserReply(id=id, text='do not move'))
    await w.ended()
    assert w.drone.flying


async def test_a_new_command_as_the_answer_is_flown_from_where_the_drone_is(world):
    w = world(SEEK, 'cars = known("red car")\ngo_to(Point(north=cars[1].north, east=cars[1].east, up=7))\ndone("I am over the other car.", cars, [])\n',
              choices=('new',))
    id = await w.start()
    await w.asked()
    before = list(w.drone.path)
    await w.manager.reply(UserReply(id=id, text='fly to the other car'))
    ended = await w.ended()
    assert (0, 0) not in w.drone.path[len(before):] and w.drone.flying  # it did not go home first
    assert ended.request == 'fly to the other car' and [p.state for p in ended.programs] == ['stopped', 'done']
    record = (w.folder / str(id) / 'record.txt').read_text()
    assert 'Shall I come back' not in record  # that belongs to the command before
    summary = w.model.asked[[c for c, _ in w.model.asked].index('choose') + 1][1]
    assert summary.startswith('Request: fly to the other car\nThe drone is already flying') and 'known("red car")' in summary


async def test_a_new_mission_starts_where_the_last_one_stayed_and_knows_what_it_found(world):
    w = world(SEEK, 'cars = known("red car")\ndone(f"There are {len(cars)} cars.", cars, [])\n')
    id = await w.start()
    await w.asked()
    await w.manager.reply(UserReply(id=id, text='stay here'))
    await w.ended()
    assert w.drone.flying
    contacts, state = 0, w.drone.state

    async def counted():
        nonlocal contacts
        contacts += 1
        return await state()
    w.drone.state = counted
    await asyncio.sleep(.1)
    assert contacts > 2  # without a sign of life the supervisor would bring it home
    assert await w.start('how many cars are there') == id + 1
    await w.until(lambda: w.now.id == id + 1 and w.now.ended_at)
    assert w.now.state == 'done' and len(w.now.pictures) == 2


async def test_the_record_leaves_out_what_an_earlier_command_found(world):
    w = world(SEEK, 'balls = find("ball")\ndone("No ball.", balls, [])\n', choices=('new',), sights=(TWO, NONE), reports=('not found\nI saw no ball.',))
    id = await w.start()
    await w.asked()
    await w.manager.reply(UserReply(id=id, text='find the ball'))
    await w.ended()
    record = (w.folder / str(id) / 'record.txt').read_text()
    assert 'red car' not in record and 'Found: nothing' in record and '1 photos taken' in record


async def test_something_in_the_way_leads_to_a_new_program(world):
    w = world(SEEK, HOME)
    w.drone.blocked = 1
    await w.start()
    ended = await w.ended()
    assert [p.state for p in ended.programs] == ['failed', 'done'] and 'blocked' in w.kinds()
    assert 'something is in the way' in w.model.asked[2][1]


async def test_the_same_program_after_the_same_event_is_refused(world):
    w = world(SEEK, SEEK.replace('take_off(6)\n', ''), SEEK.replace('take_off(6)\n', ''), HOME, sights=(TWO,) * 3)
    w.drone.blocked = 2
    await w.start()
    await w.ended()
    assert any('flown already' in question for call, question in w.model.asked if call == 'decide')


async def test_a_failed_mission_brings_the_drone_home(world):
    w = world(SEEK, 'nonsense(', 'nonsense(', 'nonsense(')
    w.drone.blocked = 1
    await w.start()
    ended = await w.ended('failed')
    assert not w.drone.flying and w.drone.path[-1] == (0, 0) and ended.report.startswith('could not tell\n')


async def test_a_request_with_no_plan_leaves_a_waiting_drone_where_it_is(world):
    w = world('nonsense(', 'nonsense(', 'nonsense(')
    w.drone.flying, w.drone.position = True, Point(north=9, east=0, up=5)
    await w.start()
    await w.ended('failed')
    assert w.drone.flying and w.drone.path == []


async def test_all_programs_used_up_brings_the_drone_home(world):
    from contracts.agent import Budgets
    w = world('take_off(5)\ncheckpoint("look elsewhere")\n', 'move(1, 0, 0)\ncheckpoint("again")\n', budgets=Budgets(programs=2))
    await w.start()
    await w.ended('failed')
    assert not w.drone.flying and 'limit_used' in w.kinds()


async def test_the_photo_budget_ends_the_mission_at_home(world):
    from contracts.agent import Budgets
    w = world('take_off(5)\nfor h in range(0, 360, 45):\n    aim((h, -20))\n    find("red car")\nland()\ndone("x", [], [])\n',
              sights=(TWO,) * 9, budgets=Budgets(photos=3))
    await w.start()
    ended = await w.ended('failed')
    assert not w.drone.flying and 'limit_used' in w.kinds() and w.drone.photos == 3 and ended.pictures


async def test_little_battery_leads_to_a_new_program_once(world):
    w = world('take_off(5)\nfor n in range(30):\n    move(0.1, 0, 0)\n    aim((n, 0))\nland()\ndone("x", [], [])\n', HOME)
    await w.start()
    await w.until(lambda: len(w.drone.path) > 3)
    w.drone.minutes = 1.5
    await w.ended()
    assert w.kinds().count('battery_low') == 1


async def test_at_the_return_level_only_the_report_is_written(world):
    w = world('take_off(5)\nfor n in range(40):\n    move(0.1, 0, 0)\n    aim((n, 0))\nland()\ndone("x", [], [])\n')
    await w.start()
    await w.until(lambda: len(w.drone.path) > 3)
    w.drone.minutes = 0
    await w.ended('failed')
    assert 'battery_return' in w.kinds() and [c for c, _ in w.model.asked].count('decide') == 1


async def test_stop_acts_while_the_model_is_thinking(world):
    w = world(SEEK)
    thinking = asyncio.Event()

    async def forever(summary, attempt=0):
        thinking.set()
        await asyncio.sleep(100)
    w.model.decide = forever
    id = await w.start()
    await thinking.wait()
    with pytest.raises(Busy):
        await w.start()
    async with asyncio.timeout(.2):
        await w.manager.stop('Stopped by the operator')
    assert w.now.state == 'stopped' and w.now.report and not w.manager.busy
    with pytest.raises(ValueError):
        await w.manager.reply(UserReply(id=id, text='go on'))


async def test_a_message_during_the_flight_ends_the_program_at_its_next_skill(world):
    w = world('take_off(5)\nfor n in range(40):\n    move(0.1, 0, 0)\n    aim((n, 0))\nland()\ndone("x", [], [])\n', HOME)
    id = await w.start()
    await w.until(lambda: len(w.drone.path) > 2)
    await w.manager.reply(UserReply(id=id, text='come home please'))
    ended = await w.ended()
    assert 'user_message' in w.kinds() and ended.request == 'come home please' and len(w.drone.path) < 40


async def test_questions_are_limited(world):
    from contracts.agent import Budgets
    w = world('take_off(5)\nfor q in ["a?", "b?"]:\n    ask_user(q, ["x"])\nland()\ndone("x", [], [])\n', budgets=Budgets(questions=1),
              longest_wait_s=.05)
    await w.start()
    await w.ended()
    assert len(w.asks()) == 1


async def test_a_page_that_connects_late_gets_the_open_question(world):
    w = world(SEEK)
    assert w.manager.current() == []
    await w.start()
    await w.asked()
    assert [m.type for m in w.manager.current()] == ['AGENT_UPDATE', 'ASK']


async def test_numbers_go_on_after_a_restart(world, tmp_path):
    (tmp_path / '7').mkdir()
    w = world('done("I cannot water flowers.", [], [])\n')
    assert await w.start('water the flowers') == 8
    assert (await w.ended()).report.startswith('not done\nI cannot water flowers.')
    assert w.manager.report(8).answer == 'not done' and w.manager.report(99) is None


@pytest.mark.parametrize('text, n', [
    ('2', 2), ('number 1', 1), ('#2.', 2), ('the second one', 2), ('last', 2), ('Stay here', 2), ('come back!', 1), ('yes', 1),
    ('no thanks', 2), ('yes, come back', 1), ('ok please come back now', 1), ('No, stay here please.', 2),
    ('yes, go to the van', None), ("don't come back", None), ('3', None), ('go 2 m up', None), ('look for a blue ball', None), ('no, look for the dog', None)])
def test_plain_answers_need_no_model(text, n):
    assert picked(text, ['Come back', 'Stay here']) == n


RECORD = 'Request: count the cars\nFound: 3 red cars\n- 12.4 m north, 4.0 m east\n8 photos taken'


@pytest.mark.parametrize('text, wrong', [
    ('I found 3 red cars, 12 m north.', []), ('I found three cars.', []), ('I found 4 red cars.', ['4']), ('It is 13 m north.', ['13']),
    ('I found eight cars.', ['eight']), ('It is 12.4 m north and 4 m east.', []), ('I took 8 photos.', [])])
def test_numbers_that_are_not_in_the_record(text, wrong):
    assert numbers_not_in(text, RECORD) == wrong


def test_a_report_needs_an_answer_first():
    assert checked('Found\n\nI found 3 cars.', RECORD, True) == ('found', 'I found 3 cars.')
    for bad in ('I found 3 cars.', 'found', 'found\nI found 5 cars.', ''):
        with pytest.raises(ValueError):
            checked(bad, RECORD, True)
    with pytest.raises(ValueError):
        checked('found\nIt is there.', RECORD, False)  # nothing was found
