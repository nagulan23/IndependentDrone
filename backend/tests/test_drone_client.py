"""The client of the drone service, against a stand-in for the service."""
import asyncio
import time

import agent.drone
from agent.drone import DroneClient
from conftest import http_server
from contracts.agent import AimAt, Blocked, Fly, Lost, Point
import pytest

STATE = {'battery_percent': 80, 'minutes_left': 9, 'flying': True, 'position': {'north': 0, 'east': 0, 'up': 5},
         'limits': {'geofence': [[0, 0], [0, 1], [1, 0]]}}
LOOK = {'photo_id': '3', 'taken_at': 1, 'position': {'north': 0, 'east': 0, 'up': 5}, 'heading': 0, 'tilt': -5,
        'width': 1280, 'height': 720, 'focal_px': 1108.5}


async def test_it_keeps_talking_while_a_movement_runs(monkeypatch):
    monkeypatch.setattr(agent.drone, 'SIGN_OF_LIFE_S', .02)
    asked = []

    def answer(method, path, body):
        asked.append((method, path, body))
        if path == '/fly':
            time.sleep(.2)
        return 200, STATE if path == '/state' else {}

    with http_server(answer) as url:
        await DroneClient(url).fly(Fly(point=Point(north=1, east=2, up=3)))
        while_flying = len([a for a in asked if a[1] == '/state'])
        await asyncio.sleep(.1)
    assert asked[0] == ('POST', '/fly', {'point': {'north': 1, 'east': 2, 'up': 3}, 'face': None})
    assert while_flying >= 3 and len([a for a in asked if a[1] == '/state']) <= while_flying + 1


async def test_refusals_become_the_skills_errors():
    with http_server(lambda *_: (409, {'error': 'Blocked', 'reason': 'a wall'})) as url:
        with pytest.raises(Blocked, match='a wall'):
            await DroneClient(url).aim(AimAt(tilt=-10))
    with http_server(lambda *_: (400, {'error': 'tilt must be a number'})) as url:
        with pytest.raises(ValueError, match='tilt'):
            await DroneClient(url).aim(AimAt(tilt=-10))
    with pytest.raises(Lost, match='does not answer'):
        await DroneClient('http://127.0.0.1:1').look()


async def test_a_photo_with_its_files():
    files = {'/look': LOOK, '/photos/3.jpg': b'picture', '/photos/3/depth.png': b'depth'}
    with http_server(lambda method, path, body: (200, files[path])) as url:
        drone = DroneClient(url)
        look = await drone.look()
        assert (look.photo_id, await drone.photo('3'), await drone.depth('3')) == ('3', b'picture', b'depth')


async def test_the_drone_hears_from_us_while_the_model_thinks(monkeypatch):
    monkeypatch.setattr(agent.drone, 'SIGN_OF_LIFE_S', .05)
    asked = []
    with http_server(lambda method, path, body: (asked.append(path), (200, STATE))[1]) as url:
        async with DroneClient(url).in_touch():
            await asyncio.sleep(.2)
        heard = len(asked)
        await asyncio.sleep(.1)
    assert heard >= 2 and len(asked) <= heard + 1
