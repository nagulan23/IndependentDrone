import cv2
import numpy as np
import pytest

from drone_companion.drone_service import DroneService, Failed
from drone_companion.photos import depth_png, KEEP, Pairs, Store, Track


def test_depth_survives_as_millimetres_and_unknown_is_zero():
    depth = np.array([[1.2344, 29.9996], [np.inf, -np.inf]], np.float32)
    back = cv2.imdecode(np.frombuffer(depth_png(depth), np.uint8), cv2.IMREAD_UNCHANGED)
    assert back.dtype == np.uint16 and back.tolist() == [[1234, 30000], [0, 0]]


def test_a_picture_waits_for_the_depth_of_its_own_moment():
    pairs = Pairs()
    assert pairs.add('picture', 1, 'p1') is None
    assert pairs.add('depth', 2, 'd2') is None
    assert pairs.add('depth', 1, 'd1') == ('p1', 'd1')
    assert pairs.add('picture', 2, 'p2') == ('p2', 'd2')


def track(**moved):
    t = Track()
    for i in range(21):
        place = {'north': 1.0, 'east': 2.0, 'up': 5.0, 'heading': 359.8, 'tilt': -30.0}
        if i == 12:
            place.update(moved)
        t.add(i * 0.05, *place.values())
    return t


def test_a_photo_needs_a_camera_that_held_still():
    assert track().still_at(1.0) == (1.0, 2.0, 5.0, 359.8, -30.0)
    assert track(heading=0.0).still_at(1.0)  # 0.2 degrees, across north
    assert track(heading=0.3).still_at(1.0) is None  # half a degree
    assert track(heading=1.0).still_at(1.0) is None  # a creep that used to pass
    assert track(east=2.2).still_at(1.0) is None
    assert track(heading=2.0).still_at(1.0) is None
    assert track(tilt=-33.0).still_at(1.0) is None
    assert track().still_at(2.0) is None  # nothing heard for a second


class Camera:
    def __init__(self, photo):
        self.photo, self.store = photo, Store()

    def take(self):
        return self.photo


def test_the_service_gives_the_photo_and_its_files():
    camera = Camera({'photo_id': '1'})
    camera.store.add(b'picture', b'depth')
    service = DroneService(camera=camera)
    service.ask = lambda *_: {}
    assert service.handle('POST', '/look', {}) == {'photo_id': '1'}
    assert service.handle('GET', '/photos/1.jpg', {}) == b'picture'
    assert service.handle('GET', '/photos/1/depth.png', {}) == b'depth'
    for path in ('/photos/2.jpg', '/photos/../1.jpg'):
        with pytest.raises(Failed) as failed:
            service.handle('GET', path, {})
        assert failed.value.status == 404


def test_no_photo_says_why():
    service = DroneService(camera=Camera('the drone does not hold still'))
    service.ask = lambda *_: {}
    with pytest.raises(Failed) as failed:
        service.handle('POST', '/look', {})
    assert failed.value.body == {'error': 'Lost', 'reason': 'the drone does not hold still'}


def test_old_photos_are_dropped():
    store = Store()
    for _ in range(KEEP + 1):
        store.add(b'p', b'd')
    assert store.get('1', '.jpg') is None and store.get(str(KEEP + 1), '.jpg') == b'p'
