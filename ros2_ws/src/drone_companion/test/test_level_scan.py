"""The level ring that the supervisor reads, made from a lidar that tilts with the drone."""
import math

import numpy as np
import pytest

from drone_companion.sim_lidar import COUNT, INF, level_scan, scan_rows

RAD = math.radians
AHEAD = COUNT // 2


def attitude(roll=0.0, pitch=0.0, yaw=0.0):
    """PX4's quaternion (w, x, y, z), forward-right-down in the drone to north-east-down."""
    cr, sr, cp, sp = math.cos(roll / 2), math.sin(roll / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy)


def seen(ned, roll=0.0, pitch=0.0, yaw=0.0):
    """Points (north, east, down from the drone) as the lidar gives them: forward, left, up in its own frame."""
    cr, sr, cp, sp, cy, sy = (f(a) for a in (roll, pitch, yaw) for f in (math.cos, math.sin))
    r = (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
         @ np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))
    return np.atleast_2d(np.array(ned, float)) @ r * (1, -1, -1)


def ring(ned, height=5.0, **tilt):
    return level_scan(seen(ned, **tilt), attitude(**tilt), height)


def test_a_thing_ahead_is_at_its_distance():
    r = ring([(10, 0, 0)])
    assert len(r) == COUNT and r[AHEAD] == pytest.approx(10)
    assert sum(math.isfinite(v) for v in r) == 1


def test_angles_run_counter_clockwise_from_the_nose():
    r = ring([(0, -10, 0)])  # west of a drone facing north: on its left, +90 degrees
    assert r[AHEAD + 90] == pytest.approx(10)
    r = ring([(0, -10, 0)], yaw=RAD(-90))  # facing it
    assert r[AHEAD] == pytest.approx(10)


@pytest.mark.parametrize('tilt', [{'pitch': RAD(-25)}, {'pitch': RAD(25)}, {'roll': RAD(20), 'yaw': RAD(40)}])
def test_leaning_moves_nothing_and_the_ground_is_not_an_obstacle(tilt):
    ground = [(d * math.cos(a), d * math.sin(a), 3.0) for d in (4, 8, 15, 29) for a in np.arange(0, 6.3, 0.2)]
    yaw = tilt.get('yaw', 0)
    wall = (12 * math.cos(yaw), 12 * math.sin(yaw), 0.1)
    r = ring([*ground, wall], height=3.0, **tilt)
    assert r[AHEAD] == pytest.approx(12, abs=0.01)
    assert sum(math.isfinite(v) for v in r) == 1


def test_only_things_at_the_drones_height_count():
    assert ring([(10, 0, -1.0)])[AHEAD] == INF and ring([(10, 0, 1.0)])[AHEAD] == INF
    assert ring([(10, 0, 0.4)])[AHEAD] == pytest.approx(10)


def test_flying_low_the_ground_is_left_out_also_with_a_small_error_in_the_attitude():
    ground = [(d, 0, 0.6) for d in (1, 5, 12, 25)]
    points = seen(ground, pitch=RAD(2))
    assert all(v == INF for v in level_scan(points, attitude(), 0.6))


def test_the_nearest_of_two_wins_and_rays_that_hit_nothing_are_dropped():
    r = level_scan(np.array([[9, 0, 0], [6, 0, 0], [INF, INF, INF], [np.nan, 0, 0], [INF, 0, -INF]]), attitude(), 5.0)
    assert r[AHEAD] == pytest.approx(6) and sum(math.isfinite(v) for v in r) == 1


def test_behind_and_out_of_range_is_not_seen():
    assert all(v == INF for v in ring([(-10, 0, 0), (31, 0, 0), (0.05, 0, 0)]))


def test_no_points_is_a_clear_ring():
    assert level_scan(np.empty((0, 3)), attitude(), 5.0) == [INF] * COUNT


def test_the_whole_view_runs_from_low_to_high_and_from_left_to_right():
    points = np.full((2, 3, 3), np.inf)
    points[0, 0] = (0, 5, -1)    # the lowest ring, on the left
    points[1, 2] = (0, -.05, 0)   # nearer than the lidar measures
    points[1, 1] = (12, 0, 7)
    scan = scan_rows(points.reshape(-1, 3), 2, 3)
    assert scan['ranges_cm'] == [0, 0, 510, 0, 1389, 0]  # the lidar's own columns run from right to left
    assert (scan['lowest'], scan['row_step'], scan['first'], scan['column_step']) == (-30, 60, -135, 135)
