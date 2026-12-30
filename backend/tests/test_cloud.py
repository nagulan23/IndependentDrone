"""Models in the cloud, with a stand-in for the provider: no key is used and nothing leaves this machine."""
import dataclasses
import json
from pathlib import Path

from agent.eyes import ANSWER, BOXES, FIND
from agent.model import LocalModel
from conftest import http_server
from gateway import cloud
import pytest

NAME = 'groq/qwen/some-model'


@pytest.fixture
def provider(monkeypatch):
    """`provider(*answers)`: each a text, or (status, JSON). Returns the requests seen."""
    servers, seen = [], []
    monkeypatch.setenv('GROQ_API_KEY', 'secret')
    monkeypatch.setattr(cloud, 'waits', [])
    monkeypatch.setattr(cloud, 'FIRST_WAIT_S', .01)

    def start(*answers):
        left = list(answers)

        def answer(method, path, body):
            seen.append(body)
            said = left.pop(0) if len(left) > 1 else left[0]
            return said if isinstance(said, tuple) else (200, {'choices': [{'message': {'content': said}}]})
        server = http_server(answer)
        servers.append(server)
        monkeypatch.setitem(cloud.PROVIDERS, 'groq', dataclasses.replace(cloud.PROVIDERS['groq'], url=server.__enter__()))
        return seen
    yield start
    for server in servers:
        server.__exit__(None, None, None)


def test_only_a_name_with_a_provider_in_front_is_in_the_cloud():
    assert cloud.is_cloud('gemini/gemini-3.8-flash') and cloud.is_cloud(NAME)
    assert not cloud.is_cloud('qwen3.5:4b') and not cloud.is_cloud('someone/qwen3.5:4b') and not cloud.is_cloud('groq')


async def test_a_program_from_the_cloud_never_touches_ollama(provider, monkeypatch):
    monkeypatch.setenv('OLLAMA_HOST', 'http://127.0.0.1:1')
    seen = provider('It goes up.\n```python\ntake_off(5)\ndone("Up.", [], [])\n```')
    model = LocalModel(NAME)
    assert (await model.decide('Request: go up')).program.startswith('take_off(5)')
    assert seen[0]['model'] == 'qwen/some-model' and seen[0]['reasoning_effort'] == 'none' and len(model.seconds) == 1


async def test_a_box_from_the_cloud_gets_a_likelihood_and_the_grid_is_explained(provider):
    seen = provider('```json\n{"objects": [{"bbox_2d": [1, 2, 3, 4], "label": "car"}]}\n```')
    found = await LocalModel(NAME).see(b'picture', 'Find it', BOXES)
    assert found.answer['objects'][0]['bbox_2d'] == [1, 2, 3, 4] and len(found.likelihoods) == 1
    text, image = seen[0]['messages'][0]['content']
    assert '0 to 1000' in text['text'] and image['image_url']['url'].startswith('data:image/jpeg;base64,')
    assert seen[0]['response_format']['json_schema']['schema'] == BOXES


@pytest.mark.parametrize('said, schema', [('{"objects": [{"bbox_2d": [1, 2]}]}', BOXES), ('[]', BOXES), ('{"obj', BOXES),
                                          ('{"reason": "r", "answer": "maybe"}', ANSWER)])
async def test_an_answer_that_does_not_fit_the_schema_is_an_error(provider, said, schema):
    provider(said)
    with pytest.raises(RuntimeError, match='did not finish'):
        await LocalModel(NAME).see(b'picture', 'Find it', schema)


async def test_a_limit_per_minute_is_waited_for_and_not_counted_as_the_models_time(provider):
    provider((429, {'error': {'message': 'Please try again in 300ms.'}}), 'yes')
    model = LocalModel(NAME)
    assert await model.write('record') == 'yes'
    assert cloud.waits == [(NAME, 429, .3)] and model.seconds[0] < .3


async def test_a_limit_per_day_fails_at_once_with_the_providers_words(provider):
    provider((429, {'error': {'message': 'Daily limit. Please try again in 7m12.5s.'}}))
    with pytest.raises(RuntimeError, match='no more calls for now: Daily limit'):
        await cloud.chat(NAME, 'hello')


async def test_a_missing_key_and_an_error_inside_an_answer_are_said(provider, monkeypatch):
    provider((200, {'error': {'message': 'Provider returned error'}}))
    with pytest.raises(RuntimeError, match='Provider returned error'):
        await cloud.chat(NAME, 'hello')
    monkeypatch.setenv('GROQ_API_KEY', ' ')
    with pytest.raises(RuntimeError, match='GROQ_API_KEY'):
        await cloud.chat(NAME, 'hello')


async def test_one_model_can_plan_and_another_see(provider, fake_ollama, monkeypatch):
    monkeypatch.setenv('AGENT_MODEL', 'local')
    monkeypatch.setenv('AGENT_VISION_MODEL', NAME)
    asked = fake_ollama(lambda _: {'message': {'content': 'done'}})
    seen = provider(json.dumps({'reason': 'red', 'answer': 'yes'}))
    model = LocalModel()
    assert await model.write('record') == 'done' and (await model.see(b'p', 'Red?', ANSWER)).answer['answer'] == 'yes'
    assert asked[0]['model'] == 'local' and len(seen) == 1


@pytest.mark.parametrize('second, right', [('bench', True), ('tree', False)])
async def test_a_request_about_two_things_is_scored_on_the_distance_between_the_right_two(second, right, monkeypatch):
    monkeypatch.syspath_prepend(Path(__file__).parents[1])  # checks/ is no package of the environment
    from agent.sandbox import Sandbox
    from checks.program_cases import Garden, PAIRS
    from checks.programs import GROUND, in_garden, LIMITS
    async with Sandbox() as sandbox:
        drone = Garden(LIMITS, start=GROUND)
        result = await sandbox.run('take_off(6)\nmen = look_around("man")\nothers = look_around("bench")\n'
                                   f'others = look_around("{second}")\nland()\n'
                                   'done(f"They are {distance(men[0], others[0]):.1f} m apart.", men, [])\n', drone)
    assert (in_garden(*PAIRS[0][1:])(result.event.note, drone) is None) is right, result.event.note


async def test_googles_models_are_asked_for_boxes_in_their_own_order(provider):
    seen = provider('{"objects": [{"box_2d": [20, 10, 40, 30], "label": "car"}]}')
    found = await LocalModel('groq/google/gemma-4-31b-it').see(b'picture', FIND.format(what='car'), BOXES)
    assert found.answer['objects'] == [{'label': 'car', 'bbox_2d': [10, 20, 30, 40]}]
    said = json.dumps(seen[0])
    assert 'bbox_2d' not in said and 'x1, y1' not in said and '[ymin, xmin, ymax, xmax]' in said


async def test_a_model_that_always_thinks_is_not_told_not_to(provider):
    seen = provider('yes')
    await cloud.chat('groq/openai/gpt-oss-120b', 'hello', max_tokens=100)
    assert seen[0]['reasoning_effort'] == 'low' and seen[0]['max_tokens'] == 1600
