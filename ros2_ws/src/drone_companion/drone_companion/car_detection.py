"""Find a red car in a camera frame and work out where it is. No ROS imports.

Camera axes are forward/right/down. The camera orientation is a (w, x, y, z)
quaternion in north/east/down, so this works for any gimbal angle.
"""
import math

import cv2
import numpy as np

from drone_companion.height_estimation import quaternion_to_matrix

# Red wraps around hue 0 in OpenCV (0-179). The saturation floor ignores grey and brown.
RED = (((0, 120, 50), (8, 255, 255)), ((172, 120, 50), (179, 255, 255)))
MIN_AREA_PX = 120
CAR_CENTER_HEIGHT_M = 0.7


def detect_car(bgr):
    """Return the largest red blob as {'center', 'box', 'area'}, or None."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.bitwise_or(cv2.inRange(hsv, *RED[0]), cv2.inRange(hsv, *RED[1]))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, area = (int(v) for v in stats[label])
    if area < MIN_AREA_PX:
        return None
    return {'center': (float(centroids[label][0]), float(centroids[label][1])),
            'box': (x, y, w, h), 'area': area}


def ray_to(pixel, intrinsics, camera_q):
    """Unit direction (north, east, down) of the line of sight through a pixel."""
    fx, fy, cx, cy = intrinsics
    ray = quaternion_to_matrix(camera_q) @ np.array(
        [1.0, (pixel[0] - cx) / fx, (pixel[1] - cy) / fy])
    return ray / np.linalg.norm(ray)


def ground_offset(ray, camera_height, target_height=CAR_CENTER_HEIGHT_M):
    """North and east metres to where the ray meets the plane at the car's mid-height."""
    drop = camera_height - target_height
    if ray[2] <= 0.02 or drop <= 0:
        return None  # looking at or above the horizon, or below the car's own height
    scale = drop / ray[2]
    return float(ray[0] * scale), float(ray[1] * scale)


def yaw_of(q):
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def gimbal_to_centre(ray, drone_yaw):
    """Gimbal pitch and yaw in degrees (yaw relative to the nose) that centre this ray."""
    pitch = -math.degrees(math.atan2(ray[2], math.hypot(ray[0], ray[1])))
    yaw = math.degrees(math.atan2(ray[1], ray[0]) - drone_yaw)
    return pitch, (yaw + 180.0) % 360.0 - 180.0
