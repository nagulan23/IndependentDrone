"""The lidar's 3D points as the level ring the safety supervisor reads. No ROS or Gazebo imports.

The lidar leans with the drone, so one of its own rings would hit the ground whenever the drone
speeds up or brakes. level_scan() undoes the lean and keeps what is at the drone's own height.
ray_box() and scan() are the pretend lidar of the unit tests.
"""
import math

import numpy as np

INF = float('inf')
ANGLE_DEG, COUNT = 135, 271  # one range per degree
RANGE_MIN, RANGE_MAX = 0.1, 30.0
BAND_M = 0.5        # above and below the drone; the rings are 1 m apart at 30 m
GROUND_M = 0.3      # nothing this close to the ground counts,
GROUND_SLOPE = 0.05  # and more with distance: an attitude that is 3 degrees off lifts the ground


def points_of(msg):
    """The x, y and z of a PointCloud2, N x 3."""
    offset = {f.name: f.offset for f in msg.fields}
    kind = np.dtype({'names': ['x', 'y', 'z'], 'formats': ['<f4'] * 3,
                     'offsets': [offset[n] for n in 'xyz'], 'itemsize': msg.point_step})
    cloud = np.frombuffer(msg.data, kind)
    return np.stack([cloud['x'], cloud['y'], cloud['z']], axis=1)


def scan_rows(points, rows, columns):
    """The points of an even grid of rays as contracts.agent.Scan has them: lowest ring first, left to right turned into
    degrees right of the nose, and centimetres, 0 where nothing was hit."""
    far = np.linalg.norm(np.asarray(points, float), axis=1).reshape(rows, columns)[:, ::-1]
    seen = np.isfinite(far) & (far >= RANGE_MIN) & (far <= RANGE_MAX)
    return {'rows': rows, 'columns': columns, 'lowest': -30.0, 'row_step': 60 / (rows - 1), 'first': -float(ANGLE_DEG),
            'column_step': 2 * ANGLE_DEG / (columns - 1), 'ranges_cm': np.where(seen, np.round(np.where(seen, far, 0) * 100), 0).astype(int).ravel().tolist()}


def level_scan(points, q, height):
    """Horizontal distances (inf when nothing is there), one per degree, counter-clockwise from the nose.

    points: N x 3, forward, left and up from the drone, in its own leaning frame.
    q: PX4's attitude (w, x, y, z). height: metres above the ground.
    """
    ranges = np.full(COUNT, INF)
    points = np.asarray(points, float).reshape(-1, 3)
    x, y, z = (points[np.isfinite(points).all(axis=1)] * (1, -1, -1)).T  # forward, right, down
    qw, qx, qy, qz = (float(v) for v in q)
    north = (1 - 2 * (qy * qy + qz * qz)) * x + 2 * (qx * qy - qw * qz) * y + 2 * (qx * qz + qw * qy) * z
    east = 2 * (qx * qy + qw * qz) * x + (1 - 2 * (qx * qx + qz * qz)) * y + 2 * (qy * qz - qw * qx) * z
    up = -(2 * (qx * qz - qw * qy) * x + 2 * (qy * qz + qw * qx) * y + (1 - 2 * (qx * qx + qy * qy)) * z)
    heading = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    far = np.hypot(north, east)
    angle = (heading - np.arctan2(east, north) + math.pi) % (2 * math.pi) - math.pi
    index = np.rint(np.degrees(angle)).astype(int) + ANGLE_DEG
    keep = ((np.abs(up) <= BAND_M) & (height + up > GROUND_M + GROUND_SLOPE * far)
            & (far >= RANGE_MIN) & (far <= RANGE_MAX) & (index >= 0) & (index < COUNT))
    np.minimum.at(ranges, index[keep], far[keep])
    return ranges.tolist()


def ray_box(ox, oy, dx, dy, box):
    """Distance along a ray to a box seen from above, or None. box: (cx, cy, hx, hy, yaw)."""
    cx, cy, hx, hy, yaw = box
    c, s = math.cos(-yaw), math.sin(-yaw)
    # Work in the box's own frame, where it lines up with the axes.
    px, py = (ox - cx) * c - (oy - cy) * s, (ox - cx) * s + (oy - cy) * c
    rx, ry = dx * c - dy * s, dx * s + dy * c
    near, far = -INF, INF
    for p, r, h in ((px, rx, hx), (py, ry, hy)):
        if abs(r) < 1e-12:
            if abs(p) > h:
                return None
            continue
        t1, t2 = (-h - p) / r, (h - p) / r
        near, far = max(near, min(t1, t2)), min(far, max(t1, t2))
    if near > far or far < 0:
        return None
    return max(near, 0.0)


def scan(x, y, z, yaw, boxes, angle_min, angle_max, count, range_min, range_max):
    """Ranges (inf when nothing is hit) at height z from a sensor at x, y facing yaw.

    boxes: (cx, cy, hx, hy, yaw, z_low, z_high); only boxes that span height z are seen.
    Angles are counter-clockwise from the nose, as in ROS.
    """
    flat = [b[:5] for b in boxes if b[5] <= z <= b[6]]
    ranges = []
    for i in range(count):
        a = yaw + angle_min + (angle_max - angle_min) * i / (count - 1)
        dx, dy = math.cos(a), math.sin(a)
        best = INF
        for box in flat:
            d = ray_box(x, y, dx, dy, box)
            if d is not None and range_min <= d <= range_max and d < best:
                best = d
        ranges.append(best)
    return ranges
