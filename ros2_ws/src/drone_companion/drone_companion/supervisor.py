"""What the safety supervisor decides, 20 times a second. No ROS imports.

It watches every flight, whoever commands it: PX4 modes started by the dashboard or by the search
node as well as targets from the drone service. When the drone could no longer stop inside a
limit or short of an obstacle it takes over, brakes, goes back inside, and hands over to Hold. It
brings the drone home on a low battery, a silent ground or a flight that has lasted too long.
"""
from collections import deque
from dataclasses import dataclass, field
import math
from typing import Optional

from drone_companion.limits import about_to_cross, allow, CEILING_MARGIN_M, slowed, way_back
from drone_companion.obstacle_guard import (
    IGNORE_BELOW_M, must_stop, nearest_ahead, stop_distance, travel_direction)

# PX4's vehicle_status.nav_state
LOITER, RETURN, DESCEND, TERMINATION, OFFBOARD, TAKEOFF, LAND, PRECLAND = 4, 5, 12, 13, 14, 17, 18, 20
LANDING = (LAND, PRECLAND)
NEAR_GROUND = (TAKEOFF, RETURN, *LANDING)  # these modes may be below the lowest height

CLEARANCE_M, OBSTACLE_REACTION_S, OBSTACLE_BRAKING = 3.0, 1.0, 2.0  # for flights commanded elsewhere
HALF_CONE = math.radians(35)
KEEP_EXTRA_M = 0.8      # own flights stop this much before obstacle_stop_m
CREEP_EXTRA_M = 1.3     # flights commanded elsewhere may not creep closer than this before it
BACK_AWAY_EXTRA_M = 1.8  # and are taken back to this
CLEAR_DISTANCE_M = 8.0  # a stop stays on record until the drone is this far from it
STOPPED_M_S = 0.3
SCAN_MAX_AGE_S = 0.5
PAUSE_AFTER_S = 1.5     # hover when the ground has been silent this long
SPEED_MARGIN_M_S = 0.4  # own flights stay this much under the speed limits' ceiling
CLIMB_STEP_M = 4.0
TAKE_OFF_S, LAND_S = 20.0, 5.0  # for PX4 to leave the ground, and to start landing
REMEMBER_S, REMEMBER_WITHIN_M, REACHES_M = 60.0, 8.0, 2.0  # things the lidar no longer sees
SLOW_EARLY_M = 2.0  # PX4 follows a slower command about half a second late
YAW_LEAD = 0.25  # radians ahead of the nose; PX4 then turns at about 40 degrees a second
DRAIN_WINDOW_S = 10.0
USUAL_DRAIN = 100 / 1200  # battery points a second, until measured
HOME_SPEED, HOME_CLIMB, HOME_DESCENT, HOME_HEIGHT = 4.0, 2.0, 1.0, 20.0
HOME_EXTRA_S = 12.0  # commands from elsewhere can slow the way home


@dataclass
class Scan:
    ranges: list
    angle_min: float
    angle_increment: float
    range_max: float

    def returns(self):
        """(distance, angle) of everything seen, without the drone's own frame."""
        return [(r, self.angle_min + i * self.angle_increment) for i, r in enumerate(self.ranges)
                if math.isfinite(r) and IGNORE_BELOW_M <= r < self.range_max]


@dataclass
class Seen:
    """What the drone's sensors say now."""
    now: float
    at: tuple               # north, east, up (m)
    velocity: tuple         # north, east, up (m/s)
    heading: float          # radians, clockwise from north
    nav_state: int
    flying: bool            # armed and off the ground
    battery: Optional[float] = None  # percent
    scan: Optional[Scan] = None      # None when stale


@dataclass
class Command:
    """What to tell PX4: `mode` is None (leave it), 'offboard', 'hold', 'return', 'land' or 'take_off' (to `up`)."""
    mode: Optional[str] = None
    velocity: tuple = (0.0, 0.0, 0.0)
    yaw: Optional[float] = None
    up: Optional[float] = None


@dataclass
class Target:
    """One flight asked for by the drone service: `kind` is fly, take_off or land."""
    id: int
    point: tuple
    face: Optional[float]  # heading on arrival (radians); None keeps the one it has then
    state: str = 'flying'  # flying, arrived, failed
    error: Optional[str] = None
    reason: Optional[str] = None
    kind: str = 'fly'
    asked_at: float = 0.0
    begun: bool = False  # PX4 is landing


class Refused(Exception):
    def __init__(self, error, reason):
        super().__init__(reason)
        self.error, self.reason = error, reason


def turn(a, b):
    """The shortest turn from heading b to heading a."""
    return (a - b + math.pi) % (2 * math.pi) - math.pi


def length(v):
    return math.sqrt(sum(c * c for c in v))


@dataclass
class Supervisor:
    limits: object
    target: Optional[Target] = None
    session: bool = False       # the drone service is flying (Offboard mode is ours)
    returning: Optional[str] = None
    blocked: Optional[dict] = None  # the last stop
    braking: bool = False
    seen: Optional[Seen] = None
    contact_at: float = 0.0
    nearest: Optional[float] = None
    drain: float = USUAL_DRAIN
    _next_id: int = 1
    _engaged_at: Optional[float] = None  # when Offboard was asked for; None once it is on
    _took_off_at: Optional[float] = None
    _hold_until: float = 0.0
    _resume_return: bool = False
    _return_seen: bool = False
    _climb_to: Optional[float] = None
    _retry_at: float = 0.0
    _too_fast_since: Optional[float] = None
    _stopped_by: Optional[str] = None
    _last_velocity: tuple = (0.0, 0.0, 0.0)
    _last_at: float = 0.0
    _battery: deque = field(default_factory=deque)
    _things: dict = field(default_factory=dict)  # half-metre square (north, east): (time, height) seen there

    # --- Asked by the drone service ----------------------------------------------------------
    def fly(self, point, face=None):
        """Start flying to a point. Gives the Target; raises Refused when it is not allowed."""
        seen = self.seen
        if seen is None or not seen.flying or seen.nav_state in (*LANDING, TAKEOFF):
            raise Refused('Lost', 'the drone is not in the air, or is taking off or landing')
        self._must_be_free()
        if not all(math.isfinite(c) for c in point):
            raise Refused('LimitReached', 'the target is not a place')
        trimmed = allow(self.limits, point)
        if trimmed is None:
            raise Refused('LimitReached', 'the target is outside the geofence or too far from home')
        self._aim_for(trimmed, face)
        if not self.session:
            self._engage(seen)
        return self.target

    def take_off(self, up):
        """Take off to a height, trimmed into the limits. PX4 climbs; the target's end is flown like any other."""
        seen = self.seen
        if seen is None:
            raise Refused('Lost', 'PX4 gives no position yet')
        if seen.flying:
            raise Refused('Lost', 'the drone is already in the air')
        if not math.isfinite(up):
            raise Refused('LimitReached', 'the target is not a height')
        if seen.battery is not None and seen.battery <= self._battery_needed(seen):
            raise Refused('LimitReached', 'the battery is too low to take off')
        trimmed = allow(self.limits, (*seen.at[:2], up))
        if trimmed is None:
            raise Refused('LimitReached', 'the drone is outside the geofence or too far from home')
        return self._aim_for(trimmed, kind='take_off')

    def land(self):
        """Land where the drone is."""
        seen = self.seen
        if seen is None or not seen.flying:
            raise Refused('Lost', 'the drone is not in the air')
        self._must_be_free()
        self._aim_for(seen.at, kind='land')
        self.session = False
        return self.target

    def _must_be_free(self):
        if self.returning:
            raise Refused('LimitReached', f'the drone is going home: {self.returning}')
        if self.stopping:
            raise Refused('Blocked', 'the drone is stopping')

    def _aim_for(self, point, face=None, kind='fly'):
        self._end('Lost', 'another target replaced this one')
        self.target = Target(self._next_id, point, face, kind=kind, asked_at=self.seen.now)
        self._next_id += 1
        self.contact_at = self.seen.now
        return self.target

    def _engage(self, seen):
        self.session, self._engaged_at, self._last_velocity = True, seen.now, seen.velocity

    def _under_way(self, kind):
        return bool(self.target and self.target.kind == kind and self.target.state == 'flying')

    def contact(self):
        """The Mac was heard."""
        if self.seen:
            self.contact_at = self.seen.now

    # --- Each tick ----------------------------------------------------------------------------
    def step(self, seen):
        self.seen = seen
        self._watch_battery(seen)
        if not seen.flying:
            if self._under_way('take_off') and seen.now - self.target.asked_at < TAKE_OFF_S:
                # PX4 climbs too fast to stop at the height limit; the last metres there are flown slowly by _fly.
                return Command('take_off', up=min(self.target.point[2], self.limits.height_max_m - CEILING_MARGIN_M - 2))
            if self._under_way('take_off'):
                self._end('Lost', 'PX4 did not take off')
            if self._under_way('land'):
                self.target.state = 'arrived'
            self._landed()
            return Command()
        if self._took_off_at is None:
            self._took_off_at = seen.now
        if seen.nav_state in (DESCEND, TERMINATION):  # PX4's last resorts
            self._leave_session('PX4 is landing in an emergency')
            return Command()
        self.nearest = self._nearest(seen)
        if self.blocked and math.dist(seen.at, self.blocked['at']) > CLEAR_DISTANCE_M:
            self.blocked = None
        self._notice_takeover(seen)
        if self._under_way('take_off') and not self.session and seen.nav_state != TAKEOFF:
            if seen.nav_state == LOITER:  # PX4 has climbed; the drone service flies from here on
                self._engage(seen)
            else:
                self._end('Lost', 'another command took over')
        self._must_go_home(seen)

        stop = self._danger(seen)
        if stop:
            self._stop(seen, *stop)
        if self.braking:
            return self._brake(seen)
        if self.returning:
            return self._go_home(seen)
        if self.session:
            return self._fly(seen)
        if self._under_way('land'):
            return self._land(seen)
        if self.stopping:
            return Command('hold')
        return Command()

    @property
    def stopping(self):
        """Until PX4 is in Hold again; a command given before that would be lost."""
        seen = self.seen
        return self.braking or bool(
            seen and not self.session and seen.now < self._hold_until and seen.nav_state == OFFBOARD)

    def state(self):
        return 'returning' if self.returning else 'blocked' if self.blocked else 'clear'

    def minutes_left(self):
        """Until the battery or the flight time sends the drone home."""
        if self.seen is None or self.seen.battery is None:
            return 0.0
        left = (self.seen.battery - self._battery_needed(self.seen)) / self.drain
        flown = 0.0 if self._took_off_at is None else self.seen.now - self._took_off_at
        return max(0.0, min(left, self.limits.mission_time_s - flown)) / 60

    def _nearest(self, seen):
        """The nearest thing in any direction. What lies behind, where the lidar does not see, is
        remembered from when it was in view."""
        if seen.scan is None:
            return None
        n, e, up = seen.at
        returns = seen.scan.returns()
        edge = -seen.scan.angle_min
        best = min((r for r, _ in returns), default=None)
        for square, (when, height) in list(self._things.items()):
            to_n, to_e = square[0] / 2 - n, square[1] / 2 - e
            if abs(turn(seen.heading, math.atan2(to_e, to_n))) < edge or seen.now - when > REMEMBER_S:
                del self._things[square]  # in view now: the scan says whether it is still there
            else:  # how far up and down it reaches is not known
                distance = math.hypot(to_n, to_e, max(0.0, abs(height - up) - REACHES_M))
                best = distance if best is None else min(best, distance)
        for r, angle in returns:
            if r < REMEMBER_WITHIN_M:
                bearing = seen.heading - angle
                self._things[round(2 * (n + r * math.cos(bearing))), round(2 * (e + r * math.sin(bearing)))] = (seen.now, up)
        return best

    # --- Going home ---------------------------------------------------------------------------
    def _watch_battery(self, seen):
        """How fast the battery drains, from the last few seconds; never less than the usual rate."""
        if seen.battery is None or not seen.flying:
            self._battery.clear()
            self.drain = USUAL_DRAIN
            return
        self._battery.append((seen.now, seen.battery))
        while seen.now - self._battery[0][0] > DRAIN_WINDOW_S:
            self._battery.popleft()
        then, had = self._battery[0]
        if seen.now - then > DRAIN_WINDOW_S / 2:
            self.drain = max(USUAL_DRAIN, (had - seen.battery) / (seen.now - then))

    def _battery_needed(self, seen):
        """Points to fly home and land, plus the reserve."""
        north, east, up = seen.at
        high = max(up, HOME_HEIGHT) if math.hypot(north, east) > 10 else up
        seconds = HOME_EXTRA_S + math.hypot(north, east) / HOME_SPEED + (high - up) / HOME_CLIMB + high / HOME_DESCENT
        return self.limits.battery_reserve_points + seconds * self.drain

    def _must_go_home(self, seen):
        if self.returning in ('low battery', 'flight time used up') or seen.nav_state in LANDING:
            return
        reason = None
        if seen.battery is not None and seen.battery <= self._battery_needed(seen):
            reason = 'low battery'
        elif seen.now - self._took_off_at > self.limits.mission_time_s:
            reason = 'flight time used up'
        elif self.session and seen.now - self.contact_at > self.limits.link_silence_s:
            reason = 'no contact with the Mac'
        if reason and reason != self.returning:
            self._set_returning(reason)

    def _set_returning(self, reason):
        self._end('LimitReached', f'the drone is going home: {reason}')
        self.session, self.returning = False, reason
        self._return_seen, self._climb_to, self._retry_at = False, None, 0.0

    def _go_home(self, seen):
        if self._climb_to is not None:
            if seen.at[2] < self._climb_to - 0.3:
                return self._move(seen, (0.0, 0.0, 1.0))
            self._climb_to = None
            self._return_seen = False
        if seen.nav_state in (RETURN, *LANDING):
            self._return_seen = True
            return Command()
        if self._return_seen and self.returning not in ('low battery', 'flight time used up'):
            self.returning = None  # a person has taken over, and may
            return Command()
        return Command('return') if seen.now >= self._retry_at else Command('hold')

    # --- Stopping -------------------------------------------------------------------------------
    def _danger(self, seen):
        """(reason, obstacle distance or None) when the drone has to stop now."""
        vn, ve, _ = seen.velocity
        speed = math.hypot(vn, ve)
        if self._climb_to is None:
            ahead = self._obstacle(seen, speed)
            if ahead is not None:
                return 'obstacle', ahead
        floor = seen.nav_state not in NEAR_GROUND and not self.returning
        limit = about_to_cross(self.limits, seen.at, seen.velocity, floor)
        if limit:
            return limit, None
        if speed <= self.limits.speed_mps * 1.15:
            self._too_fast_since = None
        elif self._too_fast_since is None:
            self._too_fast_since = seen.now
        elif seen.now - self._too_fast_since > 0.3:
            return 'speed limit', None
        return None

    def _obstacle(self, seen, speed):
        if seen.scan is None:
            return None
        scan = seen.scan
        direction = travel_direction(seen.velocity[0], seen.velocity[1], seen.heading)
        if not self.session and speed >= 0.4:
            nearest = nearest_ahead(scan.ranges, scan.angle_min, scan.angle_increment, direction, HALF_CONE, scan.range_max)
            if must_stop(speed, nearest, CLEARANCE_M, OBSTACLE_REACTION_S, OBSTACLE_BRAKING):
                return nearest
        if seen.nav_state in (*LANDING, TAKEOFF):
            return None
        # Creeping closer, too slowly for the rule above.
        keep = self.limits.obstacle_stop_m + (KEEP_EXTRA_M / 2 if self.session else CREEP_EXTRA_M)
        close = [r for r, a in scan.returns() if r < keep and speed * math.cos(a - direction) > 0.12]
        return min(close, default=None)

    def _stop(self, seen, reason, obstacle):
        if not self.braking:
            self._resume_return = bool(self.returning) or seen.nav_state == RETURN
        self.braking = True
        self._stopped_by = reason
        speed = math.hypot(*seen.velocity[:2])
        self.blocked = {'at': seen.at, 'reason': reason, 'speed': speed, 'obstacle': obstacle}
        if self.target and self.target.state == 'flying':
            self._end('Blocked' if reason == 'obstacle' else 'LimitReached',
                      f'{obstacle:.1f} m from an obstacle' if obstacle is not None else reason)

    def _brake(self, seen):
        floor = not self._resume_return and seen.nav_state not in NEAR_GROUND
        back = way_back(self.limits, seen.at, floor)
        if seen.scan and self._stopped_by == 'obstacle':
            r, angle = min(seen.scan.returns(), default=(math.inf, 0.0))
            keep = self.limits.obstacle_stop_m + (KEEP_EXTRA_M / 4 if self.session else BACK_AWAY_EXTRA_M)
            if r < keep:  # back away from it
                bearing, push = seen.heading - angle, min(0.8 * self.limits.speed_near_mps, 0.3 + keep - r)
                back = (back[0] - push * math.cos(bearing), back[1] - push * math.sin(bearing), back[2])
        if any(back) or length(seen.velocity) > STOPPED_M_S or seen.nav_state != OFFBOARD:
            self._last_velocity = back
            return Command('offboard', back)
        self.braking = False
        if self._resume_return:
            if not self.returning:
                self._set_returning('the return was interrupted')
            ceiling = self.limits.height_max_m - CEILING_MARGIN_M - 0.5
            if self._stopped_by == 'obstacle' and seen.at[2] < ceiling - 0.5:
                self._climb_to = min(seen.at[2] + CLIMB_STEP_M, ceiling)
            elif self._stopped_by == 'obstacle':
                self._retry_at = seen.now + 10  # as high as allowed and still in the way
            self._return_seen = False
            return self._go_home(seen)
        if self.session:
            return Command('offboard')
        self._hold_until = seen.now + 3
        return Command('hold')

    # --- Flying to a target ---------------------------------------------------------------------
    def _fly(self, seen):
        target = self.target
        if seen.now - self.contact_at > PAUSE_AFTER_S:
            return self._move(seen, (0.0, 0.0, 0.0))
        to = tuple(b - a for a, b in zip(seen.at, target.point))
        flat, distance = math.hypot(*to[:2]), length(to)
        if target.state != 'flying':  # stay where the flight ended
            if target.state == 'failed':
                return self._move(seen, (0.0, 0.0, 0.0))
            return self._move(seen, tuple(max(-0.5, min(0.5, 0.8 * c)) for c in to), target.face)
        yaw = target.face
        if flat > 1.5:
            yaw = math.atan2(to[1], to[0])  # the lidar does not see behind, so face the way
            if abs(turn(yaw, seen.heading)) > math.radians(20):
                return self._move(seen, (0.0, 0.0, 0.0), yaw)
        turned = yaw is None or abs(turn(yaw, seen.heading)) < math.radians(5)
        if distance < 0.35 and length(seen.velocity) < STOPPED_M_S and turned:
            target.state = 'arrived'
            target.face = seen.heading if target.face is None else target.face
            return self._move(seen, (0.0, 0.0, 0.0), target.face)
        if flat > 0.5:
            if seen.scan is None:
                self._end('Blocked', 'the lidar gives nothing, so the way cannot be checked')
                return self._move(seen, (0.0, 0.0, 0.0))
            direction = travel_direction(to[0], to[1], seen.heading)
            keep = self.limits.obstacle_stop_m + KEEP_EXTRA_M
            ahead = min((r for r, a in seen.scan.returns() if r < keep and math.cos(a - direction) > 0.2), default=None)
            if ahead is not None:
                self._stop(seen, 'obstacle', ahead)
                return self._brake(seen)
        speed = min(self.limits.speed_mps - SPEED_MARGIN_M_S, distance, math.sqrt(1.6 * distance))
        if self.nearest is not None:
            slow = 0.85 * self.limits.speed_near_mps
            room = max(0.0, self.nearest - self.limits.near_m - SLOW_EARLY_M)
            speed = min(speed, math.sqrt(slow ** 2 + room))
        v = tuple(c / max(distance, 1e-6) * speed for c in to)
        return self._move(seen, slowed(self.limits, seen.at, v), yaw)

    def _land(self, seen):
        target = self.target
        if seen.nav_state in LANDING:
            target.begun = True
        elif target.begun:
            self._end('Lost', 'another command took over')
        elif seen.now - target.asked_at > LAND_S:
            self._end('Lost', 'PX4 did not accept the landing')
        else:
            return Command('land')
        return Command()

    def _move(self, seen, velocity, yaw=None):
        """An Offboard command that speeds up gently and slows down at once."""
        vertical = max(-1.0, min(2.0, velocity[2]))
        wanted = (velocity[0], velocity[1], vertical)
        step = 2.0 * min(0.2, max(0.0, seen.now - self._last_at))
        change = tuple(b - a for a, b in zip(self._last_velocity, wanted))
        if length(wanted) > length(self._last_velocity) and length(change) > step:
            wanted = tuple(a + c * step / length(change) for a, c in zip(self._last_velocity, change))
        self._last_velocity, self._last_at = wanted, seen.now
        if yaw is not None:  # a big step makes PX4 turn so hard that the drone sinks
            yaw = seen.heading + max(-YAW_LEAD, min(YAW_LEAD, turn(yaw, seen.heading)))
        return Command('offboard', wanted, yaw)

    # --- Ends -------------------------------------------------------------------------------------
    def _notice_takeover(self, seen):
        """Offboard is ours, so another mode means somebody else commands the drone."""
        if not self.session or self.braking:
            return
        if seen.nav_state == OFFBOARD:
            self._engaged_at = None
        elif self._engaged_at is None:
            self._leave_session('another command took over')
        elif seen.now - self._engaged_at > 3:
            self._leave_session('PX4 did not accept the flight')

    def _leave_session(self, reason):
        self._end('Lost', reason)
        self.session = False

    def _end(self, error, reason):
        if self.target and self.target.state == 'flying':
            self.target.state, self.target.error, self.target.reason = 'failed', error, reason

    def _landed(self):
        self._leave_session('the drone is on the ground')
        self.returning = self.blocked = self._took_off_at = self._climb_to = self.nearest = None
        self.braking = self._resume_return = False
        self._things.clear()

    # --- For the dashboard and the search node ------------------------------------------------------
    def guard(self):
        """What /companion/guard has always said, with the reason of a stop added."""
        seen = self.seen
        speed = 0.0 if seen is None else math.hypot(*seen.velocity[:2])
        blocked = self.blocked and {
            'obstacle_meters': None if self.blocked['obstacle'] is None else round(self.blocked['obstacle'], 2),
            'speed': round(self.blocked['speed'], 2), 'north': self.blocked['at'][0], 'east': self.blocked['at'][1],
            'reason': self.blocked['reason']}
        no_lidar = seen is None or seen.scan is None
        return {'state': 'blocked' if blocked else 'waiting for the lidar' if no_lidar else 'clear',
                'stopping': self.stopping, 'nearest_meters': None if self.nearest is None else round(self.nearest, 2),
                'speed': round(speed, 2), 'blocked': blocked,
                'stop_distance_meters': round(stop_distance(
                    speed, CLEARANCE_M, OBSTACLE_REACTION_S, OBSTACLE_BRAKING), 1)}
