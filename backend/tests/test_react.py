"""search(): the drone goes on while the model judges, and what it finds decides what it does next (made-up world of boxes)."""
import pytest

from box_world import box
from test_confirm import flying
from test_overlap import slow, THINGS

NORTH, EAST, SOUTH, WEST = THINGS[0], THINGS[1], THINGS[2], box(0, -15, 1.5, 2.5, 1.2)


class Asked:
    def __init__(self, *replies):
        self.replies, self.questions = list(replies), []

    async def __call__(self, question, options, wait_s):
        from contracts.agent import Reply
        self.questions.append((question, options))
        return self.replies.pop(0) if self.replies else Reply()


def with_asking(runtime, *replies):
    runtime.ask = Asked(*replies)
    return runtime.ask


async def test_all_looks_through_every_view_even_when_the_first_is_clear():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    result = await runtime.search('thing', 'all')
    assert result.stopped == 'finished' and result.left == 0 and len(result.things) == 4 and drone.photos >= 8
    assert not model.questions  # no checks in the turn: known() does them afterwards


async def test_first_stops_at_the_first_clear_match_and_does_not_finish_the_turn():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and result.left > 0 and drone.photos < 8
    assert len(result.things) >= 1 and round(result.things[0].north) == 15  # the one in the first view comes first
    assert len(model.questions) >= 1


async def test_a_maybe_gets_a_closer_look_and_the_first_side_that_says_yes_ends_the_search(monkeypatch):
    monkeypatch.setattr('agent.runtime.AHEAD', 0)  # one judging at a time, so that the answers come in the order of the story
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST, answers=[('yes', 'different'), 'yes'])
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and round(result.things[0].north) == 15
    assert len(model.questions) == 2  # the wide check, one closer side
    assert result.things[0].id in runtime.checked


async def test_a_maybe_that_a_closer_side_calls_no_is_dropped_and_the_search_goes_on(monkeypatch):
    monkeypatch.setattr('agent.runtime.AHEAD', 0)
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST, answers=[('yes', 'different'), 'no', 'yes'])
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and round(result.things[0].east) == 15  # the second thing, not the first
    assert all(not (round(t.north) == 15 and abs(t.east) < 5) for t in result.things)


async def test_a_wide_no_drops_the_find_without_flying():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST, answers=['no', 'no', 'no', 'no'])
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'finished' and result.things == [] and result.left == 0


async def test_mine_asks_and_that_is_it_ends_the_search():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    asked = with_asking(runtime)
    asked.replies.append(None)  # set below: the answer names the sighting that was offered

    async def says_that_is_it(question, options, wait_s):
        from contracts.agent import Reply
        asked.questions.append((question, options))
        return Reply(choice=options[0])
    runtime.ask = says_that_is_it
    result = await runtime.search('thing', 'mine')
    assert result.stopped == 'early' and len(asked.questions) == 1 and drone.photos < 8
    assert [str(o) for o in asked.questions[0][1][1:]] == ['Keep looking', 'Come home']


async def test_keep_looking_goes_on_with_the_views_left_and_does_not_offer_the_same_thing_again():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    from contracts.agent import Reply
    asked = with_asking(runtime, Reply(choice='Keep looking'), Reply(choice='Keep looking'))
    seen_before = []

    async def ask(question, options, wait_s):
        seen_before.append(options[0].id)
        return await asked(question, options, wait_s)
    runtime.ask = ask
    result = await runtime.search('thing', 'mine')
    assert len(set(seen_before)) == len(seen_before)  # each thing is offered once
    assert result.stopped == 'finished' and result.left == 0
    assert all(t.id not in seen_before[:2] for t in result.things)  # those the user turned down are not reported


async def test_come_home_ends_the_search_with_that_said():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    from contracts.agent import Reply
    with_asking(runtime, Reply(choice='Come home'))
    result = await runtime.search('thing', 'mine')
    assert result.stopped == 'home' and result.left > 0


async def test_no_answer_keeps_the_find_and_goes_on():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    with_asking(runtime)  # nobody answers
    result = await runtime.search('thing', 'mine')
    assert result.stopped == 'finished' and len(result.things) == 4


async def test_the_drone_is_back_on_the_spot_for_the_next_view_after_a_closer_look():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST, answers=[('yes', 'different'), 'no'])
    await runtime.search('thing', 'all')
    result = await runtime.search('thing', 'first')
    assert result.stopped in ('early', 'finished')
    # every aimed view was taken from the start spot: its position when photos were taken for turning views
    spots = {(round(l.position.north), round(l.position.east)) for l in runtime.looks.values()}
    assert (0, 0) in spots


async def test_what_is_asked_for_is_checked():
    drone, runtime, model, told = flying(NORTH)
    with pytest.raises(ValueError):
        await runtime.search('thing', 'soon')
    with pytest.raises(ValueError):
        await runtime.search('thing', 'first', [])


async def test_a_find_that_stays_a_maybe_is_kept_apart_from_the_answers(monkeypatch):
    monkeypatch.setattr('agent.runtime.AHEAD', 0)
    drone, runtime, model, told = flying(NORTH, answers=[('yes', 'different'), 'unsure', 'unsure', 'unsure'])
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'finished' and result.things == [] and [round(t.north) for t in result.unsure] == [15]


async def test_a_no_about_a_few_pixels_gets_a_closer_look_before_the_find_is_dropped(monkeypatch):
    monkeypatch.setattr('agent.runtime.AHEAD', 0)
    drone, runtime, model, told = flying(box(15, 0, .4, .4, .3), answers=['no', 'yes'])
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and len(model.questions) == 2


async def test_a_find_is_checked_before_the_photos_that_wait_for_the_model():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    order = []
    see = model.see

    async def noting(image, question, schema):
        order.append('boxes' if 'objects' in schema['properties'] else 'check')
        return await see(image, question, schema)
    model.see = noting
    await runtime.search('thing', 'first')
    assert order.index('check') <= 3, order  # the first find is checked before more than two photos are judged


async def test_the_model_takes_the_questions_by_priority_and_then_in_order():
    import asyncio
    from agent.eyes import Turns
    turns, order = Turns(), []

    async def ask(name, priority, hold=0):
        async with turns(priority):
            order.append(name)
            await asyncio.sleep(hold)
    first = asyncio.create_task(ask('first', 1, .05))
    await asyncio.sleep(0)
    rest = [asyncio.create_task(ask(n, p)) for n, p in (('photo a', 1), ('photo b', 1), ('check', 0), ('photo c', 1))]
    await asyncio.gather(first, *rest)
    assert order == ['first', 'check', 'photo a', 'photo b', 'photo c']
    cancelled = asyncio.create_task(ask('gone', 0, 1))
    await asyncio.sleep(0)
    waiting = asyncio.create_task(ask('waits', 0))
    await asyncio.sleep(0)
    cancelled.cancel()
    await asyncio.gather(cancelled, return_exceptions=True)
    await asyncio.wait_for(waiting, 1)  # a turn that was cancelled does not block the next
    assert not turns.busy and not turns.waiting


async def test_a_check_that_comes_back_in_the_middle_of_a_move_ends_the_search_without_finishing_it():
    import asyncio
    import time
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    aim = drone.aim

    async def slow_aim(command):
        await asyncio.sleep(.6)
        await aim(command)
    drone.aim = slow_aim
    began = time.monotonic()
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and drone.photos <= 2 and time.monotonic() - began < 1.6  # a second turn of 0.6 s is not waited for


async def test_what_was_not_checked_when_the_search_ended_is_unsure_and_not_an_answer():
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    result = await runtime.search('thing', 'first')
    assert result.stopped == 'early' and all(t.id != result.things[0].id for t in result.unsure)
    assert all(t.id not in {u.id for u in result.unsure} for t in result.things)


async def test_a_find_that_was_refused_is_not_checked_again_when_it_is_found_again(monkeypatch):
    monkeypatch.setattr('agent.runtime.AHEAD', 0)
    drone, runtime, model, told = flying(NORTH, answers=['no', 'no', 'no'])
    await runtime.search('thing', 'first')
    asked = len(model.questions)
    again = await runtime.search('thing', 'first')
    assert again.things == [] and len(model.questions) == asked  # nothing was asked about it again


async def test_a_move_under_way_is_stopped_when_the_search_fails():
    import asyncio
    drone, runtime, model, told = flying(NORTH, EAST, SOUTH, WEST)
    see, calls = model.see, []

    async def breaks(image, question, schema):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError('the model did not answer')
        return await see(image, question, schema)
    model.see = breaks
    aims = []
    aim = drone.aim

    async def slow_aim(command):
        await asyncio.sleep(.3)
        aims.append(command)
        await aim(command)
    drone.aim = slow_aim
    with pytest.raises(RuntimeError):
        await runtime.search('thing', 'first')
    taken = len(aims)
    await asyncio.sleep(.8)
    assert len(aims) == taken  # nothing goes on turning after the search has failed


@pytest.mark.asyncio
async def test_a_photo_refused_for_not_holding_still_is_asked_for_again():
    from agent.runtime import Runtime
    from contracts.agent import Lost, SkillError

    class Drone:
        def __init__(self, fails, reason):
            self.fails, self.reason, self.asked = fails, reason, 0

    async def tries(fails, reason):
        calls = []

        async def fake_look(self):
            calls.append(1)
            if len(calls) <= fails:
                raise Lost(reason)
            return type('P', (), {'id': 'x'})()

        import agent.eyes as eyes
        original = eyes.Eyes.look
        eyes.Eyes.look = fake_look
        try:
            runtime = Runtime.__new__(Runtime)
            runtime.pilot = type('Pi', (), {'saw': lambda *a: None})()
            runtime.looks = {'x': 0}
            runtime.depths = {'x': 0}
            try:
                await runtime.look()
                return len(calls), None
            except SkillError as error:
                return len(calls), error.reason
        finally:
            eyes.Eyes.look = original

    assert await tries(2, 'the drone or its camera does not hold still') == (3, None)
    assert (await tries(5, 'the drone or its camera does not hold still'))[0] == 3
    assert await tries(5, 'the battery is low') == (1, 'the battery is low')


@pytest.mark.asyncio
async def test_the_model_that_sees_is_warmed_while_the_drone_takes_off():
    from agent.model import LocalModel
    asked = []

    async def chat(self, name, prompt, **options):
        asked.append((name, prompt))
        return '', None

    model = LocalModel('qwen3.5:4b')
    original = LocalModel._chat
    LocalModel._chat = chat
    try:
        await model.warm()
        assert asked == [('qwen3.5:4b', 'ok')]
        asked.clear()
        await LocalModel('gemini/some-model').warm()
        assert asked == []  # a cloud model needs no loading
    finally:
        LocalModel._chat = original
