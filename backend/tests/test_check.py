import asyncio
from io import BytesIO

from PIL import Image
import pytest

from agent.check import judged, result
from agent.eyes import Eyes, OUTLINE
from agent.model import LocalModel
from contracts.agent import Seen


def test_a_yes_needs_a_name_and_a_colour_that_fit():
    assert judged('red toy car', 'toy car', 'red', 'yes') == 'clear'
    assert judged('coconut tree', 'coconut palm tree', 'green', 'yes') == 'clear'
    assert judged('blue ball', 'red ball', 'red', 'yes') == 'no'  # a yes that the model's own colour contradicts: another side does not change a colour
    assert judged('coconut tree', 'stylized tree', 'green', 'yes') == 'maybe'
    assert judged('red toy car', 'blue car', 'blue', 'yes') == 'no'
    assert judged('red car', 'car', 'red and blue', 'yes') == 'clear'  # a car with two colours has the one asked for
    assert judged('red car', 'car', 'dark', 'yes') == 'maybe'  # a colour that is no colour word settles nothing


def test_a_near_name_is_a_reason_to_look_again_not_to_drop():
    assert judged('white van', 'white truck', 'white', 'yes') == 'maybe'
    assert judged('white van', 'white truck', 'white', 'no') == 'no'  # it says no and names another thing
    assert judged('coconut tree', 'palm tree', 'green', 'no') == 'no'
    assert judged('red car', 'red car', 'red', 'no') == 'maybe'  # it contradicts itself
    assert judged('red car', 'red car', 'red', 'unsure') == 'maybe'


def test_plurals_colour_spelling_and_empty_wishes():
    assert judged('red cars', 'red car', 'red', 'yes') == 'clear'
    assert judged('grey car', 'car', 'gray', 'yes') == 'clear'
    assert judged('', 'car', 'red', 'yes') == 'maybe'


def test_other_words_for_the_same_thing_fit_too():
    assert judged('blue ball', 'sphere', 'blue', 'yes', 'same') == 'clear'
    assert judged('coconut tree', 'palm tree', 'green', 'no', 'same') == 'maybe'  # it contradicts itself
    for meaning in ('could be', 'different'):
        assert judged('red car', 'object', 'red', 'yes', meaning) == 'maybe'
        assert judged('red car', 'object', 'red', 'no', meaning) == 'no'
    assert judged('blue ball', 'sphere', 'blue', 'unsure', 'same') == 'maybe'


def test_a_toy_is_only_clear_at_the_size_of_one():
    assert judged('red toy car', 'red car', 'red', 'yes', size_m=.4) == 'clear'
    assert judged('red toy car', 'red toy car', 'red', 'yes', size_m=4.0) == 'no'  # a full-size car: no side shows it to be a toy
    assert judged('red car', 'red car', 'red', 'yes', size_m=4.0) == 'clear'
    assert judged('red toy car', 'red toy car', 'red', 'yes', 'same', size_m=4.0) == 'no'


def test_a_bad_answer_becomes_a_maybe():
    check = result('red car', {'name': 'car', 'colour': 'red', 'answer': 'perhaps'})
    assert check.verdict == 'maybe' and check.answer == 'unsure'


class Model:
    def __init__(self, answer, meaning=None):
        self.answer, self.meaning, self.asked, self.compared = answer, meaning, [], []

    async def compare(self, wanted, seen):
        self.compared.append((wanted, seen))
        return self.meaning

    async def see(self, image, question, schema):
        self.asked.append((image, question))
        return Seen(answer=self.answer)


class Thing:
    photo, id, size_m, recess_m = '1', 1, .4, None


def looking(model):
    data = BytesIO()
    Image.new('RGB', (400, 300), (30, 120, 30)).save(data, 'JPEG')
    eyes = Eyes(None, model)
    eyes.pictures['1'] = data.getvalue()
    eyes.sightings = type('S', (), {'best': lambda self, id: {'photo': '1', 'box': (100, 100, 200, 180)}})()
    return eyes


def test_the_meaning_is_asked_once_and_only_when_the_words_do_not_settle_it():
    model = Model({'name': 'Sphere', 'colour': 'blue', 'reason': '', 'answer': 'yes'}, 'same')
    eyes = looking(model)
    assert [asyncio.run(eyes.check('blue ball', Thing())).verdict for _ in range(2)] == ['clear', 'clear']
    assert model.compared == [('blue ball', 'sphere, blue')]
    model.answer = {**model.answer, 'answer': 'unsure'}
    assert asyncio.run(eyes.check('ball', Thing())).verdict == 'maybe' and len(model.compared) == 1


def test_the_question_gives_the_measured_size_but_not_what_was_found():
    model = Model({'name': 'car', 'colour': 'red', 'reason': '', 'answer': 'yes'})
    asyncio.run(looking(model).check('red car', Thing()))
    assert '0.4 m across' in model.asked[0][1] and 'cut out around' not in model.asked[0][1]


def test_a_measurement_of_the_find_can_be_checked_instead_of_its_best_photo():
    model = Model({'name': 'car', 'colour': 'red', 'reason': '', 'answer': 'yes'})
    eyes = looking(model)
    eyes.sightings = None
    assert asyncio.run(eyes.check('red car', Thing(), {'photo': '1', 'box': (10, 10, 60, 60)})).verdict == 'clear'


async def test_the_model_that_sees_compares_the_words(fake_ollama, monkeypatch):
    monkeypatch.setenv('AGENT_MODEL', 'planner')
    monkeypatch.setenv('AGENT_VISION_MODEL', 'eyes')
    asked = fake_ollama(lambda _: {'message': {'content': '{"answer": "could be"}'}})
    assert await LocalModel().compare('coconut tree', 'tree, green') == 'could be'
    said = asked[0]['messages'][0]['content']
    assert asked[0]['model'] == 'eyes' and 'coconut tree' in said and 'tree, green' in said


@pytest.mark.parametrize('content, meaning', [('{"answer": ', 'could be'), ('{"answer": "maybe"}', 'could be'), ('```json\n{"answer": "same"}\n```', 'same')])
async def test_an_answer_that_cannot_be_read_could_be_the_same(content, meaning, fake_ollama):
    fake_ollama(lambda _: {'message': {'content': content}})
    assert await LocalModel('m').compare('car', 'red thing') == meaning


def test_the_find_is_outlined_and_asked_in_one_call():
    model = Model({'name': 'toy car', 'colour': 'red', 'reason': 'a car', 'answer': 'yes'})
    check = asyncio.run(looking(model).check('red toy car', Thing()))
    assert check.verdict == 'clear' and len(model.asked) == 1 and not model.compared
    picture = Image.open(BytesIO(model.asked[0][0])).convert('RGB')
    pink = sum(1 for p in picture.getdata() if abs(p[0] - OUTLINE[0]) < 40 and abs(p[1] - OUTLINE[1]) < 60 and abs(p[2] - OUTLINE[2]) < 60)
    assert pink > 200
    assert 'red toy car' in model.asked[0][1] and 'pink outline' in model.asked[0][1]


def test_a_find_is_cropped_from_the_photo_of_its_best_box_not_from_an_older_snapshot():
    from agent.eyes import Eyes
    first, second = BytesIO(), BytesIO()
    Image.new('RGB', (400, 300), (0, 200, 0)).save(first, 'JPEG')
    Image.new('RGB', (400, 300), (200, 0, 0)).save(second, 'JPEG')
    eyes = Eyes(None, Model({}))
    eyes.pictures = {'1': first.getvalue(), '2': second.getvalue()}
    eyes.sightings = type('S', (), {'best': lambda self, id: {'photo': '2', 'box': (100, 100, 200, 180)}})()

    class Snapshot:
        photo, id = '1', 1  # made when only photo 1 had shown it
    crop = Image.open(BytesIO(eyes._close_up(Snapshot()))).convert('RGB')
    r, g, b = crop.getpixel((10, 10))
    assert r > 150 and g < 60  # photo 2
