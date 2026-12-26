"""A pretend 2D lidar for the simulation. No ROS or Gazebo imports.

The Gazebo lidar needs the Ogre 2 renderer, which crashes on this VM, so the simulation
computes the scan from the shapes in the world instead. The obstacle guard only reads a
LaserScan, so on a real drone a real lidar replaces this node and nothing else changes.
"""
import math

INF = float('inf')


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
