import cv2
import numpy as np
import pytest

from drone_companion.drone_service import DroneService, Failed
from drone_companion.photos import depth_png, KEEP, lateness, Pairs, Store, Track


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


def test_a_picture_is_placed_where_the_camera_was_when_it_was_taken():
    assert lateness(None, 10.0) == 0.0  # no clock heard: as before
    assert lateness(10.4, 10.0) == pytest.approx(0.4)
    assert lateness(10.0, 10.2) == 0.0  # a stamp ahead of the clock is no negative age
    assert lateness(20.0, 10.0) == 3.0  # and no age beyond what makes sense
    t = Track()  # the camera held still until 1.0, then moved 3 degrees in the next second
    for i in range(41):
        t.add(i * 0.05, 1.0, 2.0, 5.0, 40.0 if i * 0.05 <= 1.0 else 40.0 + 3 * (i * 0.05 - 1.0), -30.0)
    assert t.still_at(2.0) is None  # it moved in the last 0.7 s: a picture that arrived now cannot be placed
    assert t.still_at(2.0 - lateness(2.0, 1.0)) == (1.0, 2.0, 5.0, 40.0, -30.0)  # but one taken at 1.0 can


def test_readings_that_stopped_are_not_a_camera_standing_still():
    t = Track()
    for i in range(16):  # readings up to 0.75 s, then nothing: the drone may be turning meanwhile
        t.add(i * 0.05, 1.0, 2.0, 5.0, 40.0, -30.0)
    assert t.still_at(0.75) == (1.0, 2.0, 5.0, 40.0, -30.0)
    assert t.still_at(1.3) is None  # the photo's moment is after a silence


def test_a_turning_nose_or_an_old_camera_reading_is_not_standing_still():
    nose = Track()
    for i in range(21):
        nose.add(i * 0.05, 1.0, 2.0, 5.0, 40.0, -30.0, 40.0 + i, i * 0.05)  # the gimbal says 40 all along, the drone turns
    assert nose.still_at(1.0) is None
    old = Track()
    for i in range(21):
        old.add(i * 0.05, 1.0, 2.0, 5.0, 40.0, -30.0, 40.0, 0.1)  # odometry arrives, the camera's reading is from 0.1 s
    assert old.still_at(1.0) is None
