import math
import time
from types import SimpleNamespace

from gateway.chase import estimate_velocity, hover_over_car, offset_position
import pytest

FAST = {'poll': 0.001, 'settle': 0.001, 'lost_after': 0.03, 'timeout': 2}


class Scene:
    """A drone that records commands, and a car that gets closer each time the drone is sent to it."""

    def __init__(self, visible_from_yaw=90, start_offset=12.0, vanish_after=math.inf):
        self.visible_from_yaw, self.offset, self.vanish_after = visible_from_yaw, start_offset, vanish_after
        self.yaw = None
        self.moves = 0
        self.gimbal = []
        self.polls = 0

    async def wait_for_climb(self):
        pass

    def telemetry(self):
        return SimpleNamespace(latitude=47, longitude=8)

    async def point_gimbal(self, pitch, yaw):
        self.gimbal.append((pitch, yaw))
        self.yaw = yaw

    async def fly_to(self, latitude, longitude, altitude):
        self.moves += 1
        self.offset = max(0.1, self.offset * 0.4)

    async def car(self):
        self.polls += 1
        looking = self.yaw == self.visible_from_yaw or self.moves > 0
        if not looking or self.polls > self.vanish_after:
            return {'detected': False, 'age_ms': 10}
        return {'detected': True, 'stable': True, 'age_ms': 10, 'north_meters': self.offset, 'east_meters': 0,
                'gimbal_pitch_degrees': -25, 'gimbal_yaw_degrees': 90}


async def test_sweeps_the_gimbal_until_the_car_shows_up_then_flies_over_it():
    s = Scene()
    result = await hover_over_car(s, s, **FAST)
    assert result['status'] == 'HOVERING_OVER_CAR'
    assert result['offsetMeters'] < 0.4
    assert [yaw for _, yaw in s.gimbal[:4]] == [0, 45, -45, 90]
    assert s.moves >= 2


async def test_looks_straight_down_once_it_is_close():
    s = Scene()
    await hover_over_car(s, s, **FAST)
    assert s.gimbal[-1] == (-90, 0)


async def test_gives_up_with_a_clear_message_when_there_is_no_red_car():
    s = Scene(visible_from_yaw=999)
    with pytest.raises(RuntimeError, match='No red car found'):
        await hover_over_car(s, s, **FAST)


async def test_reports_a_lost_car():
    s = Scene(vanish_after=5, start_offset=50)
    with pytest.raises(RuntimeError, match='Lost the red car'):
        await hover_over_car(s, s, **FAST)


async def test_keeps_following_for_the_requested_time_before_reporting_done():
    s = Scene(start_offset=2)
    started = time.monotonic()
    await hover_over_car(s, s, follow_seconds=0.2, **FAST)
    assert time.monotonic() - started >= 0.2
    assert s.polls > 8


def test_converts_metres_to_latitude_and_longitude():
    latitude, longitude = offset_position(60, 10, 111.32, 111.32 * 0.5)
    assert latitude == pytest.approx(60.001, abs=1e-6)
    assert longitude == pytest.approx(10.001, abs=1e-6)  # cos(60) is 0.5


def test_estimates_a_steady_velocity_and_ignores_too_little_data():
    assert estimate_velocity([(0, 0, 0), (1, 1, 0)]) == (0, 0)
    assert estimate_velocity([(0, 0, 5), (1, 1, 5.5), (2, 2, 6), (3, 3, 6.5)]) == pytest.approx((1, 0.5))
    assert estimate_velocity([(0, 0, 0), (1, 20, 0), (2, 40, 0)])[0] == 5
