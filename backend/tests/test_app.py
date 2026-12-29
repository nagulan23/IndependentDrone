"""The whole gateway over HTTP and WebSocket, with a stand-in PX4, companion computer and Ollama.

Every answer is also read back as its type in `contracts`, so a message cannot drift from its contract.
"""
import asyncio
import base64
import json
from pathlib import Path
import socket

from agent.manager import MissionManager
from conftest import http_server
from contracts import agent as agent_api, gateway as api
from contracts.agent import Decision
from contracts.fakes import FakeDroneService, FakeModel
from fake_px4 import FakePx4, HOME
from gateway.app import create_app
from gateway.companion import CompanionClient
from gateway.drone import DroneController
import httpx
from pydantic import TypeAdapter
import pytest
import uvicorn
import websockets

PHOTO = (Path(__file__).parent.parent / 'test_photos/van_side.jpg').read_bytes()
AREA = {'north_min': 15, 'north_max': 35, 'east_min': -5, 'east_max': 25}
FOUND = [{'id': i, 'north_meters': 20.0 + i, 'east_meters': 4.0, 'latitude': 47.398, 'longitude': 8.546, 'sightings': 5,
          'frame': f'/candidates/{i}.jpg', 'crop': f'/candidates/{i}/crop.jpg'} for i in (1, 2)]


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Companion:
    """All the nodes on the drone's computer behind one address."""

    def __init__(self):
        self.search = 'idle'
        self.polls_left = 0  # how often a sweep still answers "searching"
        self.asked = []
        self.offer = None

    def __call__(self, method, path, body):
        self.asked.append((method, path, body))
        if path == '/search/start':
            self.search, self.polls_left = 'searching', self.polls_left or 2
        elif path == '/search/stop':
            self.search = 'stopped'
        elif path == '/search' and self.search == 'searching':
            self.polls_left -= 1
            if self.polls_left <= 0:
                self.search = 'finished'
        if path.startswith('/search'):
            return 200, {'state': self.search, 'reason': None, 'waypoint': 1, 'waypoints': 4, 'candidates': 1}
        if path == '/video/offer':
            self.offer = body
            return 200, {'type': 'answer', 'sdp': 'v=0'}
        return {
            '/candidates': (200, {'candidates': FOUND}),
            '/candidates/1.jpg': (200, b'\xff\xd8frame'),
            '/candidates/1/crop.jpg': (200, PHOTO),
            '/candidates/2/crop.jpg': (200, PHOTO),
            '/guard': (200, {'state': 'clear', 'nearest_meters': None, 'age_ms': 5}),
            '/pad': (200, {'detected': True, 'north_meters': 2.0, 'east_meters': 1.5, 'age_ms': 5}),
            '/measurement': (200, {'stable': True, 'estimated_height_meters': 6.0, 'distance_meters': 15.0,
                                   'confidence': 0.95, 'age_ms': 5}),
        }.get(path, (404, {'error': 'not found'}))


class World:
    def __init__(self, http, address, px4, companion, model):
        self.http, self.address, self.px4, self.companion, self.model = http, address, px4, companion, model

    async def call(self, method, path, body=None, status=200):
        res = await self.http.request(method, path, json=body)
        assert res.status_code == status, res.text
        return api.Error(**res.json()).error if status >= 400 else res.json()

    def get(self, path, status=200):
        return self.call('GET', path, None, status)

    def post(self, path, body=None, status=200):
        return self.call('POST', path, body, status)

    def names(self):
        return [name for name, _ in self.px4.commands]


@pytest.fixture
async def world(monkeypatch, tmp_path):
    monkeypatch.setenv('OLLAMA_HOST', 'http://127.0.0.1:1')
    port, link = free_port(socket.SOCK_STREAM), free_port(socket.SOCK_DGRAM)
    nodes, px4, model = Companion(), FakePx4(), FakeModel()
    with http_server(nodes) as url:
        drone = DroneController(f'udp://127.0.0.1:{link}')
        companion = CompanionClient(url, pad_url=url, car_url=url, guard_url=url, search_url=url, video_url=url, poll=0.01)
        server = uvicorn.Server(uvicorn.Config(
            create_app(drone, companion, lambda **more: MissionManager(FakeDroneService(), model, folder=tmp_path, **more)), host='127.0.0.1', port=port, log_config=None, timeout_graceful_shutdown=1))
        running = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.005)
        stop = await px4.start(link)
        address = f'127.0.0.1:{port}'
        async with httpx.AsyncClient(base_url=f'http://{address}', timeout=20, trust_env=False) as http:
            world = World(http, address, px4, nodes, model)
            assert (await world.post('/api/drone/connect', {'timeoutMs': 3000}))['success']
            yield world
        stop()
        server.should_exit = True
        await running


async def test_health_and_telemetry(world):
    assert await world.get('/api/health') == {'status': 'ok', 'service': 'Drone Orchestration Backend', 'droneConnected': True}
    telemetry = await world.get('/api/drone/telemetry')
    api.Telemetry(**telemetry)
    assert telemetry == {
        'latitude': HOME[0], 'longitude': HOME[1], 'relativeAltitudeMeters': 0, 'batteryRemainingPercent': 87,
        'flightMode': 'HOLD', 'isArmed': False, 'groundSpeedMetersPerSecond': 5, 'headingDegrees': 91.2, 'connected': True}


async def test_flies_and_lands_with_the_right_commands(world):
    assert await world.post('/api/drone/fly-to', {'latitude': 47.4, 'longitude': 8.5}, 500) == 'Vehicle is not flying; take off first'
    assert await world.post('/api/drone/takeoff', {'altitude': 8}) == {'status': 'TAKEOFF_INITIATED', 'altitude': 8}
    assert await world.post('/api/drone/fly-to', {'latitude': 47.4, 'longitude': 8.5, 'altitude': 6}) == {
        'status': 'FLY_TO_INITIATED', 'latitude': 47.4, 'longitude': 8.5, 'altitude': 6}
    assert await world.post('/api/drone/gimbal', {'pitch': -30}) == {
        'status': 'GIMBAL_POINTING', 'pitchDegrees': -30, 'yawDegrees': 0}
    assert await world.post('/api/drone/stop') == {'status': 'HOLDING'}
    assert await world.post('/api/drone/rtl') == {'status': 'RTL_INITIATED'}
    assert await world.post('/api/drone/land') == {'status': 'LANDING_INITIATED'}
    assert world.names() == [
        'COMPONENT_ARM_DISARM', 'NAV_TAKEOFF', 'DO_REPOSITION', 'DO_GIMBAL_MANAGER_CONFIGURE', 'DO_GIMBAL_MANAGER_PITCHYAW',
        'DO_SET_MODE', 'NAV_RETURN_TO_LAUNCH', 'NAV_LAND']
    sent = dict(world.px4.commands)
    assert sent['NAV_TAKEOFF'][6] == HOME[2] + 8
    assert sent['DO_GIMBAL_MANAGER_CONFIGURE'][:4] == (255, 190, -1, -1)
    assert sent['DO_SET_MODE'][:3] == (1, 4, 3)


async def test_a_refusal_by_px4_is_passed_on(world):
    world.px4.refuse['NAV_LAND'] = 2
    assert await world.post('/api/drone/land', status=500) == 'Landing refused: DENIED'
    world.px4.refuse['COMPONENT_ARM_DISARM'] = 2
    assert await world.post('/api/drone/takeoff', status=500) == 'Arming refused: DENIED'


async def test_requests_that_make_no_sense_are_refused_with_a_reason(world):
    for path, body, reason in [
        ('/api/drone/fly-to', {'latitude': 47}, 'latitude and longitude are required'),
        ('/api/drone/gimbal', {'pitch': '-30'}, 'pitch and yaw must be numbers (degrees)'),
        ('/api/drone/gimbal', {}, 'pitch and yaw must be numbers (degrees)'),
        ('/api/ai/dispatch', {}, 'prompt is required'),
        ('/api/ai/dispatch', {'prompt': ''}, 'prompt is required'),
        ('/api/video/offer', {'type': 'answer', 'sdp': 'v=0'}, 'a WebRTC offer is required'),
        ('/api/vision/ask', {'question': 'A van?'}, 'image (base64) and question are required'),
        ('/api/vision/ask', {'image': 'dGV4dA==', 'question': 'A van?'}, 'image must be a JPEG or PNG'),
        ('/api/vision/ask', {'image': 'x', 'question': 'A van?'}, 'image must be base64'),
    ]:
        assert await world.post(path, body, 400) == reason
    assert await world.post('/api/drone/search', {'area': AREA}, 500) == \
        'Say what to look for: a target in words, a colour, or both'
    res = await world.http.post('/api/drone/takeoff', content='{', headers={'Content-Type': 'application/json'})
    assert (res.status_code, res.json()) == (400, {'error': 'the request is not valid JSON'})
    assert world.names() == []


async def test_only_photos_may_be_large(world):
    big = 'x' * 200_000
    assert 'larger than' in await world.post('/api/ai/dispatch', {'prompt': big}, 413)
    assert await world.post('/api/vision/ask', {'image': big, 'question': 'A van?'}, 400) == 'image must be a JPEG or PNG'


async def test_a_page_on_another_address_may_call(world):
    res = await world.http.get('/api/health', headers={'Origin': 'http://elsewhere'})
    assert res.headers['access-control-allow-origin'] == '*'


async def test_what_the_companion_says_is_passed_on(world):
    assert (await world.get('/api/drone/safety'))['state'] == 'clear'
    assert await world.get('/api/drone/search/candidates') == {'candidates': FOUND}
    frame = await world.http.get('/api/drone/search/candidates/1/frame?search=9')
    assert (frame.headers['content-type'], frame.content) == ('image/jpeg', b'\xff\xd8frame')
    assert await world.get('/api/drone/search/candidates/7/frame', 404) == 'No frame for candidate 7'
    offer = {'type': 'offer', 'sdp': 'v=0', 'camera': 'down'}
    assert await world.post('/api/video/offer', offer) == {'type': 'answer', 'sdp': 'v=0'}
    assert world.companion.offer == offer


async def test_a_typed_command_flies_its_steps(world):
    reply = await world.post('/api/drone/dispatch', {'prompt': 'Take off to 4 meters and land on the pad'})
    api.DispatchAnswer(**reply)
    assert reply['message'] == 'Executed: takeoff, landOnPad'
    assert reply['results'][1] == {'status': 'PAD_LANDING_INITIATED', 'padNorthMeters': 2.0, 'padEastMeters': 1.5}
    assert (await world.post('/api/drone/measure')) == {
        'status': 'TARGET_MEASURED', 'target': 'tree', 'estimatedHeightMeters': 6.0, 'distanceMeters': 15.0, 'confidence': 0.95}
    assert (await world.post('/api/ai/dispatch', {'prompt': 'Order me a pizza'}))['message'] == 'No actions recognised'


async def test_the_page_follows_a_search_that_is_ranked(world, fake_ollama, monkeypatch):
    monkeypatch.setattr('gateway.search.asyncio.sleep', lambda s, sleep=asyncio.sleep: sleep(s / 100))
    fake_ollama(lambda r: {'message': {'content': 'Yes'}, 'logprobs': [{'top_logprobs': [{'token': 'Yes', 'logprob': -0.01}]}]})
    async with websockets.connect(f'ws://{world.address}/ws') as page:
        result = await world.post('/api/drone/search', {'target': 'white van', 'area': AREA, 'altitude': 6})
        api.SearchResult(**result)
        assert [c['vision']['verdict'] for c in result['candidates']] == ['likely', 'likely']
        messages = [json.loads(await page.recv())]
        while messages[-1]['type'] != 'MISSION_UPDATE' or not (messages[-1]['data']['mission'] or {}).get('endedAt'):
            messages.append(json.loads(await asyncio.wait_for(page.recv(), 2)))
    for m in messages:
        TypeAdapter(api.SocketMessage).validate_python(m)
    assert messages[0] == {'type': 'CONNECTED', 'message': 'Telemetry stream initialized'}
    assert messages[1]['data'] == {'mission': None, 'search': None}
    updates = [m['data'] for m in messages[2:] if m['type'] == 'MISSION_UPDATE']
    phases = [u['search']['state'] for u in updates if u['search']]
    assert list(dict.fromkeys(phases)) == ['preparing', 'sweeping', 'judging', 'SEARCH_FINISHED']
    assert updates[-1] == await world.get('/api/drone/mission')
    step = updates[-1]['mission']['steps'][0]
    assert step['args'] == {'target': 'white van', 'area': AREA, 'altitude': 6}
    assert (step['tool'], step['state'], step['result']) == ('searchArea', 'done', result)
    start = next(body for _, path, body in world.companion.asked if path == '/search/start')
    assert start == {'colour': 'any', 'area': AREA, 'altitude': 6, 'look': 'down', 'pitch_deg': 35}


async def test_telemetry_comes_twice_a_second_on_any_path(world):
    async with websockets.connect(f'ws://{world.address}') as page:
        kinds = [json.loads(await asyncio.wait_for(page.recv(), 2))['type'] for _ in range(4)]
    assert kinds == ['CONNECTED', 'MISSION_UPDATE', 'TELEMETRY_UPDATE', 'TELEMETRY_UPDATE']


async def test_land_interrupts_a_sweep_and_is_repeated(world):
    world.companion.polls_left = 10_000
    sweep = asyncio.create_task(world.post('/api/drone/search', {'colour': 'red', 'area': AREA}, 409))
    while world.companion.search != 'searching':
        await asyncio.sleep(0.02)
    assert await world.post('/api/drone/takeoff', status=409) == 'The drone is busy with another task. Stop it first.'
    assert await world.post('/api/drone/land') == {'status': 'LANDING_INITIATED'}
    assert await sweep == 'Landing: stopped by the operator'
    assert world.names()[-2:] == ['NAV_LAND', 'NAV_LAND']
    assert ('POST', '/search/stop', {'hold': False}) in world.companion.asked
    mission = await world.get('/api/drone/mission')
    api.MissionSnapshot(**mission)
    assert (mission['mission']['state'], mission['search']['state']) == ('stopped', 'stopped')


async def test_the_vision_model_answers_about_a_photo(world, fake_ollama):
    fake_ollama(lambda r: {'message': {'content': '{"bbox_2d":[0,0,500,500]}'}} if 'format' in r else
                {'message': {'content': 'Yes'}, 'logprobs': [{'top_logprobs': [{'token': 'Yes', 'logprob': -0.01}]}]})
    photo = 'data:image/jpeg;base64,' + base64.b64encode(PHOTO).decode()
    answer = await world.post('/api/vision/ask', {'image': photo, 'question': 'A van?'})
    api.AskAnswer(**answer)
    assert (answer['answer'], answer['likelihood'], answer['model']) == ('yes', 1.0, 'qwen3-vl:8b-instruct')
    assert answer['box']['x'] == 0


async def test_a_model_that_cannot_be_reached_is_not_the_callers_mistake(world):
    photo = base64.b64encode(PHOTO).decode()
    assert 'Ollama' in await world.post('/api/vision/ask', {'image': photo, 'question': 'A van?'}, 502)


async def test_the_ground_station_heartbeat_keeps_going(world):
    await asyncio.sleep(1.2)
    assert world.px4.ground_station_beats >= 1


ASKS = 'reply = ask_user("Shall I come back?", ["Come back", "Stay here"])\ndone(f"You said {reply.choice}.", [], [])\n'


async def heard(ws, kind, reached=lambda data: True):
    async with asyncio.timeout(5):
        while True:
            message = json.loads(await ws.recv())
            if message['type'] == kind and reached(message['data']):
                (agent_api.AgentUpdate if kind == 'AGENT_UPDATE' else agent_api.Ask)(**message)
                return message['data']


async def test_a_mission_in_words_is_flown_asked_about_and_reported(world):
    world.model.answers['decide'] = [Decision(description='I ask.', program=ASKS)]
    async with websockets.connect(f'ws://{world.address}/ws') as ws:
        started = await world.post('/api/agent/mission', {'request': 'ask me'}, 202)
        assert (await heard(ws, 'ASK'))['options'][1]['label'] == 'Stay here'
        async with websockets.connect(f'ws://{world.address}/ws') as late:
            assert (await heard(late, 'ASK'))['question'] == 'Shall I come back?'
        assert 'busy' in await world.post('/api/agent/mission', {'request': 'again'}, 409)
        assert 'busy' in await world.post('/api/drone/takeoff', status=409)
        await world.post('/api/agent/reply', {'id': started['id'], 'text': 'Stay here'})
        ended = await heard(ws, 'AGENT_UPDATE', lambda data: data['ended_at'])
    assert ended['report'].splitlines()[1] == 'You said Stay here.'
    report = await world.get(f'/api/agent/missions/{started["id"]}/report')
    assert agent_api.MissionReport(**report).text.startswith('You said Stay here.')
    await world.get('/api/agent/missions/99/report', 404)
    await world.get('/api/agent/photos/1-1.jpg', 404)
    await world.post('/api/agent/reply', {'id': started['id'], 'text': 'x'}, 409)
    await world.post('/api/agent/mission', {'request': ' '}, 400)


@pytest.mark.parametrize('press, words, command', [
    ('/api/drone/stop', None, 'DO_SET_MODE'), ('/api/drone/land', None, 'NAV_LAND'), ('/api/drone/rtl', None, 'NAV_RETURN_TO_LAUNCH'),
    (None, 'Stop!', 'DO_SET_MODE'), (None, 'come home', 'NAV_RETURN_TO_LAUNCH')])
async def test_the_operator_ends_a_mission_without_the_model(world, press, words, command):
    world.model.answers['decide'] = [Decision(description='I ask.', program=ASKS)]
    async with websockets.connect(f'ws://{world.address}/ws') as ws:
        id = (await world.post('/api/agent/mission', {'request': 'ask me'}, 202))['id']
        await heard(ws, 'ASK')
        asked = len(world.model.asked)
        await (world.post(press) if press else world.post('/api/agent/reply', {'id': id, 'text': words}))
        assert (await heard(ws, 'AGENT_UPDATE', lambda data: data['ended_at']))['state'] == 'stopped'
    assert world.names() == [command] and len(world.model.asked) == asked


async def test_come_back_answers_the_question_when_it_is_an_option(world):
    world.model.answers['decide'] = [Decision(description='I ask.', program=ASKS)]
    async with websockets.connect(f'ws://{world.address}/ws') as ws:
        id = (await world.post('/api/agent/mission', {'request': 'ask me'}, 202))['id']
        await heard(ws, 'ASK')
        await world.post('/api/agent/reply', {'id': id, 'text': 'come back'})
        assert (await heard(ws, 'AGENT_UPDATE', lambda data: data['ended_at']))['state'] == 'done'
    assert world.names() == []
