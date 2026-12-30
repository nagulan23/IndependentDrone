"""What was found is looked at again from three sides before known() hands it to a program, in a made-up world of boxes."""
from agent.runtime import Runtime
from box_world import box, BoxModel, BoxWorld
from contracts.agent import Seen
import pytest

CAR = box(20, 0, 1.5, 2.5, 1.2)
OTHER = box(20, 12, 1.5, 2.5, 1.2)


class Judges(BoxModel):
    """Boxes as before; to each question about a close-up the next of `answers`, 'yes' when they are used up. Its own words
    for the thing agree with the answer, unless the answer says what they are: ('yes', 'different')."""

    def __init__(self, drone, *wanted, answers=()):
        super().__init__(drone, *wanted)
        self.answers, self.questions = list(answers), []

    async def compare(self, wanted, seen):
        return seen.split(',')[0]

    async def see(self, image, question, schema):
        if 'objects' in schema['properties']:
            return await super().see(image, question, schema)
        self.questions.append(question)
        fits = self.answers.pop(0) if self.answers else 'yes'
        fits, kin = fits if isinstance(fits, tuple) else (fits, {'yes': 'same', 'no': 'different'}.get(fits, 'could be'))
        return Seen(answer={'name': kin, 'colour': 'red', 'reason': 'test', 'answer': fits})


def flying(*wanted, answers=(), world=()):
    drone = BoxWorld(*wanted, *world, at=(0, 0, 6))
    drone.heading, drone.tilt = 0.0, -15
    model = Judges(drone, *wanted, answers=answers)
    runtime = Runtime(drone, model, tell=(told := []).append)
    return drone, runtime, model, told


async def test_a_thing_that_every_side_shows_to_be_right_is_kept_after_three_looks():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('red toy car')
    before = drone.photos
    assert [s.north for s in await runtime.known('red toy car')] == pytest.approx([20], abs=1)
    assert drone.photos - before == 3 and len(model.questions) == 3 and not told
    assert 'red toy car' in model.questions[0]


async def test_a_thing_that_most_sides_show_to_be_wrong_is_dropped_and_the_user_is_told():
    """The blue car of the first flight: boxed as red once, and every other look said it is not."""
    drone, runtime, model, told = flying(CAR, answers=['no', 'no', 'yes'])
    await runtime.find('red toy car')
    assert await runtime.known('red toy car') == []
    assert len(told) == 1 and 'red toy car' in told[0] and 'not' in told[0].lower()
    assert runtime.sightings.known() == []


async def test_a_side_where_it_is_not_found_again_counts_against_it():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('red toy car')

    def gone(place):
        if place[0] > 1:
            runtime.model.wanted.clear()
    drone.on_the_way = gone
    assert await runtime.known('red toy car') == [] and told


async def test_a_look_that_cannot_tell_counts_neither_way():
    drone, runtime, model, told = flying(CAR, answers=['unsure', 'yes', 'no'])
    await runtime.find('red car')
    assert len(await runtime.known('red car')) == 1 and not told


async def test_a_yes_that_the_models_own_words_contradict_does_not_outweigh_a_no():
    drone, runtime, model, told = flying(CAR, answers=[('yes', 'different'), ('yes', 'different'), 'no'])
    await runtime.find('red toy car')
    assert await runtime.known('red toy car') == [] and told


async def test_each_thing_is_looked_at_once():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('red toy car')
    await runtime.known('red toy car')
    before = drone.photos
    assert len(await runtime.known('red toy car')) == 1 and drone.photos == before


async def test_without_a_description_or_in_the_air_nothing_is_flown():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('red toy car')
    before = drone.photos
    assert len(await runtime.known()) == 1 and drone.photos == before
    drone.flying = False
    assert len(await runtime.known('red toy car')) == 1 and drone.photos == before


async def test_sides_that_cannot_be_reached_are_left_out_and_what_is_left_decides():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('red toy car')
    drone.no_way = lambda place: place[0] > 17.5  # the sides beyond the car
    assert len(await runtime.known('red toy car')) == 1
    assert 1 <= len(model.questions) < 3


async def test_two_things_are_each_decided_alone():
    drone, runtime, model, told = flying(CAR, OTHER, answers=['yes', 'yes', 'yes', 'no', 'no', 'no'])
    await runtime.find('red toy car')
    kept = await runtime.known('red toy car')
    assert len(kept) == 1 and len(told) == 1


async def test_sizes_that_differ_a_lot_are_said_to_the_user():
    small, large = box(20, 0, .4, .4, .3), box(20, 12, 4, 4, 1.3)
    drone, runtime, model, told = flying(small, large)
    await runtime.find('red toy car')
    assert len(await runtime.known('red toy car')) == 2
    assert any('across' in t and 'differ' in t for t in told)


async def test_known_stops_looking_again_when_its_time_is_up_and_leaves_the_rest_for_the_next_call(monkeypatch):
    north, east = box(15, 0, 1.5, 2.5, 1.2), box(0, 15, 2.5, 1.5, 1.2)
    drone, runtime, model, told = flying(north, east)
    await runtime.look_around('thing')
    monkeypatch.setattr('agent.runtime.LOOK_AGAIN_S', 0)
    before = drone.photos
    assert len(await runtime.known('thing')) == 2 and drone.photos == before and not runtime.checked
    monkeypatch.setattr('agent.runtime.LOOK_AGAIN_S', 1000)
    assert len(await runtime.known('thing')) == 2 and runtime.checked and drone.photos > before


async def test_looking_all_round_finds_what_is_in_every_direction_and_each_thing_once():
    north, east, south = box(15, 0, 1.5, 2.5, 1.2), box(0, 15, 2.5, 1.5, 1.2), box(-15, 0, 1.5, 2.5, 1.2)
    drone, runtime, model, told = flying(north, east, south, world=(box(0, -15, 1.5, 2.5, 1.2),))
    found = await runtime.look_around('thing')
    assert sorted((round(s.north), round(s.east)) for s in found) == [(-15, 0), (0, 15), (15, 0)]
    assert drone.photos >= 8 and len({s.id for s in found}) == 3
    assert await flying()[1].look_around('thing') == []


async def test_the_first_side_that_is_sure_settles_it_and_one_that_cannot_tell_goes_on_to_the_next():
    drone, runtime, model, told = flying(CAR)
    await runtime.find('car')
    before = drone.photos
    assert len(await runtime.known('car')) == 1 and drone.photos - before == 1 and len(model.questions) == 1  # the first side said yes
    drone, runtime, model, told = flying(CAR, answers=['unsure', 'unsure', 'no'])
    await runtime.find('car')
    before = drone.photos
    assert await runtime.known('car') == [] and drone.photos - before == 3 and len(told) == 1  # two sides could not tell, the third said no
