"""The vision model's answers and the planner's plans, with a stand-in for Ollama."""
import json
import math
from pathlib import Path

from gateway.planner import BadPlan, check_plan, parse_command, plan_with_rules
from gateway.vision import ask_vision, BadQuestion, image_size, model_size, read_answer, read_box
import pytest

PHOTO = (Path(__file__).parent.parent / 'test_photos/sweep_frame.jpg').read_bytes()
SIZE = (640, 480)


def logprobs(**words):
    return [{'top_logprobs': [{'token': t.replace('_', ' '), 'logprob': math.log(p)} for t, p in words.items()]}]


def plans(*actions):
    return {'message': {'content': json.dumps({'actions': [{'tool': t, 'args': a} for t, a in actions]})}}


def not_installed(request):
    raise LookupError('model not found')


def test_reads_the_size_of_a_photo_and_refuses_other_files():
    assert image_size(PHOTO) == SIZE
    assert image_size(b'\x89PNG\r\n\x1a\n' + bytes(8) + (300).to_bytes(4, 'big') + (200).to_bytes(4, 'big') + bytes(5)) == (300, 200)
    assert image_size(b'not a picture at all') is None
    assert image_size(PHOTO[:3]) is None
    assert image_size(b'') is None


def test_confidence_compares_yes_with_no_whatever_their_case():
    assert read_answer(logprobs(Yes=0.6, _yes=0.2, No=0.2)) == {'answer': 'yes', 'confidence': 0.8, 'likelihood': 0.8}
    assert read_answer(logprobs(No=0.9, Yes=0.1)) == {'answer': 'no', 'confidence': 0.9, 'likelihood': 0.1}
    assert read_answer(logprobs(Maybe=0.9, Yes=0.1))['answer'] == 'unsure'
    assert read_answer(None)['answer'] == 'unsure'


def test_a_box_is_kept_inside_the_photo_and_nonsense_is_no_box():
    assert model_size(*SIZE) == (1036, 784)
    assert read_box('{"bbox_2d":[518,392,2000,588]}', SIZE) == {'x': 320, 'y': 240, 'width': 320, 'height': 120}
    assert read_box('{"bbox_2d":[447,479,646,700]}', SIZE, grid=True) == {'x': 286, 'y': 230, 'width': 127, 'height': 106}
    for bad in ('', '{}', '[]', '{"bbox_2d":[5,5,5,5]}', '{"bbox_2d":[9,9,1,1]}', '{"bbox_2d":["a",1,2,3]}', '{"bbox_2d":[1,2]}',
                '{"bbox_2d":[NaN,1,2,3]}', '{"bbox_2d":null}'):
        assert read_box(bad, SIZE) is None, bad


async def test_asks_for_a_box_only_after_a_yes(fake_ollama, monkeypatch):
    monkeypatch.setenv('VISION_MODEL', 'qwen2.5vl:7b')  # its boxes are in pixels, the default's on a 0 to 1000 grid
    word = 'No'
    seen = fake_ollama(lambda r: {'message': {'content': '{"bbox_2d":[0,0,518,392]}'}} if 'format' in r
                       else {'message': {'content': word}, 'logprobs': logprobs(**{word: 0.9})})
    assert (await ask_vision(PHOTO, 'A van?'))['box'] is None
    assert len(seen) == 1
    word = 'Yes'
    assert (await ask_vision(PHOTO, 'A van?'))['box'] == {'x': 0, 'y': 0, 'width': 320, 'height': 240}
    assert len(seen) == 3


async def test_a_question_that_cannot_be_asked_is_the_callers_mistake():
    with pytest.raises(BadQuestion, match='JPEG or PNG'):
        await ask_vision(b'text', 'A van?')
    with pytest.raises(BadQuestion, match='question is required'):
        await ask_vision(PHOTO, '  ')


def test_a_plan_with_an_unknown_step_or_missing_numbers_is_refused_whole():
    area = {'north_min': 1, 'north_max': 2, 'east_min': 1, 'east_max': 2}
    for actions, reason in [
        ([{'tool': 'takeoff', 'args': {}}, {'tool': 'explode', 'args': {}}], 'unknown step'),
        ([{'tool': 'toString', 'args': {}}], 'unknown step'),
        ([{'tool': 'searchArea', 'args': {'target': 'van'}}], 'usable area'),
        ([{'tool': 'searchArea', 'args': {'area': {**area, 'east_max': True}}}], 'usable area'),
        ([{'tool': 'flyTo', 'args': {'latitude': '47'}}], 'usable latitude'),
        ([{'tool': 'takeoff', 'args': {'altitude': -3}}], 'usable altitude'),
        ([{'tool': 'land', 'args': []}, 'land'], 'not a list of steps'),
        (None, 'not a list of steps'),
    ]:
        with pytest.raises(BadPlan, match=reason):
            check_plan(actions)
    assert len(check_plan([{'tool': 'searchArea', 'args': {'target': 'van', 'area': area}}])) == 1


async def test_a_second_model_when_one_is_set_plans_if_the_first_is_not_installed(fake_ollama, monkeypatch):
    monkeypatch.setenv('OLLAMA_FALLBACK_MODEL', 'another')
    seen = fake_ollama(lambda r: plans(('land', {})) if r['model'] == 'another' else not_installed(r))
    assert await parse_command('come down') == [{'tool': 'land', 'args': {}}]
    assert len(seen) == 2


async def test_no_model_at_all_falls_back_to_the_rules(fake_ollama, monkeypatch):
    fake_ollama(not_installed)
    climb = [{'tool': 'takeoff', 'args': {'altitude': 7}}]
    assert await parse_command('Take off to 7 meters') == climb
    monkeypatch.setenv('OLLAMA_HOST', 'http://127.0.0.1:1')
    assert await parse_command('Take off to 7 meters') == climb


async def test_an_unusable_plan_is_an_error_not_a_guess_by_the_rules(fake_ollama):
    fake_ollama(lambda r: plans(('takeoff', {}), ('searchArea', {'target': 'van'})))
    with pytest.raises(RuntimeError, match='safe plan'):
        await parse_command('Take off and find the van')


async def test_an_area_given_from_its_far_end_is_put_in_order(fake_ollama):
    fake_ollama(lambda r: plans(
        ('searchArea', {'target': 'van', 'area': {'north_min': -12, 'north_max': -30, 'east_min': -4, 'east_max': 9}})))
    [step] = await parse_command('Look for a van')
    assert step['args']['area'] == {'north_min': -30, 'north_max': -12, 'east_min': -4, 'east_max': 9}


@pytest.mark.parametrize('words, expected', [
    ('Take off to 5 meters and measure the tree height', [('takeoff', {'altitude': 5}), ('measureTarget', {'target_object': 'tree'})]),
    ('Take off to 5 meters and find the red car and hover over it',
     [('takeoff', {'altitude': 5}), ('hoverOverCar', {'followSeconds': 0})]),
    ('Follow the car', [('hoverOverCar', {'followSeconds': 20})]),
    ('Take off to 4 meters and land on the pad', [('takeoff', {'altitude': 4}), ('landOnPad', {})]),
    ('Come down', [('land', {})]),
    ('RTL', [('returnToLaunch', {})]),
    ('Go to 47.3981, 8.5462, 12', [('flyTo', {'latitude': 47.3981, 'longitude': 8.5462, 'altitude': 12})]),
    ('Fly to -47.5 8.25', [('flyTo', {'latitude': -47.5, 'longitude': 8.25, 'altitude': 5})]),
    ('Order me a pizza', []),
])
def test_the_rules_understand_the_plain_commands(words, expected):
    assert plan_with_rules(words) == [{'tool': t, 'args': a} for t, a in expected]
