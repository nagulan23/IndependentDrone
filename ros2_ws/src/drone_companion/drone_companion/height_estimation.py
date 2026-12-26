"""Measure a tree's height from one camera frame. No ROS imports.

The drone knows its height above the ground and its attitude. The ray to the tree's
base meets the ground at one distance; the ray to the top, at that same distance,
gives the height. Assumes flat ground and an upright tree.

Axes: body and camera are forward/right/down, the world is north/east/down.
"""
from collections import deque
import math
import statistics

import cv2
import numpy as np

# OpenCV hue runs 0-179. The saturation floor drops grey ground, sky and drone parts.
CANOPY = ((35, 80, 20), (85, 255, 255))
TRUNK = ((5, 80, 15), (25, 255, 220))
MIN_AREA_FRACTION = 0.0005
MIN_CANOPY_FRACTION = 0.3


def quaternion_to_matrix(q):
    """Body-to-world rotation from a PX4 (w, x, y, z) quaternion."""
    w, x, y, z = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def detect_tree(bgr):
    """Find the largest green-and-brown object that is fully in frame, or None."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    canopy = cv2.inRange(hsv, *CANOPY)
    mask = cv2.bitwise_or(canopy, cv2.inRange(hsv, *TRUNK))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, area = (int(v) for v in stats[label])
    rows, cols = mask.shape
    if area < MIN_AREA_FRACTION * rows * cols:
        return None
    if x <= 0 or y <= 0 or x + w >= cols or y + h >= rows:
        return None  # part of the tree is outside the picture
    body = labels == label
    if np.count_nonzero(canopy[body]) < MIN_CANOPY_FRACTION * area:
        return None
    return {
        'box': (x, y, w, h),
        'top': (float(np.mean(np.flatnonzero(body[y]))), float(y)),
        # The ground contact is the lower edge of the last row.
        'base': (float(np.mean(np.flatnonzero(body[y + h - 1]))), float(y + h)),
    }


def estimate_height(top, base, intrinsics, q, camera_height):
    """Return (tree height, ground distance) in metres, or None if not solvable."""
    fx, fy, cx, cy = intrinsics
    rotation = quaternion_to_matrix(q)

    def ray(pixel):
        return rotation @ np.array([1.0, (pixel[0] - cx) / fx, (pixel[1] - cy) / fy])

    to_base, to_top = ray(base), ray(top)
    if to_base[2] <= 0.02:
        return None  # at or above the horizon, so it never meets the ground
    distance = camera_height * math.hypot(to_base[0], to_base[1]) / to_base[2]
    height = camera_height - distance * to_top[2] / math.hypot(to_top[0], to_top[1])
    return (float(height), float(distance)) if height > 0 else None


class HeightFilter:
    """Median of recent estimates; stable once enough of them agree."""

    def __init__(self, size=15, max_spread=0.5):
        self.max_spread = max_spread
        self.values = deque(maxlen=size)

    def reset(self):
        self.values.clear()

    def add(self, height):
        self.values.append(height)
        median = statistics.median(self.values)
        spread = max(self.values) - min(self.values)
        filled = len(self.values) / self.values.maxlen
        return {
            'height': median,
            'spread': spread,
            'samples': len(self.values),
            'stable': filled == 1.0 and spread <= self.max_spread,
            'confidence': filled * max(0.0, 1.0 - spread / median),
        }
