import math

import pytest

from drone_companion.obstacle_guard import must_stop, nearest_ahead, stop_distance, travel_direction
from drone_companion.sim_lidar import INF, ray_box, scan

WALL = (12.0, 0.0, 0.15, 4.0, 0.0, 0.0, 6.0)  # 12 m east, 8 m wide, 6 m tall
RAD = math.radians


def test_ray_hits_a_wall_straight_ahead():
    assert ray_box(0, 0, 1, 0, WALL[:5]) == pytest.approx(11.85)


def test_ray_misses_to_the_side_and_behind():
    assert ray_box(0, 0, 0, 1, WALL[:5]) is None
    assert ray_box(0, 0, -1, 0, WALL[:5]) is None


def test_scan_sees_only_what_is_at_its_height():
    args = (0, 0, 5.0, 0.0, [WALL], -RAD(135), RAD(135), 271, 0.1, 30)
    r = scan(*args)
    assert r[135] == pytest.approx(11.85)       # straight ahead
    assert r[0] == INF and r[-1] == INF         # behind-left and behind-right
    assert scan(0, 0, 7.0, 0.0, [WALL], -RAD(135), RAD(135), 271, 0.1, 30)[135] == INF


def test_scan_follows_the_drone_heading():
    # Facing north (yaw 90 deg in the world frame), the wall to the east is on the right: -90 deg.
    r = scan(0, 0, 5.0, RAD(90), [WALL], -RAD(135), RAD(135), 271, 0.1, 30)
    assert r[45] == pytest.approx(11.85, abs=0.2)  # index 45 is -90 degrees


def test_ranges_beyond_the_sensor_limit_are_clear():
    assert scan(-30, 0, 5.0, 0.0, [WALL], -RAD(135), RAD(135), 271, 0.1, 30)[135] == INF


def test_stop_distance_grows_with_speed():
    slow, fast = stop_distance(1, 3, 1, 2.5), stop_distance(5, 3, 1, 2.5)
    assert slow == pytest.approx(4.2) and fast == pytest.approx(13.0)


def test_nearest_ahead_only_looks_in_the_travel_direction():
    ranges = [INF] * 271
    ranges[135] = 8.0   # dead ahead
    ranges[20] = 2.0    # behind and to the side
    args = (ranges, -RAD(135), RAD(1), 0.0, RAD(35), 30)
    assert nearest_ahead(*args) == 8.0
    ranges[135] = INF
    assert nearest_ahead(*args) is None
    ranges[135] = 0.2   # the drone's own frame is ignored
    assert nearest_ahead(*args) is None


def test_travel_direction_follows_the_velocity_not_the_nose():
    # Nose east (90 deg compass), flying north: that is 90 deg to the left of the nose.
    assert travel_direction(2.0, 0.0, RAD(90)) == pytest.approx(RAD(90))
    assert travel_direction(0.0, 2.0, RAD(90)) == pytest.approx(0.0)       # flying where the nose points
    assert travel_direction(0.0, -2.0, RAD(90)) == pytest.approx(-RAD(180)) or \
        travel_direction(0.0, -2.0, RAD(90)) == pytest.approx(RAD(180))   # flying backwards


def test_stops_only_when_moving_and_close():
    assert must_stop(3.0, 6.0, 3, 1, 2.5)
    assert not must_stop(3.0, 20.0, 3, 1, 2.5)
    assert not must_stop(0.1, 1.0, 3, 1, 2.5)   # hovering next to something is allowed
    assert not must_stop(3.0, None, 3, 1, 2.5)
