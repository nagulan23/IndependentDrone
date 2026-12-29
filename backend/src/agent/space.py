"""What the drone has seen of the space around it, and ways through it (docs/ARCHITECTURE_AND_SETUP.md 5.8).

A grid of half-metre cubes over the geofence. Every lidar scan and every photo's depth marks cubes as filled or as seen to be
empty; the rest is not known. A way keeps clear of what is filled, prefers what was seen to be empty, and goes wide where it can,
because the drone is slow near things.
"""
import heapq
import math

from contracts.agent import Limits, Look, Point, Scan
from contracts.fakes import inside
import numpy as np

from .sight import to_world

CELL = .5
CLEAR_M = 3.0          # kept to the sides of things: the supervisor stops a flight at 2.8 m
CLEAR_UP_M = 2.5       # and above and below them
NEAR_M = 5.5           # closer than this the supervisor slows the drone to 1 m/s
SURE_M = 20.0          # as far as a scan or a photo says that space is empty
LOW_M, LOW_SLOPE = .4, .04  # lower than this is ground, more with distance: the attitude is not exact
FENCE_M, TOP_M, BOTTOM_M = 1.8, 1.5, .3  # kept from the limits, a little more than the supervisor keeps
STEP = 1.0             # between the points of a way
KNOWN_NEAR_M = 2.0     # what is this near needs no looking at: the drone is there
BESIDE_M = 1.0         # and this far beside a flight the space must have been seen
HIT, MOST_HITS = 3, 6  # a hit counts as much as this many looks through an empty cube
EFFORTS = (1.5, 20000), (4.0, 60000)  # weight of the straight distance to go, and most steps: a good way, else any way
SLOW_COST, UNSEEN_COST = 3.0, 3.0
CLIMB_COST = 1.0       # of a metre up or down on top of its length, so that a way does not swing up and down


class Space:

    def __init__(self, limits: Limits):
        self.limits = limits
        norths, easts = zip(*limits.geofence)
        reach = limits.home_radius_m
        self.low = np.array([max(min(norths), -reach) - 2, max(min(easts), -reach) - 2, 0.0])
        high = np.array([min(max(norths), reach) + 2, min(max(easts), reach) + 2, limits.height_max_m + 3])
        self.shape = tuple(int(n) for n in np.ceil((high - self.low) / CELL))
        self.filled = np.zeros(self.shape, np.int8)   # over 0 is filled
        self.empty = np.zeros(self.shape, bool)       # seen to be empty at least once
        self.shut = np.zeros(self.shape, bool)        # looked at in vain: no way leads through it
        self._near = None

    # --- What was seen ------------------------------------------------------------------------
    def cells(self, places):
        """The cube of each place (N x 3), and which are inside the grid."""
        at = np.floor((np.asarray(places, float) - self.low) / CELL).astype(int)
        return at, ((at >= 0) & (at < self.shape)).all(axis=1)

    def _around(self, middle, reach):
        """The cubes within `reach` of a place: slices of the grid and the middles of its cubes."""
        first = np.clip(np.floor((np.array(middle) - reach - self.low) / CELL).astype(int), 0, self.shape)
        last = np.clip(np.ceil((np.array(middle) + reach - self.low) / CELL).astype(int), 0, self.shape)
        axes = [self.low[i] + (np.arange(first[i], last[i]) + .5) * CELL for i in range(3)]
        return tuple(slice(a, b) for a, b in zip(first, last)), np.meshgrid(*axes, indexing='ij', sparse=True)

    def _add(self, hits, area, empty):
        """Marks what one look showed; a cube that was hit by it is not empty, whatever passed beside the thing in it."""
        at, known = self.cells(hits)
        hit = np.zeros(self.shape, bool)
        hit[tuple(at[known].T)] = True
        self.empty[area] |= empty
        seen_through = empty & ~hit[area]
        self.filled[area] -= (seen_through & (self.filled[area] > 0)).astype(np.int8)
        self.filled[hit] = np.minimum(self.filled[hit] + HIT, MOST_HITS)
        self._near = None

    def add_scan(self, scan: Scan):
        far = np.array(scan.ranges_cm, float).reshape(scan.rows, scan.columns) / 100
        at = np.array([scan.position.north, scan.position.east, scan.position.up])
        turned = rotation(scan.attitude)
        up, right = np.meshgrid(np.radians(scan.lowest + scan.row_step * np.arange(scan.rows)),
                                np.radians(scan.first + scan.column_step * np.arange(scan.columns)), indexing='ij')
        rays = np.stack([np.cos(up) * np.cos(right), np.cos(up) * np.sin(right), -np.sin(up)], -1)
        places = (rays * far[..., None]) @ turned.T * (1, 1, -1) + at
        hit = (far > .5) & (places[..., 2] > LOW_M + LOW_SLOPE * far)
        area, (n, e, u) = self._around(at, SURE_M)
        n, e, u = np.broadcast_arrays(n - at[0], e - at[1], u - at[2])
        away = np.sqrt(n * n + e * e + u * u)
        ahead, aside, below = (n * turned[0, i] + e * turned[1, i] - u * turned[2, i] for i in range(3))
        with np.errstate(invalid='ignore', divide='ignore'):
            row = (np.degrees(np.arcsin(np.clip(-below / away, -1, 1))) - scan.lowest) / scan.row_step
            column = (np.degrees(np.arctan2(aside, ahead)) - scan.first) / scan.column_step
        row, column = np.nan_to_num(np.rint(row), nan=-9).astype(int), np.nan_to_num(np.rint(column), nan=-9).astype(int)
        within = (row >= 0) & (row < scan.rows) & (column >= 0) & (column < scan.columns) & (away < SURE_M)
        shortest = smallest_beside(np.where(far > 0, far, np.inf))
        empty = within & (away < shortest[np.clip(row, 0, scan.rows - 1), np.clip(column, 0, scan.columns - 1)] - CELL)
        self._add(places[hit], area, empty)

    def add_photo(self, look: Look, depth, block=8):
        """What a photo's depth shows, leaves included, which the simulation's lidar does not see."""
        high, wide = (v // block for v in depth.shape)
        blocks = np.where(np.isnan(depth), np.inf, depth)[:high * block, :wide * block].reshape(high, block, wide, block)
        far = blocks.min(axis=(1, 3))
        ys, xs = (np.mgrid[0:high, 0:wide] + .5) * block
        hit = far < 25
        places = np.stack(to_world(look, xs[hit], ys[hit], far[hit]), -1)
        places = places[places[:, 2] > LOW_M + LOW_SLOPE * far[hit]]
        at = np.array([look.position.north, look.position.east, look.position.up])
        area, (n, e, u) = self._around(at, SURE_M)
        n, e, u = np.broadcast_arrays(n - at[0], e - at[1], u - at[2])
        turn, tilt = math.radians(look.heading), math.radians(look.tilt)
        level, aside = n * math.cos(turn) + e * math.sin(turn), e * math.cos(turn) - n * math.sin(turn)
        ahead, below = level * math.cos(tilt) + u * math.sin(tilt), level * math.sin(tilt) - u * math.cos(tilt)
        with np.errstate(invalid='ignore', divide='ignore'):
            x = np.floor((aside / ahead * look.focal_px + look.width / 2) / block)
            y = np.floor((below / ahead * look.focal_px + look.height / 2) / block)
        within = (ahead > .3) & (ahead < SURE_M) & (x >= 0) & (x < wide) & (y >= 0) & (y < high)
        x, y = (np.where(within, v, 0).astype(int) for v in (x, y))
        self._add(places, area, within & (ahead < smallest_beside(far)[y, x] - CELL))

    def shut_off(self, places):
        """Space that cannot be seen into from where the drone may go."""
        at, known = self.cells(places)
        self.shut[tuple(at[known].T)] = True

    # --- Where the drone may be ----------------------------------------------------------------
    def near(self):
        """(too close to a thing, close enough to be slow), for every cube."""
        if self._near is None:
            things = self.filled > 0
            self._near = grown(things, CLEAR_M, CLEAR_UP_M), grown(things, NEAR_M, CLEAR_UP_M)
        return self._near

    def allowed(self, point: Point) -> bool:
        """Inside the fence and near enough to home."""
        return math.hypot(point.north, point.east) <= self.limits.home_radius_m and inside(self.limits.geofence, point.north, point.east)

    def within_limits(self, point: Point) -> Point:
        limits = self.limits
        return point.model_copy(update={'up': min(max(point.up, limits.height_min_m + BOTTOM_M), limits.height_max_m - TOP_M)})

    def is_clear(self, places) -> np.ndarray:
        at, known = self.cells(places)
        out = np.zeros(len(at), bool)
        out[known] = ~self.near()[0][tuple(at[known].T)]
        return out

    def clear_place(self, point: Point, within=.75) -> Point | None:
        """The place itself, or the nearest clear one."""
        p, best = as_array(point), None
        steps = np.arange(-within, within + .01, CELL / 2)
        around = np.stack(np.meshgrid(steps, steps, steps, indexing='ij'), -1).reshape(-1, 3)
        around = around[np.argsort((around ** 2).sum(axis=1), kind='stable')]
        around = around[(around ** 2).sum(axis=1) <= within ** 2 + 1e-9] + p
        low, high = self.limits.height_min_m + BOTTOM_M, self.limits.height_max_m - TOP_M
        good = self.is_clear(around) & (around[:, 2] >= low - 1e-6) & (around[:, 2] <= high + 1e-6)
        best = np.flatnonzero(good)
        return as_point(around[best[0]]) if best.size else None

    def unseen(self, a, b, here):
        """The middles of cubes beside a straight flight from a to b that nobody has looked into, without those right here."""
        line = along(a, b)
        steps = np.arange(-BESIDE_M, BESIDE_M + .01, CELL)
        tube = np.stack(np.meshgrid(steps, steps, steps, indexing='ij'), -1).reshape(-1, 3)
        tube = tube[(tube ** 2).sum(axis=1) <= BESIDE_M ** 2 + 1e-9]
        at, known = self.cells((line[:, None] + tube).reshape(-1, 3))
        at = np.unique(at[known], axis=0)
        at = at[~self.empty[tuple(at.T)] & (self.filled[tuple(at.T)] <= 0)]
        middles = self.low + (at + .5) * CELL
        return middles[(np.linalg.norm(middles - here, axis=1) > KNOWN_NEAR_M) & (middles[:, 2] > LOW_M)]

    # --- Ways ----------------------------------------------------------------------------------
    def way(self, start: Point, goal: Point) -> list[Point] | None:
        """The corners of the best way to a clear place, ending there; None when there is no way."""
        begin, end = as_array(start), as_array(goal)
        if math.isfinite(self._price(begin, end)) and not self.is_slow(begin, end) and self._inside(begin, end):
            return [goal]  # nothing known is near; what was not seen yet is looked at before it is flown through
        tight, slow = self.near()
        leaving = CLEAR_M + 1  # where the drone is may be too close to something already; from there it may leave
        limits, low, shape = self.limits, self.low, self.shape
        floor, top = limits.height_min_m + BOTTOM_M - 1e-6, limits.height_max_m - TOP_M + 1e-6
        moves = [(n, e, u, math.hypot(n, e, u) * STEP) for n in (-1, 0, 1) for e in (-1, 0, 1) for u in (-1, 0, 1) if n or e or u]
        origin = end  # so that the goal is a point of the grid
        first = tuple(int(v) for v in np.rint((begin - origin) / STEP))
        if floor > origin[2] + first[2] * STEP:  # just above the ground after a takeoff
            first = (*first[:2], math.ceil((floor - origin[2]) / STEP))
        reach = limits.home_radius_m - FENCE_M
        fence, costs = {}, {}

        def cost_at(node):
            """What a metre costs here; None where the drone may not be."""
            if node in costs:
                return costs[node]
            n, e, u = (origin[i] + node[i] * STEP for i in range(3))
            flat = node[:2]
            if flat not in fence:
                fence[flat] = math.hypot(n, e) <= reach and all(
                    inside(limits.geofence, n + dn, e + de) for dn, de in ((FENCE_M, 0), (-FENCE_M, 0), (0, FENCE_M), (0, -FENCE_M)))
            out = None
            if floor <= u <= top and (fence[flat] or node == (0, 0, 0)):
                cell = int((n - low[0]) / CELL), int((e - low[1]) / CELL), int((u - low[2]) / CELL)
                if all(0 <= c < s for c, s in zip(cell, shape)):
                    if tight[cell] or self.shut[cell]:
                        gone = math.dist((n, e, u), begin)
                        out = 20.0 if gone < leaving and self.filled[cell] <= 0 else None
                    else:
                        out = SLOW_COST if slow[cell] else 1.0
                        if not self.empty[cell]:
                            out += UNSEEN_COST - 1
            costs[node] = out
            return out

        def search(weight, most):
            """Where each point of the way was reached from, or None."""
            heap, came, best, done = [(0.0, first)], {}, {first: 0.0}, set()
            while heap and len(done) < most:
                _, node = heapq.heappop(heap)
                if node in done:
                    continue
                if node == (0, 0, 0):
                    return came
                done.add(node)
                for dn, de, du, length in moves:
                    to = node[0] + dn, node[1] + de, node[2] + du
                    if to in done:
                        continue
                    price = cost_at(to)
                    if price is None:
                        continue
                    total = best[node] + length * price + abs(du) * STEP * CLIMB_COST
                    if total < best.get(to, math.inf):
                        best[to], came[to] = total, node
                        heapq.heappush(heap, (total + weight * STEP * math.hypot(*to), to))
            return None

        came = next((found for effort in EFFORTS if (found := search(*effort)) is not None), None)
        if came is None:
            return None
        corners = [end]
        node = (0, 0, 0)
        while node in came:
            node = came[node]
            corners.append(origin + np.array(node) * STEP)
        corners = [begin, *corners[::-1][1:]] if len(corners) > 1 else [begin, end]
        return [as_point(c) for c in self._straightened(corners)[1:]]

    def _inside(self, a, b):
        return all(math.hypot(n, e) <= self.limits.home_radius_m - FENCE_M and all(
            inside(self.limits.geofence, n + dn, e + de) for dn, de in ((FENCE_M, 0), (-FENCE_M, 0), (0, FENCE_M), (0, -FENCE_M)))
            for n, e, _ in along(a, b, 1.0)[1:-1])

    def _price(self, a, b):
        """What a straight flight costs; infinite when it leads too close to something."""
        line = along(a, b)
        at, known = self.cells(line)
        if not known.all():
            return math.inf
        cells = tuple(at.T)
        tight, slow = self.near()
        away = np.linalg.norm(line - line[0], axis=1)
        if ((tight[cells] | self.shut[cells]) & (away > .1)).any():
            return math.inf
        each = np.where(slow[cells], SLOW_COST, 1.0) + np.where(self.empty[cells], 0, UNSEEN_COST - 1)
        return float(each.mean() * np.linalg.norm(b - a) + abs(b[2] - a[2]) * CLIMB_COST)

    def _straightened(self, corners):
        """Without the corners that a straight flight can leave out at no more cost."""
        out, i = [corners[0]], 0
        prices = [self._price(a, b) for a, b in zip(corners, corners[1:])]
        while i < len(corners) - 1:
            j = len(corners) - 1
            while j > i + 1 and not (math.isfinite(straight := self._price(corners[i], corners[j])) and straight <= sum(prices[i:j]) * 1.02 + .01):
                j -= 1
            out.append(corners[j])
            i = j
        return out

    def flight_is_clear(self, a, b) -> bool:
        """Whether nothing known is too close to a straight flight, leaving out where it begins."""
        line = along(a, b)
        line = line[np.linalg.norm(line - line[0], axis=1) > 1.0]
        return bool(self.is_clear(line).all())

    def is_slow(self, a, b) -> bool:
        at, known = self.cells(along(a, b))
        return bool(self.near()[1][tuple(at[known].T)].any())


def as_array(p):
    return np.array([p.north, p.east, p.up], float)


def as_point(a) -> Point:
    return Point(north=round(float(a[0]), 3), east=round(float(a[1]), 3), up=round(float(a[2]), 3))


def along(a, b, step=CELL / 2):
    """Places on a line, both ends included."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    count = max(2, math.ceil(np.linalg.norm(b - a) / step) + 1)
    return a + (b - a) * np.linspace(0, 1, count)[:, None]


def rotation(q):
    """The matrix of a quaternion (w, x, y, z)."""
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def smallest_beside(values):
    """The least of each value and its eight neighbours: beside the edge of a thing nothing counts as seen."""
    padded = np.pad(values, 1, mode='edge')
    return np.min([padded[1 + i:padded.shape[0] - 1 + i, 1 + j:padded.shape[1] - 1 + j] for i in (-1, 0, 1) for j in (-1, 0, 1)], axis=0)


def grown(things, sideways, upward):
    """The cubes within a distance of a filled one: sideways in a circle, up and down straight."""
    out = np.zeros_like(things)
    at = np.argwhere(things)
    if not at.size:
        return out
    r, h = math.ceil(sideways / CELL), math.ceil(upward / CELL - .5)
    first, last = np.maximum(at.min(axis=0) - (r, r, h), 0), np.minimum(at.max(axis=0) + (r + 1, r + 1, h + 1), things.shape)
    area = tuple(slice(a, b) for a, b in zip(first, last))
    part = spread(things[area], h, 2)
    grown_part = np.zeros_like(part)
    for dn in range(-r, r + 1):
        room = (sideways / CELL) ** 2 - max(0, abs(dn) - .5) ** 2
        if room < 0 or abs(dn) >= part.shape[0]:
            continue
        wide = spread(part, int(math.sqrt(room) + .5), 1)
        grown_part[max(0, dn):part.shape[0] + min(0, dn)] |= wide[max(0, -dn):part.shape[0] - max(0, dn)]
    out[area] = grown_part
    return out


def spread(cells, by, axis):
    """Every cube within `by` steps of a filled one along an axis."""
    count = np.cumsum(np.concatenate([np.zeros_like(cells.take([0], axis), np.int32), cells.astype(np.int32)], axis), axis)
    n = cells.shape[axis]
    return count.take(np.minimum(np.arange(n) + by + 1, n), axis) > count.take(np.maximum(np.arange(n) - by, 0), axis)
