"""Photos for the drone service: picture, depth and position from one moment. No ROS imports."""
from collections import OrderedDict, deque
import math
import threading

import cv2
import numpy as np

KEEP = 20             # photos; the Mac fetches one straight after it is taken
STILL_S = 0.7         # the drone must have been still for this long before a picture arrives
STILL_M, STILL_DEG = 0.1, 0.3  # a camera creeping the last degrees to its aim (about 2 degrees a second) passed at 1.0 and was saved up to 3.4 degrees off the picture
JPEG_QUALITY = 92


def depth_png(depth):
    """Metres as a 16-bit PNG in millimetres; 0 where nothing was measured (too near, or beyond 30 m)."""
    measured = np.isfinite(depth) & (depth > 0) & (depth < 65)
    millimetres = np.zeros(depth.shape, np.uint16)
    millimetres[measured] = np.round(depth[measured] * 1000)
    return cv2.imencode('.png', millimetres, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes()


def jpeg(rgb):
    return cv2.imencode('.jpg', cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])[1].tobytes()


MOST_SILENT_S = 0.4   # the newest reading may be this much older than the moment of the picture; older, and the readings stopped
MOST_LATE_S = 3.0     # a picture older than this at its arrival is taken as that old


def lateness(sim_now, stamp):
    """How long ago a picture was taken, in seconds, from the simulation's clock and the picture's time stamp; 0 when the clock is not known."""
    if sim_now is None:
        return 0.0
    return max(0.0, min(sim_now - stamp, MOST_LATE_S))


def turned(a, b):
    """Degrees between two headings."""
    return abs((a - b + 180) % 360 - 180)


class Track:
    """Where the camera was during the last second: (time, north, east, up, heading, tilt)."""

    def __init__(self):
        self.places = deque(maxlen=200)

    def add(self, at, north, east, up, heading, tilt, nose=None, camera_at=None):
        """`nose` is the drone's own heading from the fast odometry, `camera_at` when the camera's reading (slow) came."""
        self.places.append((at, north, east, up, heading, tilt, heading if nose is None else nose, at if camera_at is None else camera_at))

    def still_at(self, now):
        """The newest place, if the camera did not move in the STILL_S before `now`; else None."""
        recent = [p for p in list(self.places) if now - STILL_S <= p[0] <= now]
        if len(recent) < 5 or recent[-1][0] - recent[0][0] < STILL_S * 0.7 or now - recent[-1][0] > MOST_SILENT_S:
            return None
        last = recent[-1]
        if last[7] < now - STILL_S:  # the camera's own reading is from before it stood still
            return None
        if any(math.dist(p[1:4], last[1:4]) > STILL_M or turned(p[4], last[4]) > STILL_DEG
               or abs(p[5] - last[5]) > STILL_DEG
               or turned(p[6], last[6]) > STILL_DEG for p in recent):
            return None
        return last[1:6]


class Pairs:
    """Finds the picture and the depth image with the same time stamp."""

    def __init__(self):
        self.waiting = {'picture': OrderedDict(), 'depth': OrderedDict()}

    def add(self, kind, stamp, item):
        """(picture, depth) once both are there, else None."""
        other = self.waiting['depth' if kind == 'picture' else 'picture'].pop(stamp, None)
        if other is not None:
            return (item, other) if kind == 'picture' else (other, item)
        mine = self.waiting[kind]
        mine[stamp] = item
        while len(mine) > 5:
            mine.popitem(last=False)
        return None


class Store:
    """The last KEEP photos: what the service answers, and the files behind it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.files = OrderedDict()
        self.count = 0

    def add(self, picture, depth):
        with self.lock:
            self.count += 1
            id = str(self.count)
            self.files[id] = {'.jpg': picture, '/depth.png': depth}
            while len(self.files) > KEEP:
                self.files.popitem(last=False)
            return id

    def get(self, id, which):
        with self.lock:
            return self.files.get(id, {}).get(which)
