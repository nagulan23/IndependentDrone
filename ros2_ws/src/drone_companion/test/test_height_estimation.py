"""Project a tree of known size through a pinhole camera, then measure it back."""
import math

import cv2
import numpy as np
import pytest

from drone_companion.height_estimation import (
    HeightFilter, detect_tree, estimate_height, quaternion_to_matrix)

F, W, H = 270.0, 640, 480
INTRINSICS = (F, F, W / 2, H / 2)
LEVEL = (1.0, 0.0, 0.0, 0.0)


def quaternion(roll=0.0, pitch=0.0, yaw=0.0):
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy)


def project(point_ned, camera_height, q):
    """Pixel of a point given as north, east and height above ground."""
    n, e, height = point_ned
    fwd, right, down = quaternion_to_matrix(q).T @ np.array([n, e, camera_height - height])
    return W / 2 + F * right / fwd, H / 2 + F * down / fwd


def measure(tree_height, distance, camera_height, q):
    yaw = math.atan2(2 * (q[0] * q[3] + q[1] * q[2]), 1 - 2 * (q[2] ** 2 + q[3] ** 2))
    n, e = distance * math.cos(yaw), distance * math.sin(yaw)
    base = project((n, e, 0), camera_height, q)
    top = project((n, e, tree_height), camera_height, q)
    return estimate_height(top, base, INTRINSICS, q, camera_height)


@pytest.mark.parametrize('q', [
    LEVEL,
    quaternion(yaw=1.2),
    quaternion(pitch=0.12),
    quaternion(roll=0.1, pitch=-0.08, yaw=-2.0),
])
@pytest.mark.parametrize('tree,distance,camera', [(6, 15, 5.3), (8, 15, 5.3), (4, 10, 6)])
def test_recovers_known_height_and_distance(q, tree, distance, camera):
    height, dist = measure(tree, distance, camera, q)
    assert height == pytest.approx(tree, abs=0.01)
    assert dist == pytest.approx(distance, abs=0.01)


def test_base_above_the_horizon_has_no_answer():
    assert estimate_height((320, 100), (320, 200), INTRINSICS, LEVEL, 5.0) is None


def scene(top=150, base=350, x=320):
    img = np.full((H, W, 3), 180, np.uint8)
    cv2.rectangle(img, (x - 4, base - 60), (x + 4, base), (20, 50, 90), -1)  # trunk
    cv2.rectangle(img, (x - 40, top), (x + 40, base - 60), (20, 128, 13), -1)  # canopy
    return img


def test_detects_canopy_and_trunk_as_one_tree():
    box = detect_tree(scene())
    assert box['top'][1] == pytest.approx(150, abs=2)
    assert box['base'][1] == pytest.approx(350, abs=2)
    assert box['base'][0] == pytest.approx(320, abs=2)


def test_empty_scene_has_no_tree():
    assert detect_tree(np.full((H, W, 3), 180, np.uint8)) is None


def test_brown_post_without_canopy_is_not_a_tree():
    img = np.full((H, W, 3), 180, np.uint8)
    cv2.rectangle(img, (300, 100), (340, 350), (20, 50, 90), -1)
    assert detect_tree(img) is None


def test_tree_cut_off_by_the_frame_is_rejected():
    assert detect_tree(scene(top=0)) is None
    assert detect_tree(scene(base=H - 1)) is None


def test_filter_needs_enough_agreeing_samples():
    f = HeightFilter(size=5, max_spread=0.5)
    for _ in range(4):
        assert not f.add(6.0)['stable']
    result = f.add(6.2)
    assert result['stable'] and result['height'] == 6.0
    assert not f.add(8.0)['stable']  # the scene changed, so stop trusting it
    f.reset()
    assert not f.add(6.0)['stable']
