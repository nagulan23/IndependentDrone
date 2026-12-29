"""The gateway with a made-up drone, for the phase 16 check: `python -m checks.agent_world`. The real model writes the programs, reads
the user's answers and words the report. The drone, its photos with depth, and what is seen in them come from a small drawn world,
because flying and seeing have checks of their own (phases 12 to 14). Extra: GET /check/drone, POST /check/block (the next flight is blocked).
"""
import asyncio
import logging
import math
import os
from io import BytesIO
from pathlib import Path
import re

from agent.eyes import BOXES
from agent.manager import MissionManager
from agent.model import LocalModel
from contracts.agent import Blocked, Point, Seen
from contracts.fakes import apart, FakeDroneService, FakeSupervisor
from contracts.gateway import Telemetry
from gateway.app import create_app
from gateway.companion import CompanionClient
import numpy as np
from PIL import Image
from starlette.responses import JSONResponse
from starlette.routing import Route
import uvicorn

from .programs import HOME, LIMITS

W, H, F = 1280, 720, 1108.5
# name, colour, middle (north, east), size (north-south, east-west, height)
THINGS = [('red toy car', (190, 30, 30), (20, 2), (.8, 1.4, .6)), ('red toy car', (150, 20, 40), (17, -9), (1.4, .8, .6)),
          ('red toy car', (220, 60, 50), (-18, 6), (.8, 1.4, .6)), ('blue ball', (40, 70, 200), (4, 20), (1.2, 1.2, 1.2))]
SPEED = 12  # m/s, so that the check does not wait for flights


class DrawnDrone(FakeDroneService):

    def __init__(self):
        super().__init__(FakeSupervisor(LIMITS))
        self.flying, self.position = False, Point(north=0, east=0, up=0)
        self.block_next, self.path, self.seen, self.shots = False, [], {}, {}

    async def take_off(self, command):
        await asyncio.sleep(.5)
        await super().take_off(command)

    async def fly(self, command):
        if self.block_next and math.hypot(command.point.north - self.position.north, command.point.east - self.position.east) > 2:
            self.block_next = False
            raise Blocked('a wall is 2.1 m ahead')
        await asyncio.sleep(apart(self.position, command.point) / SPEED)
        await super().fly(command)
        self.path.append([self.position.north, self.position.east, self.position.up])

    async def look(self):
        look = await super().look()
        self.shots[look.photo_id] = await asyncio.to_thread(self.draw, look)
        self.last = look.photo_id
        return look

    async def photo(self, photo_id):
        return self.shots[photo_id][0]

    async def depth(self, photo_id):
        return self.shots[photo_id][1]

    def draw(self, look):
        """The photo, its depth, and which thing each pixel shows."""
        turn, tilt = math.radians(look.heading), math.radians(look.tilt)
        ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
        right, below = (xs - W / 2) / F, (ys - H / 2) / F
        level = math.cos(tilt) + below * math.sin(tilt)
        ray = [level * math.cos(turn) - right * math.sin(turn), level * math.sin(turn) + right * math.cos(turn), math.sin(tilt) - below * math.cos(tilt)]
        at = look.position.north, look.position.east, look.position.up
        with np.errstate(divide='ignore', invalid='ignore'):
            depth = np.where(ray[2] < 0, -at[2] / ray[2], np.inf)
            shows = np.where(np.isfinite(depth), -1, -2)
            for n, (_, _, (north, east), (deep, wide, high)) in enumerate(THINGS):
                near, far = np.full((H, W), 0, np.float32), np.full((H, W), np.inf, np.float32)
                for axis, (low, top) in enumerate(((north - deep / 2, north + deep / 2), (east - wide / 2, east + wide / 2), (0, high))):
                    a, b = (low - at[axis]) / ray[axis], (top - at[axis]) / ray[axis]
                    near, far = np.maximum(near, np.minimum(a, b)), np.minimum(far, np.maximum(a, b))
                hit = (near < far) & (near > .1) & (near < depth)
                depth, shows = np.where(hit, near, depth), np.where(hit, n, shows)
        picture = np.zeros((H, W, 3), np.uint8)
        picture[shows == -2], picture[shows == -1] = (170, 200, 230), (90, 140, 80)
        for n, thing in enumerate(THINGS):
            picture[shows == n] = thing[1]
        photo, millimetres = BytesIO(), BytesIO()
        Image.fromarray(picture).save(photo, 'JPEG', quality=90)
        Image.fromarray(np.where(depth < 30, depth * 1000, 0).astype(np.uint16)).save(millimetres, 'PNG', compress_level=1)
        return photo.getvalue(), millimetres.getvalue(), shows


class ScriptedSight(LocalModel):
    """The real model for words; what it would see in a photo is taken from the drawn world."""

    def __init__(self, drone):
        super().__init__()
        self.drone = drone

    async def see(self, image, question, schema):
        shows = next(s for photo, _, s in self.drone.shots.values() if photo == image) if schema is BOXES else None
        if shows is None:
            return Seen(answer={'reason': 'it looks that way', 'answer': 'yes'})
        words, boxes = set(re.search(r'"(.*?)"', question)[1].lower().split()), []
        for n, (name, *_) in enumerate(THINGS):
            ys, xs = np.nonzero(shows == n)
            if name.split()[-1] in {w.rstrip('s') for w in words} and xs.size > 60:
                boxes.append({'bbox_2d': [round(1000 * v) for v in (xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H)], 'label': name})
        return Seen(answer={'objects': boxes}, likelihoods=[.9] * len(boxes))


class Controller:
    """The gateway's own link to the drone: what Stop, Land and Return use."""
    is_connected = True

    def __init__(self, drone):
        self.drone, self.commands = drone, []

    @property
    def state(self):
        return self.telemetry()

    def telemetry(self):
        p = self.drone.position
        return Telemetry(latitude=HOME[0] + p.north / 111_319.5, longitude=HOME[1] + p.east / 75_400, relativeAltitudeMeters=p.up,
                         batteryRemainingPercent=round(self.drone.battery_percent), flightMode='HOLD', isArmed=self.drone.flying,
                         headingDegrees=self.drone.heading, connected=True)

    async def connect(self): pass

    async def wait_for_vehicle(self, seconds): return True

    def close(self): pass

    async def _command(self, name):
        self.commands.append(name)
        return {'status': name}

    async def hold(self): return await self._command('HOLDING')

    async def land(self):
        self.drone.flying, self.drone.position = False, self.drone.position.model_copy(update={'up': 0})
        return await self._command('LANDING_INITIATED')

    async def return_to_launch(self):
        self.drone.flying, self.drone.position = False, Point(north=0, east=0, up=0)
        return await self._command('RTL_INITIATED')


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(message)s')
    logging.getLogger('httpx').setLevel(logging.WARNING)
    drone = DrawnDrone()
    controller = Controller(drone)
    app = create_app(controller, CompanionClient('http://127.0.0.1:1'), lambda **more: MissionManager(
        drone, ScriptedSight(drone), folder=Path(os.environ['MISSIONS_DIR']), longest_wait_s=float(os.environ.get('LONGEST_WAIT_S') or 120), **more))

    async def look(request):
        return JSONResponse({'flying': drone.flying, 'position': drone.position.model_dump(), 'path': drone.path, 'commands': controller.commands})

    async def block(request):
        drone.block_next = True
        return JSONResponse({})
    app.router.routes[:0] = [Route('/check/drone', look), Route('/check/block', block, methods=['POST'])]
    uvicorn.run(app, host='127.0.0.1', port=int(os.environ.get('PORT') or 4100), access_log=False, timeout_graceful_shutdown=1)


if __name__ == '__main__':
    main()
