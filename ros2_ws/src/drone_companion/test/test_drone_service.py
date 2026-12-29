import pytest

from drone_companion.drone_service import DroneService, Failed


class Service(DroneService):
    """Talks to a pretend supervisor that arrives at once, or ends as told."""

    def __init__(self, end=None):
        super().__init__(poll=0)
        self.end = end or {'state': 'arrived', 'error': None, 'reason': None}
        self.asked = []
        self.stopping = 0  # for this many looks

    def ask(self, method, path, body=None):
        self.asked.append((path, body))
        if path == '/fly':
            return {'id': 7}
        self.stopping -= path == '/flight'
        return {'position': {'north': 1, 'east': 2, 'up': 5}, 'heading': 90, 'tilt': -30, 'battery_percent': 80,
                'minutes_left': 9, 'limits': {}, 'stopping': self.stopping >= 0, 'target': {'id': 7, **self.end}}

    def flown(self):
        return next(body for path, body in self.asked if path == '/fly')


def test_fly_faces_the_given_point():
    s = Service()
    s.handle('POST', '/fly', {'point': {'north': 0, 'east': 0, 'up': 5}, 'face': {'north': 0, 'east': -9, 'up': 0}})
    assert s.flown() == {'point': {'north': 0, 'east': 0, 'up': 5}, 'face': 270}
    assert s.asked[0][0] == '/contact'


def test_move_is_from_the_nose_and_keeps_the_heading():
    s = Service()
    s.handle('POST', '/move', {'forward': 3, 'right': 1})
    flown = s.flown()
    assert flown['point'] == {'north': pytest.approx(0), 'east': pytest.approx(5), 'up': 5} and flown['face'] == 90


def test_aim_tilts_without_flying():
    s = Service()
    s.handle('POST', '/aim', {'tilt': -30})
    assert '/fly' not in [path for path, _ in s.asked]


def test_the_supervisors_reason_reaches_the_mac():
    s = Service({'state': 'failed', 'error': 'Blocked', 'reason': 'a wall'})
    with pytest.raises(Failed) as failed:
        s.handle('POST', '/move', {'up': 1})
    assert (failed.value.status, failed.value.body) == (409, {'error': 'Blocked', 'reason': 'a wall'})


def test_a_flight_waits_for_a_stop_to_end():
    s = Service()
    s.stopping = 3
    s.handle('POST', '/fly', {'point': {'north': 0, 'east': 0, 'up': 5}})
    before = [path for path, _ in s.asked[:[path for path, _ in s.asked].index('/fly')]]
    assert before.count('/flight') == 4


@pytest.mark.parametrize('path, body', [
    ('/fly', {}), ('/fly', {'point': {'north': 0, 'east': 0}}), ('/fly', {'point': {'north': '1', 'east': 0, 'up': 0}}),
    ('/move', {'forward': float('nan')}), ('/move', {'speed': 20}), ('/aim', {'heading': 360}), ('/aim', {'tilt': -91})])
def test_a_wrong_request_flies_nothing(path, body):
    s = Service()
    with pytest.raises(Failed) as failed:
        s.handle('POST', path, body)
    assert failed.value.status == 400 and '/fly' not in [p for p, _ in s.asked]


def test_takeoff_and_landing_go_to_the_supervisor():
    s = Service()
    s.ask = lambda method, path, body=None, ask=s.ask: {'id': 7} if path in ('/take_off', '/land') and not s.asked.append((path, body)) else ask(method, path, body)
    s.handle('POST', '/take_off', {'up': 6})
    s.handle('POST', '/land', {})
    assert ('/take_off', {'up': 6.0}) in s.asked and ('/land', {}) in s.asked
    with pytest.raises(Failed):
        s.handle('POST', '/take_off', {})


def test_a_scan_or_why_there_is_none():
    s = Service()
    with pytest.raises(Failed) as failed:
        s.handle('GET', '/scan', None)
    assert failed.value.status == 409 and 'without a lidar' in failed.value.body['reason']

    class Camera:
        def scan(self):
            return {'rows': 1}
    s.camera = Camera()
    assert s.handle('GET', '/scan', None) == {'rows': 1}
