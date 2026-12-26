"""Decide whether the drone is about to hit something. No ROS imports.

Angles are counter-clockwise from the nose, as in a ROS LaserScan.
"""
import math

IGNORE_BELOW_M = 0.5  # the drone's own frame


def stop_distance(speed, clearance, reaction_s, decel):
    """How far ahead an obstacle must be before the drone has to react."""
    return clearance + speed * reaction_s + speed * speed / (2.0 * decel)


def nearest_ahead(ranges, angle_min, angle_increment, direction, half_cone, range_max):
    """Closest return within half_cone of the direction of travel, or None if clear."""
    best = None
    for i, r in enumerate(ranges):
        if not math.isfinite(r) or r < IGNORE_BELOW_M or r >= range_max:
            continue
        a = angle_min + i * angle_increment
        diff = (a - direction + math.pi) % (2 * math.pi) - math.pi
        if abs(diff) <= half_cone and (best is None or r < best):
            best = r
    return best


def travel_direction(vn, ve, heading):
    """Direction of travel as a scan angle, from NED velocity and the nose bearing (radians)."""
    return -(math.atan2(ve, vn) - heading)  # compass bearings run clockwise, scan angles counter-clockwise


def must_stop(speed, nearest, clearance, reaction_s, decel, min_speed=0.4):
    return speed >= min_speed and nearest is not None and nearest <= stop_distance(
        speed, clearance, reaction_s, decel)
