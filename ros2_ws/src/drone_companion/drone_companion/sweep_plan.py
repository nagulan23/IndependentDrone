"""Waypoints that cover a rectangle, and the candidates found along the way. No ROS imports."""
import math


def footprint(altitude, half_fov):
    """Ground width seen by a camera looking straight down (half_fov in radians)."""
    return 2.0 * altitude * math.tan(half_fov)


def oblique_lane(altitude, half_fov, pitch_deg, max_range=10.0):
    """Ground width seen across the track by a camera tilted forward by pitch_deg below the
    horizon. The width is measured where the middle of the picture meets the ground, but never
    farther than max_range: beyond that, a small thing is only a few pixels."""
    slant = min(altitude / math.sin(math.radians(pitch_deg)), max_range)
    return 2.0 * slant * math.tan(half_fov)


def lawnmower(north_min, north_max, east_min, east_max, lane_width, overlap=0.3):
    """Lanes along north, stepping east, back and forth: [(north, east), ...].

    lane_width is the ground width one pass sees across the track. Lanes are spaced so
    neighbouring passes overlap by `overlap`, and spread evenly so the outer lanes are the
    same distance from the area's edges.
    """
    width = east_max - east_min
    spacing = lane_width * (1.0 - overlap)
    lanes = max(1, math.ceil(width / spacing)) if width > 0 else 1
    points = []
    for i in range(lanes):
        east = east_min + (i + 0.5) * width / lanes
        ends = (north_min, north_max) if i % 2 == 0 else (north_max, north_min)
        points += [(ends[0], east), (ends[1], east)]
    return points


def path_length(points, start=(0.0, 0.0)):
    total, here = 0.0, start
    for p in points:
        total += math.hypot(p[0] - here[0], p[1] - here[1])
        here = p
    return total


class Candidates:
    """Sightings merged by place. A thing seen twice from different spots is one candidate."""

    def __init__(self, merge_radius=1.5, min_sightings=2):
        self.merge_radius = merge_radius
        self.min_sightings = min_sightings
        self._items = []

    def add(self, north, east, quality, picture):
        """quality: bigger is better; the best picture and the average place are kept.

        picture is whatever should be kept, or a function that makes it (called only when kept).
        """
        def kept():
            return picture() if callable(picture) else picture
        for item in self._items:
            if math.hypot(item['north'] - north, item['east'] - east) <= self.merge_radius:
                n = item['sightings']
                item['north'] = (item['north'] * n + north) / (n + 1)
                item['east'] = (item['east'] * n + east) / (n + 1)
                item['sightings'] = n + 1
                if quality > item['quality']:
                    item['quality'], item['frame'] = quality, kept()
                return
        self._items.append({'north': north, 'east': east, 'quality': quality,
                            'frame': kept(), 'sightings': 1})

    def confirmed(self):
        """Candidates seen enough times, most sightings first, with stable ids 1, 2, ..."""
        seen = [(i, c) for i, c in enumerate(self._items, 1) if c['sightings'] >= self.min_sightings]
        return sorted(({**c, 'id': i} for i, c in seen), key=lambda c: -c['sightings'])
