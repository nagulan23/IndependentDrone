"""Find the landing pad's ArUco marker and where it is. No ROS imports.

The camera points straight down with the top of the picture toward the drone's nose.
"""
import cv2
import numpy as np

from drone_companion.height_estimation import quaternion_to_matrix

PAD_ID = 0
DICTIONARY = cv2.aruco.Dictionary_get(cv2.aruco.DICT_4X4_50)


def detect_pad(bgr):
    """Return the pad marker's four corner pixels (4x2 array), or None."""
    params = cv2.aruco.DetectorParameters_create()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = cv2.aruco.detectMarkers(gray, DICTIONARY, parameters=params)
    if ids is None:
        return None
    for quad, marker_id in zip(corners, ids.ravel()):
        if marker_id == PAD_ID:
            return quad.reshape(4, 2)
    return None


def quad_center(quad):
    """Where the diagonals cross: the marker's true centre even when seen at an angle."""
    a, b, c, d = np.hstack([quad, np.ones((4, 1))])
    p = np.cross(np.cross(a, c), np.cross(b, d))
    return float(p[0] / p[2]), float(p[1] / p[2])


def pad_offset(pixel, intrinsics, q, camera_height):
    """North and east metres from the drone to the pad on flat ground, or None."""
    fx, fy, cx, cy = intrinsics
    ray = quaternion_to_matrix(q) @ np.array(
        [-(pixel[1] - cy) / fy, (pixel[0] - cx) / fx, 1.0])
    if ray[2] <= 0.1:
        return None
    scale = camera_height / ray[2]
    return float(ray[0] * scale), float(ray[1] * scale)
