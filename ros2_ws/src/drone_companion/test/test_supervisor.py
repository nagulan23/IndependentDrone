"""The supervisor against a simple drone: a point that follows the last command with limited braking."""
import json
import math
from pathlib import Path

import pytest

from drone_companion import supervisor as sup
from drone_companion.limits import about_to_cross, allow, edges, inside, Limits
from drone_companion.sim_lidar import scan as lidar
from drone_companion.supervisor import Refused, Scan, Seen, Supervisor

WORLD = Path(__file__).parents[4] / 'simulation/worlds/companion.limits.json'
LIMITS = Limits.load(WORLD)
DT = 0.05
LAG = 4  # ticks
SWEEP = math.radians(135)


class Drone:
    """PX4 and the air. `plan` is what a plain PX4 mode flies: a function giving a velocity."""

    def __init__(self, at=(0.0, 0.0, 5.0), nav=sup.LOITER, limits=LIMITS, walls=(), flying=True):
        self.s = Supervisor(limits)
        self.at, self.v, self.heading, self.nav = at, (0.0, 0.0, 0.0), 0.0, nav
        self.now, self.battery, self.drain, self.flying, self.lidar = 100.0, 90.0, 100 / 1200, flying, True
        self.walls = walls  # (north, east, half north, half east, top)
        self.plan = lambda: (0.0, 0.0, 0.0)
        self.track = [at]
        self.talking = True
        self.asked = []  # modes on their way: PX4 takes about 0.2 s to change over
        self.tick()

    def scan(self):
        boxes = [(e, n, he, hn, 0.0, 0.0, top) for n, e, hn, he, top in self.walls]
        ranges = lidar(self.at[1], self.at[0], self.at[2], math.pi / 2 - self.heading, boxes, -SWEEP, SWEEP, 271, 0.1, 30)
        return Scan(ranges, -SWEEP, 2 * SWEEP / 270, 30)

    def tick(self):
        self.now += DT
        self.battery -= self.drain * DT
        seen = Seen(self.now, self.at, self.v, self.heading, self.nav, self.flying, self.battery,
                    self.scan() if self.lidar else None)
        command = self.s.step(seen)
        if self.talking:
            self.s.contact()
        nav = command.mode and {'offboard': sup.OFFBOARD, 'hold': sup.LOITER, 'return': sup.RETURN}[command.mode]
        self.asked.append(nav if nav != self.nav else None)
        mode = self.asked.pop(0) if len(self.asked) > LAG else None
        if mode:
            self.nav = mode
            if mode == sup.LOITER:
                self.plan = lambda: (0.0, 0.0, 0.0)
        if self.nav == sup.OFFBOARD:
            wanted = command.velocity
            if command.yaw is not None:
                self.heading += max(-0.05, min(0.05, sup.turn(command.yaw, self.heading)))
        elif self.nav == sup.RETURN:
            wanted = self.fly_home()
        else:
            wanted = self.plan()
        change = [b - a for a, b in zip(self.v, wanted)]
        size = max(sup.length(change), 1e-9)
        self.v = tuple(a + c * min(1, (3 if self.nav == sup.OFFBOARD else 2) * DT / size) for a, c in zip(self.v, change))
        self.at = tuple(a + b * DT for a, b in zip(self.at, self.v))
        self.track.append(self.at)

    def fly_home(self):
        n, e, up = self.at
        d = math.hypot(n, e)
        if d < 1:
            return (0, 0, -1)
        speed = min(5, d)
        return (-n / d * speed, -e / d * speed, 0) if up >= 19 or d < 10 else (0, 0, 2)

    def run(self, seconds, until=lambda: False):
        for _ in range(int(seconds / DT)):
            self.tick()
            if until():
                return True
        return False

    def flies(self, *velocity):
        """A plain PX4 mode takes over with this velocity, as a new command from elsewhere does."""
        self.nav, self.plan = sup.LOITER, lambda: velocity


# --- The file and its geometry ------------------------------------------------------------------

def test_the_limits_file_has_the_design_values():
    assert (LIMITS.height_max_m, LIMITS.home_radius_m, LIMITS.speed_mps, LIMITS.obstacle_stop_m) == (30, 80, 5, 2)


@pytest.mark.parametrize('change', [
    {'height_max_m': None}, {'extra': 1}, {'speed_mps': -1}, {'geofence': [[0, 0], [1, 1]]},
    {'geofence': [[10, 10], [20, 10], [20, 20]]}, {'height_max_m': float('nan')}])
def test_a_wrong_limits_file_is_refused(tmp_path, change):
    data = {**json.loads(WORLD.read_text()), **change}
    path = tmp_path / 'limits.json'
    path.write_text(json.dumps({k: v for k, v in data.items() if v is not None}))
    with pytest.raises(ValueError):
        Limits.load(path)


def test_targets_are_trimmed_in_height_and_refused_outside():
    assert allow(LIMITS, (10, 10, 200)) == (10, 10, 29)
    assert allow(LIMITS, (10, 10, -5)) == (10, 10, 1.8)
    assert allow(LIMITS, (69.5, 0, 5)) is None    # in the geofence's margin
    assert allow(LIMITS, (100, 0, 5)) is None
    assert allow(LIMITS, (57, 57, 5)) is None     # inside the fence, 80.6 m from home


def test_outside_the_fence_the_way_out_still_points_out():
    fence = [e for e in edges(LIMITS, (75.0, 0.0, 5.0)) if e.name == 'geofence']
    assert len(fence) == 1 and fence[0].room < 0 and fence[0].out == pytest.approx((1, 0, 0))
    assert not inside(LIMITS.geofence, 75, 0)


def test_faster_needs_more_room():
    assert about_to_cross(LIMITS, (58, 0, 5), (5, 0, 0)) == 'geofence'
    assert about_to_cross(LIMITS, (58, 0, 5), (1, 0, 0)) is None
    assert about_to_cross(LIMITS, (58, 0, 5), (-5, 0, 0)) is None


# --- Flights commanded by somebody else ------------------------------------------------------------

@pytest.mark.parametrize('velocity, reason', [
    ((0, 0, 3), 'height limit'), ((0, 0, -1.5), 'lowest height'), ((5, 0, 0), 'geofence'), ((-5, 0, 0), 'geofence'),
    ((0, 5, 0), 'geofence'), ((3.5, 3.5, 0), 'distance from home'), ((-2, -4.5, 1), 'distance from home')])
def test_a_command_that_never_stops_is_stopped_inside_every_limit(velocity, reason):
    d = Drone(at=(0.0, 0.0, 10.0))
    d.flies(*velocity)
    assert d.run(40, lambda: d.s.blocked)
    assert d.s.blocked['reason'] == reason
    for i in range(800):  # and it keeps being sent, twice a second
        if i % 10 == 0:
            d.flies(*velocity)
        d.tick()
    assert all(1.5 <= up <= 30 and math.hypot(n, e) <= 80 and inside(LIMITS.geofence, n, e) for n, e, up in d.track)
    assert d.s.guard()['blocked']['reason']


def test_too_fast_is_stopped():
    d = Drone(at=(0.0, 0.0, 10.0))
    d.flies(7, 0, 0)
    assert d.run(10, lambda: d.s.blocked) and d.s.blocked['reason'] == 'speed limit'


def test_it_says_stopping_until_the_drone_holds():
    d = Drone(at=(0.0, 0.0, 20.0))
    d.plan = lambda: (0.0, 0.0, 3.0)
    seen = []
    for _ in range(400):
        d.tick()
        seen.append((d.s.seen.nav_state, d.s.stopping))
    assert (sup.OFFBOARD, True) in seen and (sup.OFFBOARD, False) not in seen
    assert seen[-1] == (sup.LOITER, False)


def test_after_a_stop_the_drone_holds_and_can_fly_back():
    d = Drone(at=(50.0, 0.0, 10.0))
    d.flies(5, 0, 0)
    d.run(10, lambda: d.s.blocked and not d.s.braking)
    d.plan = lambda: (0.0, 0.0, 0.0)
    d.run(1)
    assert d.nav == sup.LOITER and d.s.state() == 'blocked'
    d.flies(-4, 0, 0)
    d.run(5)
    assert not d.s.braking and d.s.state() == 'clear' and d.at[0] < 50


@pytest.mark.parametrize('lag', [2, 3, 4, 5])
def test_a_wall_is_kept_at_a_distance_from_every_speed(lag, monkeypatch):
    monkeypatch.setitem(globals(), 'LAG', lag)
    for speed in (5, 1, 0.3):  # a command that is sent twice a second for a while
        d = Drone(at=(0.0, 0.0, 5.0), walls=[(12, 0, 0.15, 4, 6)])
        for _ in range(int(30 / speed / 0.5) + 10):
            d.flies(speed, 0, 0)
            d.run(0.5)
        assert max(n for n, _, _ in d.track) <= 12 - 0.15 - 2


def test_landing_and_takeoff_may_be_low():
    for nav in (sup.TAKEOFF, sup.LAND, sup.PRECLAND):
        d = Drone(at=(0.0, 0.0, 0.5), nav=nav)
        d.run(2)
        assert d.nav == nav and not d.s.blocked


def test_nothing_is_done_on_the_ground():
    d = Drone(at=(0.0, 0.0, 0.0), flying=False)
    d.battery = 5
    d.nav = sup.LOITER
    d.run(1)
    assert d.nav == sup.LOITER and d.s.state() == 'clear'


# --- Going home --------------------------------------------------------------------------------------

def test_a_low_battery_goes_home_and_cannot_be_talked_out_of_it():
    d = Drone(at=(60.0, 0.0, 10.0))
    d.battery, d.drain = 60.0, 0.5
    assert d.run(120, lambda: d.s.returning)
    assert d.s.returning == 'low battery' and d.battery > 25 + 15 * 0.5  # enough left for the way
    d.flies(5, 0, 0)
    d.run(1)
    assert d.nav == sup.RETURN
    d.nav = sup.LAND  # landing at once is allowed
    d.run(1)
    assert d.nav == sup.LAND


def test_a_flight_that_lasts_too_long_goes_home():
    d = Drone()
    d.drain = 0
    d.run(LIMITS.mission_time_s + 2)
    assert d.s.returning == 'flight time used up' and d.nav == sup.RETURN


def test_a_return_climbs_over_what_is_in_the_way():
    d = Drone(at=(60.0, 0.0, 10.0), nav=sup.RETURN, walls=[(30, 0, 0.15, 10, 24)])
    d.heading = math.pi
    assert d.run(120, lambda: math.hypot(*d.at[:2]) < 1)
    assert max(up for _, _, up in d.track) <= 30


def test_a_return_the_operator_asked_for_can_be_replaced_by_the_operator():
    d = Drone(at=(60.0, 0.0, 10.0), nav=sup.RETURN, walls=[(30, 0, 0.15, 10, 24)])
    d.heading = math.pi
    d.run(60, lambda: d.s.returning and d.nav == sup.RETURN)
    d.run(0.5)
    d.flies(0, 0, 0)
    d.run(2)
    assert d.nav == sup.LOITER and not d.s.returning


# --- Flights of the drone service ------------------------------------------------------------------------

def test_the_drone_flies_to_a_target_and_faces_what_was_asked():
    d = Drone()
    target = d.s.fly((20, 10, 12), math.radians(90))
    assert d.run(30, lambda: target.state != 'flying')
    assert target.state == 'arrived' and math.dist(d.at, (20, 10, 12)) < 0.5
    assert d.heading == pytest.approx(math.radians(90), abs=0.1)
    assert max(math.dist(a, b) / DT for a, b in zip(d.track, d.track[1:])) <= 5


@pytest.mark.parametrize('lag', [2, 4, 6])
@pytest.mark.parametrize('point', [(10, -10, 200), (0, 0, 0), (68.4, 0, 10), (0, 0, 29), (55, -55, 29)])
def test_a_target_at_the_edge_is_reached_without_a_stop(point, lag, monkeypatch):
    monkeypatch.setitem(globals(), 'LAG', lag)
    d = Drone(at=(0.0, 0.0, 12.0))
    target = d.s.fly(point)
    assert d.run(80, lambda: target.state != 'flying') and (target.state, target.reason) == ('arrived', None)


def test_a_target_out_of_bounds_is_refused():
    d = Drone()
    for point in ((100, 0, 5), (57, 57, 5), (float('nan'), 0, 5)):
        with pytest.raises(Refused) as refused:
            d.s.fly(point)
        assert refused.value.error == 'LimitReached'


def test_a_target_behind_a_wall_is_blocked_slowly_and_at_a_distance():
    d = Drone(walls=[(20, 0, 0.15, 4, 6)])
    target = d.s.fly((40, 0, 5))
    assert d.run(60, lambda: target.state != 'flying')
    d.run(5)
    assert (target.error, d.s.state()) == ('Blocked', 'blocked')
    face = 20 - 0.15
    assert 1 < face - max(n for n, _, _ in d.track) - 1 and face - d.at[0] < 4
    near = [math.dist(a, b) / DT for a, b in zip(d.track, d.track[1:]) if face - a[0] < 5]
    assert max(near) <= 1
    back = d.s.fly((0, 0, 5))
    assert d.run(60, lambda: back.state != 'flying') and back.state == 'arrived'


@pytest.mark.parametrize('up', [5, 25])
def test_it_leaves_a_wall_slowly_although_the_lidar_does_not_see_behind(up):
    d = Drone(at=(0.0, 0.0, 5.0), walls=[(3.5, 0, 0.15, 4, 6)])
    target = d.s.fly((-30, 0, up))
    assert d.run(90, lambda: target.state != 'flying') and target.state == 'arrived'
    speeds = [(3.35 - a[0] if a[2] < 6 else 9, math.dist(a, b) / DT) for a, b in zip(d.track, d.track[1:])]
    assert max(v for gap, v in speeds if gap < 5) <= 1
    assert max(v for gap, v in speeds) > 3


def test_the_drone_does_not_fly_where_it_cannot_see():
    d = Drone()
    d.lidar = False
    target = d.s.fly((20, 0, 5))
    d.run(2)
    assert target.error == 'Blocked' and d.at[0] < 0.5


def test_a_silent_mac_makes_it_hover_and_then_go_home():
    d = Drone()
    target = d.s.fly((60, 0, 10))
    d.run(6)
    d.talking = False
    d.run(4)
    assert sup.length(d.v) < 0.1 and target.state == 'flying'
    d.run(2)
    assert d.s.returning == 'no contact with the Mac' and d.nav == sup.RETURN and target.state == 'failed'


def test_the_operator_can_take_over():
    d = Drone()
    target = d.s.fly((60, 0, 10))
    d.run(3)
    d.flies(0, 0, 0)
    d.run(2)
    assert d.nav == sup.LOITER and target.error == 'Lost' and not d.s.session


def test_no_new_target_on_the_way_home():
    d = Drone()
    d.s._set_returning('low battery')
    with pytest.raises(Refused):
        d.s.fly((5, 0, 5))


# --- Taking off and landing for the drone service ---------------------------------------------------

class Ground(Drone):
    """Starts on the ground, and does what PX4's own takeoff and landing do."""

    def __init__(self, obeys=True):
        self.obeys, self.wants = obeys, None
        super().__init__(at=(0.0, 0.0, 0.0), flying=False)
        step = self.s.step

        def watched(seen):
            command = step(seen)
            if self.obeys and command.mode == 'take_off':
                self.nav, self.flying, self.wants = sup.TAKEOFF, True, command.up
                self.plan = lambda: (0.0, 0.0, 1.5 if self.at[2] < self.wants - 0.3 else 0.0)
            if self.obeys and command.mode == 'land':
                self.nav, self.plan = sup.LAND, lambda: (0.0, 0.0, -1.0)
            return command if command.mode not in ('take_off', 'land') else sup.Command()
        self.s.step = watched

    def tick(self):
        super().tick()
        if self.nav == sup.TAKEOFF and self.at[2] >= self.wants - 0.3:
            self.nav = sup.LOITER
        if self.nav == sup.LAND and self.at[2] <= 0:
            self.flying = False


@pytest.mark.parametrize('asked, reached', [(7, 7), (0.5, 1.8), (200, 29)])
def test_the_drone_takes_off_to_a_height_inside_the_limits_and_lands(asked, reached):
    d = Ground()
    target = d.s.take_off(asked)
    assert d.run(60, lambda: target.state != 'flying') and target.state == 'arrived'
    assert d.at[2] == pytest.approx(reached, abs=0.4) and not d.s.blocked
    with pytest.raises(Refused):
        d.s.take_off(5)
    target = d.s.land()
    assert d.run(60, lambda: target.state != 'flying')
    assert target.state == 'arrived' and not d.flying
    with pytest.raises(Refused):
        d.s.land()


def test_a_takeoff_or_landing_that_px4_ignores_fails():
    d = Ground(obeys=False)
    target = d.s.take_off(5)
    d.run(sup.TAKE_OFF_S + 1)
    assert (target.state, target.error) == ('failed', 'Lost') and d.at[2] == 0
    d.flying, d.at, d.nav = True, (0.0, 0.0, 5.0), sup.LOITER
    d.tick()
    target = d.s.land()
    d.run(sup.LAND_S + 1)
    assert (target.state, target.reason) == ('failed', 'PX4 did not accept the landing')


def test_an_empty_battery_does_not_take_off():
    d = Ground()
    d.battery = 26
    d.tick()
    with pytest.raises(Refused, match='battery'):
        d.s.take_off(5)


def test_a_silent_mac_after_takeoff_brings_the_drone_home():
    d = Ground()
    target = d.s.take_off(5)
    d.run(60, lambda: target.state != 'flying')
    d.talking = False
    d.run(LIMITS.link_silence_s + 1)
    assert d.s.returning == 'no contact with the Mac'


def test_the_operator_can_take_over_a_landing():
    d = Ground()
    target = d.s.take_off(8)
    d.run(60, lambda: target.state != 'flying')
    target = d.s.land()
    d.run(1)
    d.flies(0, 0, 0)
    d.run(1)
    assert target.error == 'Lost' and d.nav == sup.LOITER
