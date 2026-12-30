"""From a box in a photo to a place, and from many sightings to one list of things.

A photo comes with a depth image: metres along the camera's axis, NaN where nothing was measured.
"""
from io import BytesIO
import math
import warnings

from contracts.agent import Look, SeenFrom, Sighting
import numpy as np
from PIL import Image

REACH_M = 30.0        # the depth camera sees no farther
OPENING_M = 0.3       # a middle this much deeper than the edge is a hole, placed at its edge
EDGE = 0.005          # of the picture's size: a box this close to the border is cut off
SAME_BOX = 0.6        # overlap from which two boxes in one photo are one thing
CUT_OFF_SLACK_M = 0.5  # more for what a cut-off view's depth and box get wrong: a 1.1 m sliver of a 3.6 m car was placed 1.87 m from the car's middle
MERGE_M = 0.75        # sightings of one description this close are one thing, or half its size if larger (half the larger size when one view cuts it off)


def read_depth(png):
    """The drone service's depth PNG (millimetres, 0 for unknown) as metres."""
    millimetres = np.asarray(Image.open(BytesIO(png)), dtype=np.float32)
    return np.where(millimetres > 0, millimetres / 1000, np.nan)


def to_world(look: Look, x, y, depth):
    """North, east and up of pixels at a depth; arrays or numbers."""
    turn, tilt = math.radians(look.heading), math.radians(look.tilt)
    right, below = (x - look.width / 2) / look.focal_px * depth, (y - look.height / 2) / look.focal_px * depth
    level = depth * math.cos(tilt) + below * math.sin(tilt)  # how far ahead over the ground
    return (look.position.north + level * math.cos(turn) - right * math.sin(turn),
            look.position.east + level * math.sin(turn) + right * math.cos(turn),
            look.position.up + depth * math.sin(tilt) - below * math.cos(tilt))


def ground_range(look: Look, x, y, ground=0.0):
    """Where the ray through a pixel meets level ground at height `ground`: (north, east, metres away on the ground), or None when
    it does not go down. For something that stands on the ground, its base says how far away it is when no depth does."""
    turn, tilt = math.radians(look.heading), math.radians(look.tilt)
    right, below = (x - look.width / 2) / look.focal_px, (y - look.height / 2) / look.focal_px
    level, down = math.cos(tilt) + below * math.sin(tilt), math.sin(tilt) - below * math.cos(tilt)
    if down > -.02 or look.position.up <= ground:
        return None
    reach = (ground - look.position.up) / down
    ahead, aside = reach * level, reach * right
    return (look.position.north + ahead * math.cos(turn) - aside * math.sin(turn),
            look.position.east + ahead * math.sin(turn) + aside * math.cos(turn), math.hypot(ahead, aside))


def median(values):
    """The median of what was measured, or None when that is less than a third."""
    known = values[~np.isnan(values)]
    return float(np.median(known)) if known.size and known.size * 3 >= values.size else None


def surface_around(depth, box):
    """The flat surface around a box, from a band just outside it: a function that gives its distance at pixels, and
    whether the band really is flat, such as a lawn or a wall.

    A plane seen at any angle is a straight line in 1/depth, so a wall seen from the side is no recess.
    (None, False) when less than a third of the band was measured.
    """
    x1, y1, x2, y2 = box
    bx, by = max(4, round(.12 * (x2 - x1))), max(4, round(.12 * (y2 - y1)))
    top, left = max(0, y1 - by), max(0, x1 - bx)
    outer = depth[top:y2 + by, left:x2 + bx]
    band = np.ones(outer.shape, bool)
    band[y1 - top:y2 - top, x1 - left:x2 - left] = False
    ys, xs = np.nonzero(band & ~np.isnan(outer))
    if xs.size * 3 < band.sum() or xs.size < 12:
        return None, False
    where, inverse = np.stack([xs + left, ys + top, np.ones(xs.size)], 1), 1 / outer[ys, xs]
    keep = np.abs(inverse - np.median(inverse)) <= np.percentile(np.abs(inverse - np.median(inverse)), 80)
    for _ in range(6):  # again without what lies off the surface: the ground before a wall, a sill, a passer-by
        plane = np.linalg.lstsq(where[keep], inverse[keep], rcond=None)[0]
        off = np.abs(where @ plane - inverse)
        keep = off <= max(np.percentile(off, 65), 1e-6)
    flat = np.mean(off <= .03 * inverse) >= .6
    return lambda x, y: 1 / np.maximum(plane[0] * x + plane[1] * y + plane[2], 1 / (4 * REACH_M)), bool(flat)


def main_depth(core, span):
    """The distance of the thing itself: where most of the pixels lie within `span` metres of each other.

    Fewer lie on a leaf before it or on what shows through behind it. The nearer of two that are about equal.
    """
    known = np.sort(core[~np.isnan(core)])
    until = np.searchsorted(known, known + span, 'right')
    count = until - np.arange(known.size)
    first = int(np.argmax(count >= .8 * count.max()))
    return float(np.median(known[first:until[first]]))


def middle(low_to_high):
    low, high = np.percentile(low_to_high, (3, 97))
    return float(low + high) / 2


def measure(look: Look, depth, box):
    """Place, size, top, height, recess and cut_off of what is in a box (x1, y1, x2, y2 in pixels); None when its distance is unknown.

    `top_m` is the level of its top above the start; `height_m` its height above the ground at its foot, which is `top_m` when that
    ground was not seen (no flat surface round it, or its foot is out of the picture).

    `covers` is [south, north, west, east] of what stands on the ground or before a wall, else None.
    """
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    ys, xs = np.mgrid[y1 + h // 4:y2 - h // 4, x1 + w // 4:x2 - w // 4]
    core, (surface, flat) = depth[ys, xs], surface_around(depth, box)
    inside = median(core)
    if surface is None:
        recess = None
    elif inside is None:
        recess = REACH_M - float(surface((x1 + x2) / 2, (y1 + y2) / 2))
    else:
        recess = float(np.nanmedian(core - surface(xs, ys)))
    covers = height = None
    if recess is not None and recess > OPENING_M:
        far = float(surface((x1 + x2) / 2, (y1 + y2) / 2))  # a hole: it is in the surface around it
        north, east, up = to_world(look, (x1 + x2) / 2, (y1 + y2) / 2, far)
        top = to_world(look, (x1 + x2) / 2, y1, far)[2]
    else:
        airy = inside is None  # a crown before the sky: one sees through it, to its far side
        if airy:
            known = core[~np.isnan(core)]
            if surface is not None or known.size < max(20, .03 * core.size):
                return None
            inside = float(np.percentile(known, 20))
        ys, xs = np.mgrid[y1:y2, x1:x2]
        zs, reach = depth[y1:y2, x1:x2], .6
        if flat:
            stands_out = zs < surface(xs, ys) * .98 - .05
            # However little of the box it is: a thin trunk, a mast or a sparse crown is a few per cent of its box.
            if stands_out.sum() >= max(40, .02 * stands_out.size):  # all that stands on the lawn or before the wall, however long it is
                zs, reach = np.where(stands_out, zs, np.nan), 1.5
                core = zs
                covers = True
        size = max(w, h) / look.focal_px
        far = main_depth(core, .5 * size * inside)
        kept = np.abs(zs - far) <= reach * size * far
        xs, ys, zs = xs[kept], ys[kept], zs[kept]
        across, below, away = (middle(v) for v in ((xs - look.width / 2) * zs, (ys - look.height / 2) * zs, zs))
        behind = 0.0
        if not covers and not airy and not (flat and recess > -.05):  # only its front was measured: its middle is half its depth behind
            behind = .5 * min(min(w, h) / look.focal_px * far, -recess if flat else math.inf)
        north, east, up = to_world(look, look.width / 2 + across / away, look.height / 2 + below / away, away + behind)
        norths, easts, ups = to_world(look, xs, ys, zs)
        top = float(np.percentile(ups, 98))
        if surface is not None and flat and ys.max() < look.height - max(2, EDGE * look.height):  # its foot is in the picture
            low = ys.max()
            column = float(xs[ys >= low - 3].mean())
            height = max(0.0, top - to_world(look, column, low, float(surface(column, low)))[2])  # above the ground at its foot
        if covers:  # the ground it covers, as far as this side shows it: its middle, not that of the picture
            covers = [round(float(v), 2) for v in (*np.percentile(norths, (.5, 99.5)), *np.percentile(easts, (.5, 99.5)))]
            north, east = sum(covers[:2]) / 2, sum(covers[2:]) / 2
    mx, my = max(2, EDGE * look.width), max(2, EDGE * look.height)
    return {'north': round(float(north), 2), 'east': round(float(east), 2), 'up': round(float(up), 2),
            'size_m': round(max(w, h) / look.focal_px * far, 2), 'top_m': round(float(top), 2),
            'height_m': round(float(top if height is None else height), 2),
            'recess_m': None if recess is None else round(recess, 2),
            'covers': covers, 'cut_off': bool(x1 <= mx or y1 <= my or x2 >= look.width - mx or y2 >= look.height - my),
            'distance': round(far, 2)}


def overlap(a, b):
    """Shared area over the area of both together."""
    shared = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    size = [(c[2] - c[0]) * (c[3] - c[1]) for c in (a, b)]
    return shared / (sum(size) - shared) if shared else 0.0


def without_repeats(boxes):
    kept = []
    for box in boxes:
        if all(overlap(box, k) < SAME_BOX for k in kept):
            kept.append(box)
    return kept


def quality(seen):
    """Which photo shows a thing best: whole before cut off, then large."""
    return not seen['cut_off'], seen['size_m'] / max(.1, seen['distance'])


class Sightings:
    """Everything seen in a mission; sightings of one description at one place are one thing."""

    def __init__(self):
        self.things = {}  # id: Sighting
        self.seen = {}    # id: every measurement of it, with its photo and box

    def add(self, what, look: Look, found):
        """`found` is [(box, measured, confidence)] of one photo; two boxes of a photo are never one thing."""
        out = {}
        for box, seen, confidence in found:
            id = self._match(what, seen, out) or max(self.seen, default=0) + 1
            old = self.things.get(id)
            self.seen.setdefault(id, []).append({**seen, 'photo': look.photo_id, 'box': box})
            best = self.best(id)
            bearing = math.degrees(math.atan2(look.position.east - seen['east'], look.position.north - seen['north'])) % 360
            view = SeenFrom(bearing=bearing % 360, height=look.position.up)
            self.things[id] = out[id] = Sighting(
                id=id, label=what, confidence=max(confidence, old.confidence if old else 0), **self._place(self.seen[id]),
                **{k: best[k] for k in ('size_m', 'top_m', 'height_m', 'recess_m', 'cut_off', 'photo')},
                seen_from=[*(old.seen_from if old else []), view])
        return list(out.values())

    def forget(self, id):
        """It is not there any more. Its number is not given to another thing."""
        self.things.pop(id, None)

    def best(self, id):
        """The measurement from the photo that shows it best."""
        return max(self.seen[id], key=quality)

    @staticmethod
    def _place(seen):
        """The average place, nearer views counting more; views that cut it off only if there is no other.

        One view of a van shows two of its sides, so its middle is that of the ground all views together show it covers.
        """
        seen = [s for s in seen if not s['cut_off']] or seen
        weights = [1 / max(1.0, s['distance']) for s in seen]
        place = {k: sum(s[k] * w for s, w in zip(seen, weights)) / sum(weights) for k in ('north', 'east', 'up')}
        if all(s.get('covers') for s in seen):
            south, north, west, east = zip(*(s['covers'] for s in seen))
            place |= {'north': (min(south) + max(north)) / 2, 'east': (min(west) + max(east)) / 2}
        return {k: round(v, 2) for k, v in place.items()}

    def _match(self, what, seen, taken):
        near = []
        for id, thing in self.things.items():
            apart = math.dist((thing.north, thing.east, thing.up), (seen['north'], seen['east'], seen['up']))
            # a view that cuts a thing off shows only part of it, so its middle can be half the thing's size off; two cut-off views can show its
            # two ends, whose middles are as far apart as one end is long
            cut = thing.cut_off + seen['cut_off']
            size = (min(thing.size_m, seen['size_m']) if not cut else max(thing.size_m, seen['size_m'])) * (2 if cut == 2 else 1)
            if id not in taken and thing.label == what and apart <= max(MERGE_M, .5 * size + (CUT_OFF_SLACK_M if cut else 0)):
                near.append((apart, id))
        return min(near)[1] if near else None

    def known(self, what=None):
        return [s for s in self.things.values() if what is None or s.label == what]


warnings.filterwarnings('ignore', 'All-NaN', RuntimeWarning)
