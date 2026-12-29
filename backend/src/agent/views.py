"""Where to look from: views that cover an area, views around a thing, and what a photo shows of the ground."""
import math
import re

from contracts.agent import Area, LimitReached, Limits, Point, Sighting, View
import numpy as np

WIDTH_PX, HEIGHT_PX, FOCAL_PX = 1280, 720, 1108.5  # the camera (CONTRACT.md)
SEEN_PX = 48        # how wide an object must be in a photo to be found
OVERLAP = .2        # of a photo that the next one shows again
MOST_VIEWS = 60     # the photos of a whole mission
LEVEL_M = .5        # ground this much higher or lower than its middle is not part of the area


def around(target: Sighting, distance: float, bearing: float, height: float) -> Point:
    turn = math.radians(bearing)
    return Point(north=target.north + distance * math.cos(turn), east=target.east + distance * math.sin(turn), up=height)


def aim_from(here: Point, target: Point, heading: float) -> tuple[float, float]:
    """The heading and tilt that put a place in the middle of the picture. Straight down keeps the heading given."""
    north, east = target.north - here.north, target.east - here.east
    level = math.hypot(north, east)
    if level < .5:
        return heading, -90.0 if target.up < here.up else 90.0
    return math.degrees(math.atan2(east, north)) % 360 % 360, math.degrees(math.atan2(target.up - here.up, level))


def ring(target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
    if not 0 < count <= MOST_VIEWS or not heights or len(heights) * count > MOST_VIEWS:
        raise ValueError(f'a ring has 1 to {MOST_VIEWS} views')
    middle = Point(north=target.north, east=target.east, up=target.up)
    return [View(point=around(target, distance, 360 * i / count, height), aim=middle) for height in heights for i in range(count)]


OPEN_QUESTION = re.compile(r'\s*(how|what|which|where|who|when|why)\b', re.I)


def yes_or_no(question: str):
    """A model asks `judge` for sizes too, and then reports a "yes" as metres."""
    if OPEN_QUESTION.match(question):
        raise ValueError(f'"{question}" is no yes-or-no question; take its height_m for how tall it is, size_m for how wide, north and east for where')


STRETCH = re.compile(r'(-?\d+(?:\.\d+)?)\s*(?:m\b|met(?:er|re)s?\b)?\s*(north|south|east|west)?')


def stretch(words: str, plus: str, minus: str) -> tuple[float, float]:
    """"5 m west to 12 m east" as (-5, 12): the model copies the words and this sets the signs, which it gets wrong."""
    found = STRETCH.findall(words.lower())
    if len(found) != 2 or any(way not in ('', plus, minus) for _, way in found):
        raise ValueError(f'"{words}" must give two distances with {plus} or {minus}, such as "5 m {minus} to 12 m {plus}"')
    last = found[1][1]
    ends = [{plus: abs(float(n)), minus: -abs(float(n)), '': float(n)}[way or last] for n, way in found]
    if ends[0] == ends[1]:
        raise ValueError(f'"{words}" is no stretch: both ends are the same')
    return min(ends), max(ends)


def rectangle(north_south: str, east_west: str) -> Area:
    if re.search('east|west', north_south.lower()) and re.search('north|south', east_west.lower()):
        north_south, east_west = east_west, north_south  # the words say which is which
    south, north = stretch(north_south, 'north', 'south')
    west, east = stretch(east_west, 'east', 'west')
    return Area(outline=[Point(north=n, east=e, up=0) for n, e in ((south, west), (south, east), (north, east), (north, west))])


def sweep(area: Area, object_size: float, limits: Limits, height: float | None = None) -> list[View]:
    """Rows of photos straight down with north at the top, as high as still shows the object `SEEN_PX` wide, or lower if told."""
    if object_size <= 0:
        raise ValueError('object_size must be over 0')
    ground = sum(p.up for p in area.outline) / len(area.outline)
    highest = object_size * FOCAL_PX / SEEN_PX
    above = min(highest if height is None else height - ground, limits.height_max_m - ground)
    if above > highest * 1.05:
        raise LimitReached(f'something of {object_size:g} m is too small to be seen from {height:g} m up; {highest:.1f} m is the most. '
                           f'Leave the height out: sweep(area, {object_size:g})')
    if ground + above < limits.height_min_m:
        raise LimitReached(f'something of {object_size:g} m is too small to be seen from {limits.height_min_m:g} m up')
    wide, high = (px / FOCAL_PX * above for px in (WIDTH_PX, HEIGHT_PX))
    norths = steps([p.north for p in area.outline], high)
    views = []
    for i, north in enumerate(norths):
        easts = steps(crossed(area.outline, north - high / 2, north + high / 2), wide)
        views += [View(point=Point(north=north, east=east, up=ground + above), aim=Point(north=north, east=east, up=ground))
                  for east in (easts[::-1] if i % 2 else easts)]
    if len(views) > MOST_VIEWS:
        raise LimitReached(f'{len(views)} photos would be needed to find something of {object_size:g} m in this area; '
                           f'{MOST_VIEWS} is the most')
    return views


def steps(values, size):
    """The middles of the pictures that cover a stretch, each showing `size` of it."""
    low, high = min(values), max(values)
    count = max(1, math.ceil((high - low - size * OVERLAP) / (size * (1 - OVERLAP)) - 1e-9))
    if count == 1:
        return [round((low + high) / 2, 2)]
    first, last = low + size / 2, high - size / 2
    return [round(first + (last - first) * i / (count - 1), 2) for i in range(count)]


def crossed(outline, south, north):
    """The easts of an outline's part between two norths."""
    easts = [p.east for p in outline if south <= p.north <= north]
    for a, b in zip(outline, outline[1:] + outline[:1]):
        for level in (south, north):
            if (a.north - level) * (b.north - level) < 0:
                easts.append(a.east + (b.east - a.east) * (level - a.north) / (b.north - a.north))
    return easts


def outline(norths, easts, ups) -> Area | None:
    """The hull of the ground seen in a box: points at about the height of most of them. None when there are too few."""
    known = ~np.isnan(ups)
    norths, easts, ups = norths[known], easts[known], ups[known]
    if ups.size < 12:
        return None
    middle = float(np.median(ups))
    level = np.abs(ups - middle) <= LEVEL_M
    # A point for each 10 cm is enough, and a single wrong pixel far out makes no corner.
    places, count = np.unique(np.round(np.stack([norths[level], easts[level]], 1), 1), axis=0, return_counts=True)
    places = [tuple(p) for p in places[count >= min(2, count.max())].tolist()]

    def half(points):
        chain = []
        for p in points:
            while len(chain) > 1 and turns(chain[-2], chain[-1], p) <= 0:
                chain.pop()
            chain.append(p)
        return chain[:-1]
    corners = half(places) + half(places[::-1])
    return Area(outline=[Point(north=n, east=e, up=round(middle, 2)) for n, e in corners]) if len(corners) > 2 else None


def turns(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
