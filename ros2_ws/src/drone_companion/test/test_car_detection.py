"""Draw a red box the way a gimbal camera would see it, then find and locate it."""
import itertools
import math

import cv2
import numpy as np
import pytest

from drone_companion.car_detection import (
    detect_car, gimbal_to_centre, ground_offset, ray_to, yaw_of)
from drone_companion.height_estimation import quaternion_to_matrix

F, W, H = 270.0, 640, 480
INTRINSICS = (F, F, W / 2, H / 2)
HALF = (2.0, 0.9, 0.35)  # a 4 x 1.8 x 0.7 m car, centred 0.7 m up


def attitude(yaw=0.0, pitch=0.0):
    cy, sy, cp, sp = math.cos(yaw / 2), math.sin(yaw / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    return (cy * cp, -sy * sp, cy * sp, sy * cp)


def picture(car_ne, camera_ne, camera_height, q, color=(0, 0, 255)):
    img = np.full((H, W, 3), 180, np.uint8)
    rotation = quaternion_to_matrix(q)
    corners = []
    for sx, sy, sz in itertools.product((-1, 1), repeat=3):
        point = np.array([car_ne[0] - camera_ne[0] + sx * HALF[0],
                          car_ne[1] - camera_ne[1] + sy * HALF[1],
                          camera_height - (0.7 + sz * HALF[2])])
        forward, right, down = rotation.T @ point
        assert forward > 0.5
        corners.append((W / 2 + F * right / forward, H / 2 + F * down / forward))
    hull = cv2.convexHull(np.int32(corners))
    cv2.fillConvexPoly(img, hull, color)
    return img


@pytest.mark.parametrize('q,camera_height,car', [
    (attitude(pitch=-math.radians(30)), 5.2, (9.0, 2.0)),
    (attitude(yaw=2.0, pitch=-math.radians(45)), 5.2, (-4.0, 6.0)),
    (attitude(pitch=-math.radians(90)), 5.2, (0.6, -0.4)),
])
def test_locates_the_car(q, camera_height, car):
    cam = (0.0, 0.0)
    found = detect_car(picture(car, cam, camera_height, q))
    assert found is not None
    offset = ground_offset(ray_to(found['center'], INTRINSICS, q), camera_height)
    tolerance = 0.15 if q == attitude(pitch=-math.radians(90)) else 0.6
    assert offset == pytest.approx(car, abs=tolerance)


def test_blue_car_is_ignored():
    assert detect_car(picture((9, 0), (0, 0), 5.2, attitude(pitch=-math.radians(30)),
                              color=(255, 0, 0))) is None


def test_green_tree_and_grey_ground_are_ignored():
    img = np.full((480, 640, 3), 180, np.uint8)
    cv2.rectangle(img, (300, 100), (340, 300), (20, 128, 13), -1)
    assert detect_car(img) is None


def test_largest_red_blob_wins():
    img = np.full((480, 640, 3), 180, np.uint8)
    cv2.rectangle(img, (50, 50), (60, 60), (0, 0, 255), -1)
    cv2.rectangle(img, (300, 200), (360, 240), (0, 0, 255), -1)
    assert detect_car(img)['center'] == pytest.approx((329.5, 219.5), abs=1)


def test_a_speck_is_not_a_car():
    img = np.full((480, 640, 3), 180, np.uint8)
    cv2.rectangle(img, (50, 50), (55, 55), (0, 0, 255), -1)
    assert detect_car(img) is None


def test_gimbal_command_centres_the_target():
    drone_yaw = math.radians(90)  # nose east
    ray = np.array([0.0, 1.0, 1.0]) / math.sqrt(2)  # east and down at 45 degrees
    pitch, yaw = gimbal_to_centre(ray, drone_yaw)
    assert (pitch, yaw) == pytest.approx((-45.0, 0.0), abs=1e-6)
    # Behind the drone, the yaw wraps the short way round.
    _, behind = gimbal_to_centre(np.array([0.0, -1.0, 0.5]), drone_yaw)
    assert behind == pytest.approx(-180.0, abs=1e-6) or behind == pytest.approx(180.0, abs=1e-6)


def test_no_answer_when_looking_at_the_horizon():
    assert ground_offset(ray_to((320, 100), INTRINSICS, attitude()), 5.0) is None


def test_yaw_of_a_quaternion():
    assert yaw_of(attitude(yaw=1.0)) == pytest.approx(1.0)
