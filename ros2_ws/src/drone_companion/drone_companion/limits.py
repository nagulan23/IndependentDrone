"""The limits file and its geometry. No ROS imports.

Positions are (north, east, up) in metres from the start point. The supervisor keeps the drone
a margin inside each limit, because PX4's own position can be a few decimetres wrong.
"""
from dataclasses import dataclass, fields
import json
import math

EDGE_MARGIN_M = 1.5     # inside the geofence and the home radius
CEILING_MARGIN_M = 1.0
FLOOR_MARGIN_M = 0.3
REACTION_S = 0.6     # PX4 takes about 0.3 s to change over, and still speeds up meanwhile
BACK_INSIDE_M = 1.0  # how far inside the margins a stopped drone goes, away from the edge
BRAKING_M_S2 = 1.5   # on average, while a command that is repeated keeps pulling the other way
BRAKING_UP_M_S2 = 2.5


@dataclass(frozen=True)
class Limits:
    height_min_m: float
    height_max_m: float
    home_radius_m: float
    geofence: tuple  # (north, east) corners
    speed_mps: float
    speed_near_mps: float
    near_m: float
    obstacle_stop_m: float
    battery_reserve_points: float
    link_silence_s: float
    mission_time_s: float

    @classmethod
    def load(cls, path):
        """Every limit must be there and make sense: a drone without one must not start."""
        with open(path) as file:
            data = json.load(file)
        names = {f.name for f in fields(cls)}
        if set(data) != names:
            raise ValueError(f'{path}: missing or unknown limits: {sorted(names ^ set(data))}')
        fence = tuple((float(n), float(e)) for n, e in data.pop('geofence'))
        limits = cls(geofence=fence, **{k: float(v) for k, v in data.items()})
        numbers = [v for k, v in vars(limits).items() if k != 'geofence'] + [x for c in fence for x in c]
        if len(fence) < 3 or not all(math.isfinite(x) for x in numbers) or min(
                v for k, v in vars(limits).items() if k != 'geofence') <= 0:
            raise ValueError(f'{path}: every limit must be a positive number, and the geofence 3 corners or more')
        if limits.height_max_m - CEILING_MARGIN_M <= limits.height_min_m + FLOOR_MARGIN_M:
            raise ValueError(f'{path}: height_max_m must be well above height_min_m')
        if not inside(fence, 0.0, 0.0):
            raise ValueError(f'{path}: the start point is outside the geofence')
        return limits

    def as_dict(self):
        return {**vars(self), 'geofence': [list(c) for c in self.geofence]}


def inside(fence, north, east):
    hit = False
    for (n1, e1), (n2, e2) in zip(fence, fence[1:] + fence[:1]):
        if (e1 > east) != (e2 > east) and north < (n2 - n1) * (east - e1) / (e2 - e1) + n1:
            hit = not hit
    return hit


@dataclass(frozen=True)
class Edge:
    """How far inside one limit a place is, less its margin, and which way is out."""
    name: str
    room: float
    out: tuple  # unit vector (north, east, up)


def edges(limits, at, floor=True):
    """Every limit as seen from a place. Negative room: too close to the limit, or past it."""
    n, e, up = at
    found = [Edge('height limit', limits.height_max_m - CEILING_MARGIN_M - up, (0.0, 0.0, 1.0))]
    if floor:
        found.append(Edge('lowest height', up - limits.height_min_m - FLOOR_MARGIN_M, (0.0, 0.0, -1.0)))
    r = math.hypot(n, e)
    if r > 0.01:
        found.append(Edge('distance from home', limits.home_radius_m - EDGE_MARGIN_M - r, (n / r, e / r, 0.0)))
    within = inside(limits.geofence, n, e)
    walls = []
    for (n1, e1), (n2, e2) in zip(limits.geofence, limits.geofence[1:] + limits.geofence[:1]):
        dn, de = n2 - n1, e2 - e1
        length2 = dn * dn + de * de
        t = 0.0 if length2 == 0 else min(1.0, max(0.0, ((n - n1) * dn + (e - e1) * de) / length2))
        to_n, to_e = n1 + t * dn - n, e1 + t * de - e
        gap = math.hypot(to_n, to_e)
        if gap > 1e-6:
            walls.append((gap, (to_n / gap, to_e / gap, 0.0)))
        else:  # exactly on the edge: out is away from the start point
            walls.append((0.0, (n / max(r, 0.01), e / max(r, 0.01), 0.0)))
    if within:
        found += [Edge('geofence', gap - EDGE_MARGIN_M, out) for gap, out in walls]
    else:
        gap, back = min(walls)
        out = back if gap == 0 else tuple(-c for c in back)
        found.append(Edge('geofence', -gap - EDGE_MARGIN_M, out))
    return found


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def about_to_cross(limits, at, velocity, floor=True):
    """The first limit the drone could no longer stop inside of, or None."""
    for edge in edges(limits, at, floor):
        closing = dot(velocity, edge.out)
        braking = BRAKING_M_S2 if edge.out[2] == 0 else BRAKING_UP_M_S2
        if closing > 0.15 and edge.room <= closing * REACTION_S + closing ** 2 / (2 * braking):
            return edge.name
        if edge.room < -0.4:  # drifted or pushed into the margin
            return edge.name
    return None


def slowed(limits, at, velocity):
    """The velocity, made slow enough near a limit that about_to_cross never has to stop it."""
    share = 1.0
    for edge in edges(limits, at):
        closing = dot(velocity, edge.out)
        if closing > 0.1:
            braking = BRAKING_M_S2 if edge.out[2] == 0 else BRAKING_UP_M_S2
            room = max(0.0, edge.room) / 2  # the drone follows its command a little late
            most = braking * (math.sqrt(REACTION_S ** 2 + 2 * room / braking) - REACTION_S)
            share = min(share, max(0.1, most) / closing)
    return tuple(share * c for c in velocity)


def way_back(limits, at, floor=True):
    """Velocity that brings the drone well inside every margin; zero when it is. A command that is
    repeated all the time gains a little each time, so every stop has to win that back."""
    v = [0.0, 0.0, 0.0]
    for edge in edges(limits, at, floor):
        inside_by = BACK_INSIDE_M if edge.out[2] == 0 else 0.0
        if edge.room < inside_by:
            push = min(1.5, 0.3 + inside_by - edge.room)
            v = [a - push * b for a, b in zip(v, edge.out)]
    return tuple(v)


def allow(limits, target):
    """The target with its height trimmed into the limits, or None when it is out of bounds."""
    n, e, up = target
    up = min(max(up, limits.height_min_m + FLOOR_MARGIN_M), limits.height_max_m - CEILING_MARGIN_M)
    if any(edge.room < -1e-6 for edge in edges(limits, (n, e, up))):
        return None
    return (n, e, up)
