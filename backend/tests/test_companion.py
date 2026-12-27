from conftest import http_server
from gateway.companion import CompanionClient
import pytest

GOOD = {'stable': True, 'age_ms': 50, 'estimated_height_meters': 6.02}


@pytest.fixture
async def companion():
    """`companion(*replies)` is a client whose node gives (status, body) replies in order, repeating the last."""
    opened = []

    def start(*replies):
        left = list(replies)
        server = http_server(lambda *request: left.pop(0) if len(left) > 1 else left[0])
        url = server.__enter__()
        client = CompanionClient(url, pad_url=url, search_url=url, poll=0.005)
        opened.append((server, client))
        return client

    yield start
    for server, client in opened:
        await client.close()
        server.__exit__(None, None, None)


async def test_waits_until_the_measurement_is_stable(companion):
    c = companion((200, {'stable': False, 'age_ms': 1}), (200, GOOD))
    assert (await c.measure(1))['estimated_height_meters'] == 6.02


async def test_reports_why_the_node_could_not_measure(companion):
    c = companion((200, {'stable': False, 'age_ms': 1, 'reason': 'no complete tree in view'}))
    with pytest.raises(RuntimeError, match='no complete tree in view'):
        await c.measure(0.05)


async def test_rejects_a_stale_result_even_if_it_was_stable(companion):
    with pytest.raises(RuntimeError, match='frames have stopped'):
        await companion((200, {**GOOD, 'age_ms': 60000})).measure(0.05)


async def test_keeps_trying_while_the_camera_starts_up(companion):
    c = companion((503, {'error': 'no camera frames yet'}), (200, GOOD))
    assert (await c.measure(1))['stable']


async def test_finds_the_landing_pad(companion):
    c = companion((200, {'detected': False, 'age_ms': 1}), (200, {'detected': True, 'age_ms': 1, 'north_meters': 2}))
    assert (await c.find_pad(1))['north_meters'] == 2


async def test_refuses_a_pad_landing_when_no_pad_is_in_view(companion):
    with pytest.raises(RuntimeError, match='no landing pad in view'):
        await companion((200, {'detected': False, 'age_ms': 1})).find_pad(0.05)


async def test_says_so_when_the_companion_is_unreachable():
    c = CompanionClient('http://127.0.0.1:1', poll=0.005)
    with pytest.raises(RuntimeError, match='not reachable'):
        await c.measure(0.05)
    await c.close()


async def test_a_sweep_is_ended_only_when_one_is_flown(companion):
    assert await companion((200, {'state': 'finished'})).end_sweep() is False
    assert await companion((200, {'state': 'searching'})).end_sweep() is True


async def test_a_missing_picture_is_an_error(companion):
    assert await companion((200, b'\xff\xd8')).candidate_frame('3') == b'\xff\xd8'
    with pytest.raises(RuntimeError, match='No frame for candidate 3'):
        await companion((404, {'error': 'no such candidate'})).candidate_frame('3')
