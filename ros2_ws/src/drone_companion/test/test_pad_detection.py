"""Draw the pad as the downward camera would see it, then locate it."""
import math

import cv2
import numpy as np
import pytest

from drone_companion.height_estimation import quaternion_to_matrix
from drone_companion.pad_detection import (
    DICTIONARY, PAD_ID, detect_pad, pad_offset, quad_center)

F, W, H = 270.0, 640, 480
INTRINSICS = (F, F, W / 2, H / 2)
SIZE = 0.5
LEVEL = (1.0, 0.0, 0.0, 0.0)


def rotation(roll=0.0, pitch=0.0, yaw=0.0):
    r, p, y = roll / 2, pitch / 2, yaw / 2
    return (math.cos(r) * math.cos(p) * math.cos(y) + math.sin(r) * math.sin(p) * math.sin(y),
            math.sin(r) * math.cos(p) * math.cos(y) - math.cos(r) * math.sin(p) * math.sin(y),
            math.cos(r) * math.sin(p) * math.cos(y) + math.sin(r) * math.cos(p) * math.sin(y),
            math.cos(r) * math.cos(p) * math.sin(y) - math.sin(r) * math.sin(p) * math.cos(y))


def project(north, east, height, q):
    fwd, right, down = quaternion_to_matrix(q).T @ np.array([north, east, height])
    return W / 2 + F * right / down, H / 2 - F * fwd / down


def picture(north, east, height, q, marker_id=PAD_ID):
    side = 300
    marker = cv2.copyMakeBorder(
        cv2.aruco.drawMarker(DICTIONARY, marker_id, side), 50, 50, 50, 50,
        cv2.BORDER_CONSTANT, value=255)
    h = SIZE / 2
    # Marker picture corners, clockwise from top left, with its top toward north.
    ground = [(north + h, east - h), (north + h, east + h),
              (north - h, east + h), (north - h, east - h)]
    pixels = np.float32([project(n, e, height, q) for n, e in ground])
    source = np.float32([(50, 50), (50 + side, 50), (50 + side, 50 + side), (50, 50 + side)])
    warp = cv2.getPerspectiveTransform(source, pixels)
    gray = cv2.warpPerspective(marker, warp, (W, H), flags=cv2.INTER_AREA, borderValue=230)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


@pytest.mark.parametrize('q', [
    LEVEL, rotation(yaw=1.57), rotation(yaw=-2.5), rotation(roll=0.1, pitch=-0.08, yaw=0.7)])
@pytest.mark.parametrize('north,east,height', [(2.0, 1.5, 5.2), (-1.5, -1.0, 5.2), (0.1, 0, 1)])
def test_locates_the_pad(q, north, east, height):
    quad = detect_pad(picture(north, east, height, q))
    assert quad is not None
    found = pad_offset(quad_center(quad), INTRINSICS, q, height)
    assert found == pytest.approx((north, east), abs=0.05)


def test_no_pad_in_view():
    assert detect_pad(np.full((H, W, 3), 230, np.uint8)) is None


def test_other_markers_are_ignored():
    assert detect_pad(picture(0, 0, 3, LEVEL, marker_id=PAD_ID + 1)) is None


def test_camera_not_facing_the_ground_has_no_answer():
    assert pad_offset((320, 240), INTRINSICS, rotation(roll=1.6), 5.0) is None
