"""Flies to a place round whatever is in the way (docs/ARCHITECTURE_AND_SETUP.md 5.8).

One leg after another: look round with the lidar, plan the rest of the way, fly its first straight part and go on looking while
flying. Space that nobody has looked into is looked at before the drone goes there. The supervisor on the drone stays the last word:
it stops a flight that comes too close, whatever is planned here.
"""
import asyncio
from collections.abc import Awaitable, Callable
import logging
import math

from contracts.agent import AimAt, Blocked, DroneService, Fly, LimitReached, Lost, Point
import numpy as np

from .sight import read_depth
from .space import as_array, as_point, Space

log = logging.getLogger('pilot')
LEG_M = 5.0            # near things, after which the way is planned again
OPEN_LEG_M = 18.0      # where nothing is near; as far as is seen well
WATCH_S = .5           # between two looks round while flying
MOST_LEGS = 60
TURNING = 12.0         # degrees a second from which a scan's directions are off
HIGHEST_TILT = 45.0    # the gimbal does not look higher
SEEN_ENOUGH = .1       # of the cubes beside a leg that may stay unseen, such as those a branch hides
ASIDE_M = (4.0, 7.0)   # how far to step aside to look at the space above
ARRIVED_M = .6

Check = Callable[[float], Awaitable[None]]  # told the metres flown since the last time


class Pilot:

    def __init__(self, drone: DroneService):
        self.drone = drone
        self.space: Space | None = None

    async def look_round(self) -> Point:
        """Take in what the lidar sees now; gives where the drone is."""
        state = await self.drone.state()
        if self.space is None:
            self.space = Space(state.limits)
        try:
            for _ in range(8):
                scan = await self.drone.scan()
                if abs(scan.turning) < TURNING:
                    await asyncio.to_thread(self.space.add_scan, scan)
                    break
                await asyncio.sleep(.15)
        except Lost as error:
            log.warning('no lidar: %s', error)  # the supervisor stops a flight without one
        return state.position

    async def heading(self) -> float:
        """Where the nose points, in radians."""
        w, x, y, z = (await self.drone.scan()).attitude
        return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))

    def saw(self, look, depth):
        """A photo's depth, taken for whatever reason."""
        if self.space:
            self.space.add_photo(look, depth)

    async def fly(self, goal: Point, check: Check | None = None) -> None:
        """Raises Blocked when no way leads there, LimitReached when the place is outside the limits. `check` is called
        after each leg, and may raise."""
        here = await self.look_round()
        space = self.space
        if not space.allowed(goal):
            raise LimitReached('the target is outside the geofence or too far from home')
        goal = space.within_limits(goal)
        looked = stops = gaps = 0
        for _ in range(MOST_LEGS):
            place = await asyncio.to_thread(space.clear_place, goal)
            if place is None:
                raise Blocked(f'something is within 3 m of the place {goal.north:.0f} m north, {goal.east:.0f} m east, {goal.up:.0f} m up; '
                              'stay farther from it, or go higher')
            if math.dist(as_array(here), as_array(place)) < ARRIVED_M:
                return await self.drone.fly(Fly(point=place))
            way = await asyncio.to_thread(space.way, here, place)
            if not way:
                raise Blocked('no way round what is in between was found')
            to = self._first_leg(here, way[0])
            unseen = self._hidden(here, to)
            if len(unseen):
                part = self._seen_part(here, to, unseen)
                if not part:
                    if looked >= 12:
                        raise Blocked('the way there cannot be seen, so it is not flown')
                    looked += 1
                    here = await self._look_into(here, to, unseen)
                    continue
                to = part
            try:
                await self._leg(here, to)
            except Blocked as error:
                if 'lidar gives nothing' in str(error) and gaps < 3:  # for a moment; nothing is in the way
                    gaps += 1
                    await asyncio.sleep(1)
                    here = await self.look_round()
                    continue
                stops += 1
                here = await self.look_round()
                again = await asyncio.to_thread(space.way, here, place)
                log.info('stopped: %s', error)
                if stops > 3 or again and self._same(way, again):
                    raise  # what stopped it is not on the map, so there is no way round to plan
                continue
            flown, here = math.dist(as_array(here), as_array(to)), await self.look_round()
            if check:
                await check(flown)
        raise Blocked('the way there is too winding')

    @staticmethod
    def _same(way, again):
        """Whether a new way takes the same turns as the one that was stopped."""
        return math.dist(as_array(way[0]), as_array(again[0])) < 1.0

    def _first_leg(self, here, corner):
        a, b = as_array(here), as_array(corner)
        far = np.linalg.norm(b - a)
        most = LEG_M if self.space.is_slow(a, b) else OPEN_LEG_M
        return corner if far <= most else as_point(a + (b - a) * most / far)

    def _hidden(self, here, to):
        """The unseen cubes beside a flight; none when they are so few that nothing much can be in them."""
        a, b = as_array(here), as_array(to)
        unseen = self.space.unseen(a, b, a)
        return unseen if len(unseen) > self._few(np.linalg.norm(b - a)) else unseen[:0]

    @staticmethod
    def _few(metres):
        return SEEN_ENOUGH * 8 * math.pi * (metres + 1)

    def _seen_part(self, here, to, unseen):
        """The leg as far as the space beside it was seen, if that is worth flying."""
        a, b = as_array(here), as_array(to)
        far = np.linalg.norm(b - a)
        ahead = (unseen - a) @ (b - a) / far
        for until in np.arange(math.floor(far), 1.9, -1.0):
            if (ahead < until + 1).sum() <= self._few(until):
                return as_point(a + (b - a) * until / far)
        return None

    # --- Flying and looking ---------------------------------------------------------------------
    async def _leg(self, here, to):
        """One straight flight, watched: what comes into view beside the rest of it stops it."""
        a, b = as_array(here), as_array(to)
        flying = asyncio.create_task(self.drone.fly(Fly(point=to)))
        try:
            while True:
                done, _ = await asyncio.wait({flying}, timeout=WATCH_S)
                if done:
                    return flying.result()
                now = as_array(await self.look_round())
                if np.linalg.norm(b - now) > 1.5 and not await asyncio.to_thread(self.space.flight_is_clear, now, b):
                    break
        finally:
            if not flying.done():
                flying.cancel()
                await asyncio.gather(flying, return_exceptions=True)
        log.info('something came into view; planning again')
        await self.stop()

    async def stop(self):
        await self.drone.fly(Fly(point=(await self.drone.state()).position))

    async def depth_there(self, heading, tilt):
        """Turn, and take in what the camera's depth shows, without the model."""
        await self.drone.aim(AimAt(heading=heading % 360 % 360, tilt=max(-90.0, min(HIGHEST_TILT, tilt))))
        look = await self.drone.look()
        depth = read_depth(await self.drone.depth(look.photo_id))
        await asyncio.to_thread(self.space.add_photo, look, depth)
        return look, depth

    async def _look_into(self, here, to, unseen) -> Point:
        """Look at the unseen space beside a leg: turn to it, then with the camera, then from a few metres aside."""
        space, a, b = self.space, as_array(here), as_array(to)
        way = b - a
        flat = math.hypot(*way[:2])
        tilt = math.degrees(math.atan2(way[2], flat))
        state_heading = math.degrees(math.atan2(way[1], way[0])) % 360 if flat > .5 else 0.0

        def still():
            return self._hidden(as_point(a), to)
        if abs(tilt) < 30:
            await self.drone.aim(AimAt(heading=state_heading, tilt=max(-90.0, min(HIGHEST_TILT, tilt))))
            here = await self.look_round()
            if not len(unseen := still()):
                return here
        if tilt < HIGHEST_TILT + 15:
            await self.depth_there(state_heading, tilt)
            if not len(unseen := still()):
                return here
            if tilt < -60:  # the long side of the picture the other way
                await self.depth_there(state_heading + 90, tilt)
                if not len(unseen := still()):
                    return here
        aside = await asyncio.to_thread(self._aside, a, unseen)
        for spot in aside:
            try:
                await self._leg(here, spot)
            except Blocked:
                here = await self.look_round()
                continue
            middle = unseen.mean(axis=0)
            at = as_array(spot)
            await self.depth_there(math.degrees(math.atan2(middle[1] - at[1], middle[0] - at[0])),
                                   math.degrees(math.atan2(middle[2] - at[2], math.hypot(*(middle - at)[:2]))))
            return await self.look_round()  # the way is planned again from here
        space.shut_off(unseen)
        return await self.look_round()

    def _aside(self, a, unseen):
        """Places level with the drone, seen to be free, from which the unseen space lies ahead and not overhead; at most one."""
        space = self.space
        middle = unseen.mean(axis=0)
        for far in ASIDE_M:
            for turn in range(0, 360, 45):
                spot = a + far * np.array([math.cos(math.radians(turn)), math.sin(math.radians(turn)), 0])
                if (space.allowed(as_point(spot)) and space.flight_is_clear(a, spot) and not len(self._hidden(as_point(a), as_point(spot)))
                        and abs(middle[2] - spot[2]) < 1.2 * math.hypot(*(middle - spot)[:2])):
                    return [as_point(spot)]
        return []
