import asyncio
from io import BytesIO

from PIL import Image

from agent.check import judged, result
from agent.eyes import Eyes, OUTLINE
from contracts.agent import Seen


def test_a_yes_needs_a_name_and_a_colour_that_fit():
    assert judged('red toy car', 'toy car', 'red', 'yes') == 'clear'
    assert judged('coconut tree', 'coconut palm tree', 'green', 'yes') == 'clear'
    assert judged('blue ball', 'red ball', 'red', 'yes') == 'maybe'  # a yes the model's own colour contradicts
    assert judged('coconut tree', 'stylized tree', 'green', 'yes') == 'maybe'
    assert judged('red toy car', 'blue car', 'blue', 'yes') == 'maybe'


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


def test_a_bad_answer_becomes_a_maybe():
    check = result('red car', {'name': 'car', 'colour': 'red', 'answer': 'perhaps'})
    assert check.verdict == 'maybe' and check.answer == 'unsure'


class Model:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    async def see(self, image, question, schema):
        self.asked.append((image, question))
        return Seen(answer=self.answer)


def test_the_find_is_outlined_and_asked_in_one_call():
    data = BytesIO()
    Image.new('RGB', (400, 300), (30, 120, 30)).save(data, 'JPEG')
    model = Model({'name': 'toy car', 'colour': 'red', 'reason': 'a car', 'answer': 'yes'})
    eyes = Eyes(None, model)
    eyes.pictures['1'] = data.getvalue()

    class Thing:
        photo, id = '1', 1
    eyes.sightings = type('S', (), {'best': lambda self, id: {'box': (100, 100, 200, 180)}})()
    check = asyncio.run(eyes.check('red toy car', Thing()))
    assert check.verdict == 'clear' and len(model.asked) == 1
    picture = Image.open(BytesIO(model.asked[0][0])).convert('RGB')
    pink = sum(1 for p in picture.getdata() if abs(p[0] - OUTLINE[0]) < 40 and abs(p[1] - OUTLINE[1]) < 60 and abs(p[2] - OUTLINE[2]) < 60)
    assert pink > 200
    assert 'red toy car' in model.asked[0][1] and 'pink outline' in model.asked[0][1]
