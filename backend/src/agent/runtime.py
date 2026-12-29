"""Every skill a program can call, done with the real drone and the real model (CONTRACT.md, "Skills").

`checkpoint` and `done` are not here: the sandbox ends the program itself. Flying is the simple kind: straight legs that
the supervisor watches. Climbing only through seen space and checks on the way come with phase 17.
"""
from collections.abc import Awaitable, Callable

from contracts.agent import (
    Aim, AimAt, Area, Blocked, Fly, Heading, LimitReached, Move, Photo, Point, Reply, Sighting, State, TakeOff, Tilt, View,
)
import numpy as np

from . import views
from .eyes import Eyes
from .sight import to_world

LONGEST_WAIT_S = 120
LANDING_STEP_M, CLEAR_M = .5, .5  # nothing known that is higher than the first may be below a landing, within the second
SAME_PLACE_M = 1.0  # closer than this over the ground needs no climb first


async def nobody(question, options, wait_s):
    return Reply()


class Runtime(Eyes):
    """`tell(text)` and `ask(question, options, wait_s)` reach the user."""

    def __init__(self, drone, model, tell: Callable[[str], None] = lambda text: None,
                 ask: Callable[..., Awaitable[Reply]] = nobody):
        super().__init__(drone, model)
        self.tell, self.ask = tell, ask

    async def take_off(self, height: float) -> None:
        await self.drone.take_off(TakeOff(up=height))

    async def land(self) -> None:
        state = await self.drone.state()
        if not state.flying:
            return
        here = state.position
        for thing in self.sightings.known():
            if thing.top_m > LANDING_STEP_M and np.hypot(thing.north - here.north, thing.east - here.east) < thing.size_m / 2 + CLEAR_M:
                raise Blocked(f'"{thing.label}" is below, {thing.top_m:.1f} m high; land beside it')
        await self.drone.land()

    async def go_to(self, point: Point, face: Point | None = None) -> None:
        here = (await self.drone.state()).position
        if np.hypot(point.north - here.north, point.east - here.east) > SAME_PLACE_M:
            level = max(here.up, point.up)
            if level > here.up + .5:
                await self.drone.fly(Fly(point=here.model_copy(update={'up': level})))
            if level > point.up + .5:
                await self.drone.fly(Fly(point=point.model_copy(update={'up': level})))
        if not face:
            return await self.drone.fly(Fly(point=point))
        heading, tilt = views.aim_from(point, face, 0)  # north at the top of a picture taken straight down
        await self.drone.fly(Fly(point=point))
        await self.drone.aim(AimAt(heading=heading, tilt=tilt))

    async def move(self, forward: float, right: float, up: float) -> None:
        await self.drone.move(Move(forward=forward, right=right, up=up))

    async def aim(self, target: Aim) -> None:
        if isinstance(target, Heading):
            command = AimAt(heading=target.degrees)
        elif isinstance(target, Tilt):
            command = AimAt(tilt=target.degrees)
        elif isinstance(target, tuple):
            command = AimAt(heading=target[0] % 360, tilt=target[1])
        else:
            heading, tilt = views.aim_from((await self.drone.state()).position, target, 0)
            command = AimAt(heading=heading, tilt=tilt)
        await self.drone.aim(command)

    async def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None:
        await self.go_to(views.around(target, distance, bearing, height), Point(north=target.north, east=target.east, up=target.up))

    def area(self, sighting: Sighting | Area) -> Area:
        if isinstance(sighting, Area):
            return sighting
        if sighting.id not in self.sightings.things:
            raise ValueError('that is not a sighting of this mission')
        best = self.sightings.best(sighting.id)
        x1, y1, x2, y2 = best['box']
        ys, xs = np.mgrid[y1:y2:2, x1:x2:2]
        seen = to_world(self.looks[best['photo']], xs, ys, self.depths[best['photo']][ys, xs])
        area = views.outline(*(v.ravel() for v in seen))
        if not area:
            raise LimitReached(f'too little of the ground of "{sighting.label}" was measured; look at it from nearer or higher')
        return area

    def rectangle(self, north_south: str, east_west: str) -> Area:
        return views.rectangle(north_south, east_west)

    async def sweep(self, area: Area | Sighting, object_size: float, height: float | None = None) -> list[View]:
        return views.sweep(self.area(area), object_size, (await self.drone.state()).limits, height)

    def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
        return views.ring(target, distance, heights, count)

    async def state(self) -> State:
        return await self.drone.state()

    def tell_user(self, text: str) -> None:
        self.tell(text)

    async def ask_user(self, question: str, options: list[Sighting | str] = [], wait_s: int = LONGEST_WAIT_S) -> Reply:
        return await self.ask(question, options, min(wait_s, LONGEST_WAIT_S))
