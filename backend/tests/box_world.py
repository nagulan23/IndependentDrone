"""A made-up world of upright boxes for the pilot: a drone that flies straight, with a lidar and a depth camera like the simulated ones."""
import asyncio
from io import BytesIO
import math

from agent.space import rotation
from contracts.agent import Blocked, Limits, Point, Scan, Seen
from contracts.fakes import FakeDroneService, FakeModel, FakeSupervisor
import numpy as np
from PIL import Image

LIMITS = Limits(geofence=[(-60, -75), (70, -75), (70, 75), (-60, 75)])
W, H, F = 1280, 720, 1108.5


def box(north, east, deep, wide, high, low=0.0):
    """Its middle on the ground, its size, and from where to where it reaches up."""
    return (north - deep / 2, east - wide / 2, low), (north + deep / 2, east + wide / 2, high)


def rays_hit(at, rays, boxes, ground=True):
    """How far each ray (N x 3, any length) goes until it hits something, in lengths of the ray."""
    with np.errstate(divide='ignore', invalid='ignore'):
        best = np.where(rays[..., 2] < 0, -at[2] / rays[..., 2], np.inf) if ground else np.full(rays.shape[:-1], np.inf)
        for low, high in boxes:
            a, b = (np.array(low) - at) / rays, (np.array(high) - at) / rays
            near, far = np.nanmax(np.minimum(a, b), axis=-1), np.nanmin(np.maximum(a, b), axis=-1)
            best = np.where((near < far) & (near > 0) & (near < best), near, best)
    return best


def distance(p, boxes):
    """From a place to the nearest box."""
    return min((math.dist(p, [min(max(v, a), b) for v, a, b in zip(p, low, high)]) for low, high in boxes), default=math.inf)


class BoxWorld(FakeDroneService):

    def __init__(self, *boxes, at=(0, 0, 5)):
        super().__init__(FakeSupervisor(LIMITS))
        self.boxes, self.position = list(boxes), Point(**dict(zip(('north', 'east', 'up'), at)))
        self.path, self.nearest, self.shots, self.looked = [at], math.inf, {}, {}
        self.no_way = None  # a test's own reason for the supervisor to stop
        self.on_the_way = lambda place: None

    async def fly(self, command):
        here = np.array([self.position.north, self.position.east, self.position.up])
        to = np.array([command.point.north, command.point.east, command.point.up])
        far = float(np.linalg.norm(to - here))
        if far > .5 and math.hypot(*(to - here)[:2]) > .5:
            self.heading = math.degrees(math.atan2(to[1] - here[1], to[0] - here[0])) % 360
        for step in np.linspace(0, 1, max(2, math.ceil(far / .5)))[1:]:
            place = here + (to - here) * step
            if self.no_way and self.no_way(place):
                raise Blocked('2.7 m from an obstacle')
            self.position = Point(north=place[0], east=place[1], up=place[2])
            self.nearest = min(self.nearest, distance(place, self.boxes))
            self.on_the_way(place)
            await asyncio.sleep(0)
        self.path.append(tuple(float(v) for v in to))

    async def aim(self, command):
        assert command.tilt is None or command.tilt <= 45, 'the gimbal does not look higher'
        await super().aim(command)

    async def scan(self):
        turn = math.radians(self.heading) / 2
        q = (math.cos(turn), 0, 0, math.sin(turn))
        up, right = np.meshgrid(np.radians(np.linspace(-30, 30, 31)), np.radians(np.linspace(-135, 135, 271)), indexing='ij')
        rays = np.stack([np.cos(up) * np.cos(right), np.cos(up) * np.sin(right), -np.sin(up)], -1) @ rotation(q).T * (1, 1, -1)
        far = rays_hit((self.position.north, self.position.east, self.position.up), rays, self.boxes)
        return Scan(position=self.position, attitude=q, rows=31, columns=271, lowest=-30, row_step=2, first=-135, column_step=1,
                    ranges_cm=np.where(far < 30, np.round(np.where(far < 30, far, 0) * 100), 0).astype(int).ravel().tolist())

    async def look(self):
        look = await super().look()
        turn, tilt = math.radians(look.heading), math.radians(look.tilt)
        ys, xs = np.mgrid[0:H:8, 0:W:8] + 4
        right, below = (xs - W / 2) / F, (ys - H / 2) / F
        level = math.cos(tilt) + below * math.sin(tilt)
        rays = np.stack([level * math.cos(turn) - right * math.sin(turn), level * math.sin(turn) + right * math.cos(turn),
                         math.sin(tilt) - below * math.cos(tilt)], -1)
        far = rays_hit((look.position.north, look.position.east, look.position.up), rays, self.boxes)
        out = BytesIO()
        Image.fromarray(np.where(far < 30, np.where(far < 30, far, 0) * 1000, 0).astype(np.uint16).repeat(8, 0).repeat(8, 1)).save(out, 'PNG', compress_level=1)
        photo = BytesIO()
        Image.new('RGB', (W, H), (40 + 10 * (len(self.shots) % 20), 140, 90)).save(photo, 'JPEG')  # each photo's own bytes, so that a model can tell them apart
        self.shots[look.photo_id] = photo.getvalue(), out.getvalue()
        self.looked[photo.getvalue()] = look
        return look

    async def photo(self, photo_id):
        return self.shots[photo_id][0]

    async def depth(self, photo_id):
        return self.shots[photo_id][1]


class BoxModel(FakeModel):
    """Finds the boxes it is told to look for: always, as far as they are in the picture."""

    def __init__(self, drone: BoxWorld, *wanted):
        super().__init__()
        self.drone, self.wanted = drone, list(wanted)

    async def see(self, image, question, schema):
        self.asked.append(('see', question))
        seen = self.drone.looked.get(image)  # the pose of the photo it is shown, not where the drone is by now
        here, turn, tilt = (seen.position, math.radians(seen.heading), math.radians(seen.tilt)) if seen else (
            self.drone.position, math.radians(self.drone.heading), math.radians(self.drone.tilt))
        found = []
        for low, high in self.wanted:
            corners = np.array([(n, e, u) for n in (low[0], high[0]) for e in (low[1], high[1]) for u in (low[2], high[2])])
            n, e, u = (corners - (here.north, here.east, here.up)).T
            level, aside = n * math.cos(turn) + e * math.sin(turn), e * math.cos(turn) - n * math.sin(turn)
            ahead, below = level * math.cos(tilt) + u * math.sin(tilt), level * math.sin(tilt) - u * math.cos(tilt)
            if (ahead < .5).any():
                continue
            x, y = aside / ahead * F + W / 2, below / ahead * F + H / 2
            x1, x2, y1, y2 = max(0, x.min()), min(W, x.max()), max(0, y.min()), min(H, y.max())
            if x2 - x1 > 8 and y2 - y1 > 8:
                found.append({'bbox_2d': [round(x1 / W * 1000), round(y1 / H * 1000), round(x2 / W * 1000), round(y2 / H * 1000)],
                              'label': 'box'})
        return Seen(answer={'objects': found}, likelihoods=[.9] * len(found))
