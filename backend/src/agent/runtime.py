"""Every skill a program can call, done with the real drone and the real model (CONTRACT.md, "Skills").

`checkpoint` and `done` are not here: the sandbox ends the program itself. `pilot.py` finds the way of every flight; what is
here decides where to look from, and notices when a thing is no longer where it was seen.
"""
import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from contracts.agent import (
    Aim, AimAt, Area, Blocked, Heading, LimitReached, Lost, Photo, Point, Reply, Search, Seen, Sighting, SkillError, State, TakeOff, Tilt, View,
)
import numpy as np

from . import views
from .eyes import Eyes
from .pilot import Pilot
from .report import placed
from .sight import ground_range, to_world
from .space import CLEAR_M as KEEP_M

log = logging.getLogger('runtime')
LONGEST_WAIT_S = 120
LANDING_STEP_M, BESIDE_LANDING_M = .5, .5  # nothing known that is higher than the first may be below a landing, within the second
BESIDE_M = KEEP_M + .4  # between a view and the side of what it shows
TOO_CLOSE_M = 4.0       # a thing nearer than this that does not fit into the photo is looked at again from farther away
FARTHER, FARTHEST_M = 1.7, 15.0  # how much farther each time, and the most
AHEAD = 2  # photos the drone may take while the model has not yet judged the first of them
LOOK_TRIES = 3  # a photo the drone refused for not holding still is asked for again, as often as this
CHECK_EVERY_M = 5.0     # flown towards a thing between two looks at whether it is still there
SAME_PLACE_M = 1.5      # a thing found this near to where it was is the same, and still there
MOVED_M = 4.0           # up to here it has moved a little, and the view is moved with it
LOOK_AGAIN_S = 150.0    # known() looks again for this long in one call, and goes on with the rest in the next: a skill call may take 240 s
SIDES = 3               # what was found is looked at again from this many sides before known() gives it to a program
SIDE_BACK_M, SIDE_ABOVE_M = 4.0, 3.0  # from it, and above its top
APPROACH_M, MOST_TRIES, MOST_FAR = 20.0, 3, 2  # a thing too far to measure is gone to until it is this near; tries for each, and things
SIZES_DIFFER = 3.0      # things of one description that differ by this factor in size are said to the user


async def nobody(question, options, wait_s):
    return Reply()


class Runtime(Eyes):
    """`tell(text)` and `ask(question, options, wait_s)` reach the user."""

    def __init__(self, drone, model, tell: Callable[[str], None] = lambda text: None,
                 ask: Callable[..., Awaitable[Reply]] = nobody):
        super().__init__(drone, model)
        self.tell, self.ask = tell, ask
        self.pilot = Pilot(drone)
        self.checked = set()   # ids of what was looked at again from several sides
        self.reacted = set()   # ids of finds a search has checked
        self.refused = []      # (label, north, east) of finds a check or a closer look said no to
        self.sizes_told = None

    async def look(self) -> Photo:
        for attempt in range(LOOK_TRIES):
            try:
                photo = await super().look()
                break
            except SkillError as error:  # a slow simulator or a busy Mac: the drone had no time to settle; wait and try again
                if 'hold still' not in error.reason or attempt == LOOK_TRIES - 1:
                    raise
        self.pilot.saw(self.looks[photo.id], self.depths[photo.id])
        return photo

    async def find(self, what: str, photo: Photo | None = None) -> list[Sighting]:
        """With no photo given, something close by that does not fit into the picture is looked at again from farther away;
        the drone then comes back to where it was."""
        here = None if photo else (await self.drone.state()).position
        found = await super().find(what, photo)
        if here and self.unmeasured:
            found = [*found, *await self._measure_far(what, here)]
        return await self._whole_again(found, here) if here else found

    async def _whole_again(self, found: list[Sighting], here: Point) -> list[Sighting]:
        """What is cut off and near is backed away from until it fits; then the drone is back at `here`, aimed as it was."""
        if not found or self.looks[found[0].photo].tilt < -60:
            return found
        for thing in found:
            if thing.cut_off and self._distance(thing) < TOO_CLOSE_M:
                heading, tilt = self.looks[thing.photo].heading, self.looks[thing.photo].tilt
                await self._whole(thing)
                await self.pilot.fly(here)
                await self.drone.aim(AimAt(heading=heading, tilt=tilt))
                return [self.sightings.things[s.id] for s in found]
        return found

    async def look_around(self, what: str, tilt: float = -15) -> list[Sighting]:
        """The eight directions of the compass, a photo in each; what each shows is found and merged with the rest. known(what) then looks at it again."""
        return (await self._search(what, 'all', self._turn(tilt))).things

    async def search(self, what: str, until: Literal['all', 'first', 'mine'] = 'all', views: list[View] | None = None) -> Search:
        if until not in ('all', 'first', 'mine'):
            raise ValueError("until is 'all', 'first' or 'mine'")
        if views is not None and not views:
            raise ValueError('views is empty')
        return await self._search(what, until, [(v.aim, v.point) for v in views] if views else self._turn(-15))

    @staticmethod
    def _turn(tilt: float):
        return [((heading, tilt), None) for heading in range(0, 360, 45)]

    async def _search(self, what: str, until: str, stops: list) -> Search:
        """Goes through `stops` (an aim and, for a view, the place to fly to), taking each photo and moving on while the model judges the last
        one, at most `AHEAD` photos ahead. With `until` 'first' or 'mine' each find is also checked while the drone goes on (see `_reaction`), and
        the search ends at a clear match, or when the user says so. What needs flying to (far things, cut-off things) is done after a full run."""
        start = (await self.drone.state()).position
        step = None
        queue, judged, rejected, state = [], [], set(), {'away': False, 'stopped': 'finished', 'chosen': None, 'visited': 0, 'unsure': set(), 'decided': set()}

        async def settle(at=0):
            """A judging: a photo is placed (and its new finds queued to be checked), a check gets its reaction."""
            kind, item, task = queue.pop(at)
            if kind == 'photo':
                seen = await task
                got = self._place(what, item, seen)
                for thing in got:  # one that was refused before, found again under a new number
                    if any(label == what and math.dist((north, east), (thing.north, thing.east)) <= max(1.5, thing.size_m / 2)
                           for label, north, east in self.refused):
                        self.sightings.forget(thing.id)
                        self.reacted.add(thing.id)
                got = [t for t in got if t.id in self.sightings.things]
                judged.append((item, got, self.unmeasured))
                if until != 'all':
                    for thing in got:
                        if thing.id not in self.reacted and thing.id not in rejected:
                            self.reacted.add(thing.id)
                            queue.append(('check', thing, asyncio.create_task(self._checking(what, thing))))
                return False
            done = await self._reaction(what, until, await task, item, rejected, state)
            state['decided'].add(item.id)
            return done
        try:
            i = 0
            while i < len(stops):
                step = asyncio.create_task(self._take(*stops[i], start, state))
                done = False
                while not step.done():
                    waiting = [task for kind, _, task in queue if kind == 'check' and not task.done()]
                    oldest = next((n for n, (kind, _, _) in enumerate(queue) if kind == 'photo'), None)
                    if oldest is not None:
                        waiting.append(queue[oldest][2])
                    await asyncio.wait({step, *waiting}, return_when=asyncio.FIRST_COMPLETED)
                    if oldest is not None and queue[oldest][2].done() and not step.done():
                        await settle(oldest)  # the oldest photo is judged: its finds are placed and checked while the drone moves
                        continue
                    ready = next((n for n, (kind, thing, task) in enumerate(queue) if kind == 'check' and task.done() and not step.done()
                                  and self._matters(task, thing)), None)
                    if ready is not None:  # a check that sets the drone to do something is back: break off the move and the photo for it
                        step.cancel()
                        await asyncio.gather(step, return_exceptions=True)
                        state['away'] = True
                        done = await settle(ready)
                        break
                if done:
                    break
                if step.cancelled() or step.exception() or not step.done():
                    if step.cancelled():
                        continue  # the same view again, after the reaction
                    raise step.exception()
                photo = step.result()
                i += 1
                state['visited'] = max(state['visited'], i)
                queue.append(('photo', photo, asyncio.create_task(self._judging(what, photo))))
                while not done:
                    ready = next((n for n, (kind, _, task) in enumerate(queue) if kind == 'check' and task.done()), None)
                    if ready is not None:  # a find's check is back: react at once, before the next view
                        done = await settle(ready)
                    elif any(kind == 'photo' for kind, _, _ in queue) and queue[next(n for n, (kind, _, _) in enumerate(queue) if kind == 'photo')][2].done():
                        await settle(next(n for n, (kind, _, _) in enumerate(queue) if kind == 'photo'))
                    elif sum(kind == 'photo' for kind, _, _ in queue) > AHEAD:  # too far ahead: wait for the oldest photo, or for a check that is back first
                        oldest = next(n for n, (kind, _, _) in enumerate(queue) if kind == 'photo')
                        await asyncio.wait({queue[oldest][2], *(task for kind, _, task in queue if kind == 'check')}, return_when=asyncio.FIRST_COMPLETED)
                    else:
                        break
                if done:
                    break
            while queue and state['stopped'] == 'finished' and state['chosen'] is None:
                if await settle(next((n for n, (kind, _, _) in enumerate(queue) if kind == 'check'), 0)):
                    break
        finally:
            if step is not None:
                step.cancel()  # a move or a photo still under way must not go on when the search is over or has failed
            for _, _, task in queue:
                task.cancel()
            await asyncio.gather(*(task for _, _, task in queue), *([step] if step else []), return_exceptions=True)
        found = {}
        for photo, got, unmeasured in judged:
            if state['stopped'] == 'finished' and state['chosen'] is None:
                self.unmeasured = unmeasured
                if unmeasured:
                    got = [*got, *await self._measure_far(what, start)]
                got = await self._whole_again(got, start)
            found.update({s.id: s for s in got})
        alive = [self.sightings.things[id] for id in found if id in self.sightings.things and id not in rejected]
        if until != 'all' and state['stopped'] != 'finished':  # the search ended before these were checked
            state['unsure'] |= {t.id for t in alive if t.id not in state['decided'] and (state['chosen'] is None or t.id != state['chosen'].id)}
        things = [t for t in alive if t.id not in state['unsure']]
        if state['chosen'] is not None:
            things = [state['chosen'], *(t for t in things if t.id != state['chosen'].id)]
        return Search(things=things, unsure=[t for t in alive if t.id in state['unsure']], stopped=state['stopped'], left=len(stops) - state['visited'])

    async def _take(self, aim, point, start: Point, state: dict) -> Photo:
        """Moves to a stop of a search (a view's place, or back to the spot for an aim there) and takes its photo."""
        if point is not None:
            await self.go_to(point, aim)
            state['away'] = False
        else:
            if state['away']:
                await self.pilot.fly(start)
                state['away'] = False
            await self.aim(aim)
        return await self.look()

    def _matters(self, task, thing: Sighting) -> bool:
        """Whether a check that is back makes the drone do something: a clear match, or a maybe (a closer look), or a no about few pixels."""
        if task.cancelled() or task.exception() or task.result() is None:
            return False
        check = task.result()
        if check.verdict != 'no' or thing.id not in self.sightings.things:
            return True
        x1, y1, x2, y2 = self.sightings.best(thing.id)['box']
        return max(x2 - x1, y2 - y1) < views.SEEN_PX

    async def _checking(self, what: str, thing: Sighting):
        thing = self.sightings.things.get(thing.id)  # as it is by now: a later photo may show it better
        return await self.check(what, thing) if thing else None

    async def _reaction(self, what: str, until: str, check, thing: Sighting, rejected: set, state: dict) -> bool:
        """What a find's check makes the drone do; True when the search is over. A 'no' drops the find; a 'maybe' earns a closer look
        (stopping at the first side that says yes or no); a clear match ends a search for the first one, and asks the user in a search for
        one particular thing, which goes on when told to keep looking."""
        if check is None or thing.id not in self.sightings.things:
            return False
        verdict = check.verdict
        if verdict == 'no' and max(self.sightings.best(thing.id)['box'][2] - self.sightings.best(thing.id)['box'][0],
                                   self.sightings.best(thing.id)['box'][3] - self.sightings.best(thing.id)['box'][1]) < views.SEEN_PX:
            verdict = 'maybe'  # a no about a few pixels is thin evidence: a closer look decides
        if verdict == 'maybe':
            state['away'] = True
            verdict = await self._closer_look(thing, what)
        if verdict == 'no':
            self._refuse(thing)
            return False
        if verdict != 'clear':
            state['unsure'].add(thing.id)  # still a maybe after a closer look: kept, but not given as an answer
            return False
        thing = self.sightings.things[thing.id]
        self.checked.add(thing.id)  # looked at closely enough: known() need not look again
        if until == 'first':
            state['chosen'], state['stopped'] = thing, 'early'
            return True
        reply = await self.ask_user(f'This looks like the {what} ({thing.label} at {placed(thing.north, thing.east)}). Is it the one?',
                                    [thing, 'Keep looking', 'Come home'])
        if isinstance(reply.choice, Sighting):
            state['chosen'], state['stopped'] = thing, 'early'
            return True
        if reply.choice == 'Come home':
            state['stopped'] = 'home'
            return True
        if reply.choice == 'Keep looking':
            rejected.add(thing.id)
        return False  # no answer: it is kept, and the search goes on

    def _refuse(self, thing: Sighting):
        """A find a check said no to is forgotten, and so is the same thing if a later photo finds it again under a new number."""
        found = self.sightings.things.get(thing.id, thing)
        self.refused.append((found.label, found.north, found.east))
        self.sightings.forget(thing.id)

    async def _closer_look(self, thing: Sighting, what: str) -> str:
        """Up to `SIDES` sides, the nearest first; 'clear' or 'no' at the first side that says so, else 'maybe'."""
        self.checked.add(thing.id)
        first = thing.seen_from[-1].bearing if thing.seen_from else 0.0
        for turn in (0, 120, 240):
            thing = self.sightings.things.get(thing.id)  # as it is by now: its size may have been measured since
            if thing is None:
                return 'no'
            try:
                vote = await self._vote(thing, what, first + turn)
            except SkillError as error:
                log.info('cannot look closer at "%s" from %d degrees: %s', what, turn, error)
                continue
            if vote != 'unsure':
                return 'clear' if vote == 'yes' else 'no'
        return 'maybe'

    async def _judging(self, what: str, photo: Photo) -> Seen:
        return await self._boxes(what, photo)

    async def known(self, what: str | None = None) -> list[Sighting]:
        """With a description, what was found of it and not yet looked at again is looked at from three sides first, and what
        most sides show to be something else is forgotten and the user told. That takes flying: known() is for after the search."""
        if what and (await self.drone.state()).flying:
            await self._look_again(what)
        return super().known(what)

    async def _look_again(self, what: str):
        new = [s for s in super().known(what) if s.id not in self.checked]
        until = time.monotonic() + LOOK_AGAIN_S
        for thing in new:
            if time.monotonic() >= until:
                break
            await self._check(thing, what)
        kept = super().known(what)
        sizes = sorted(s.size_m for s in kept)
        if new and len(sizes) > 1 and sizes[-1] > SIZES_DIFFER * max(sizes[0], .1) and (what, sizes) != self.sizes_told:
            self.sizes_told = what, sizes
            self.tell_user(f'The {what} found differ a lot in size: from {sizes[0]:.1f} m to {sizes[-1]:.1f} m across.')

    async def _check(self, thing: Sighting, what: str):
        """Looks at a thing from up to three sides, as far as they can be reached, and stops at the first side that is sure: a look votes
        yes or no, and one that cannot tell, such as a thing cut off by the picture, votes unsure and the next side is tried. It is forgotten
        when more looks say no than yes."""
        self.checked.add(thing.id)
        first = thing.seen_from[-1].bearing if thing.seen_from else 0.0
        votes = []
        for turn in (0, 120, 240, 60, 180, 300):  # the last three stand in for sides that cannot be reached
            if len(votes) == SIDES or votes and votes[-1] != 'unsure':  # the first side that is sure settles it
                break
            try:
                votes.append(await self._vote(thing, what, first + turn))
            except SkillError as error:
                log.info('cannot look at "%s" from %d degrees: %s', what, turn, error)
                if isinstance(error, LimitReached) and self.pilot.space and 'photos' in str(error):
                    break
        if votes.count('no') > votes.count('yes'):
            self.sightings.forget(thing.id)
            self.tell_user(f'The {what} at {placed(thing.north, thing.east)} was not one: {votes.count("no")} of {len(votes)} '
                           'close looks said no.')

    async def _vote(self, thing: Sighting, what: str, bearing: float) -> str:
        spot = views.around(thing, max(SIDE_BACK_M, 1.3 * thing.size_m + BESIDE_M), bearing % 360, thing.top_m + SIDE_ABOVE_M)
        await self.go_to(spot, Point(north=thing.north, east=thing.east, up=thing.up))
        photo = await self.look()
        before = set(self.sightings.things)
        found = await super().find(what, photo)
        near = sorted((math.dist((s.north, s.east), (thing.north, thing.east)), s.id) for s in found)
        if not near or near[0][0] > max(MOVED_M, thing.size_m / 2):
            return 'no'
        for _, id in near[1:]:
            if id not in before and id != thing.id:
                self.sightings.forget(id)  # the same thing again, placed a little differently
        id = near[0][1]
        if id not in self.sightings.things:
            return 'no'
        seen = next(e for e in reversed(self.sightings.seen[id]) if e['photo'] == photo.id)
        if seen['cut_off']:
            return 'unsure'
        about = self.sightings.things[id].model_copy(update={'size_m': seen['size_m'], 'recess_m': seen['recess_m']})
        check = await self.check(what, about, seen)
        log.info('a close look for "%s": %s, %s: %s', what, check.name, check.colour, check.verdict)
        return {'clear': 'yes', 'no': 'no'}.get(check.verdict, 'unsure')

    async def _measure_far(self, what: str, here: Point) -> list[Sighting]:
        """What the model saw but the depth camera could not measure (it reaches 30 m): the ground it stands on gives a rough distance,
        so the drone flies toward it until it is `APPROACH_M` away, looks again and measures it, and comes back to where it was.
        When that does not work the user is told what was seen and how far away it is."""
        seen = []
        for box, look in self.unmeasured:
            base = ground_range(look, (box[0] + box[2]) / 2, box[3])
            seen.append((base[2] if base else math.inf, box, look, base))
        seen.sort(key=lambda s: s[0])
        first = seen[0][2]
        out = []
        for _, box, look, base in seen[:MOST_FAR]:
            out += await self._go_and_measure(what, box, look, base)
        try:
            await self.pilot.fly(here)
            await self.drone.aim(AimAt(heading=first.heading, tilt=first.tilt))
        except SkillError as error:
            log.info('could not come back after measuring a "%s": %s', what, error)
        return out

    async def _go_and_measure(self, what, box, look, base) -> list[Sighting]:
        """Up to `MOST_TRIES` times: fly toward the thing, look again, and measure it if its depth is there now."""
        for _ in range(MOST_TRIES):
            if base is None:
                break
            north, east, away = base
            here = (await self.drone.state()).position
            reach = math.hypot(north - here.north, east - here.east)
            if reach <= APPROACH_M + 1:
                break  # near enough already, and still no depth: another look would not change that
            to = (reach - APPROACH_M) / reach
            spot = Point(north=here.north + (north - here.north) * to, east=here.east + (east - here.east) * to, up=here.up)
            half = (box[3] - box[1]) / look.focal_px * away / 2  # about half its height
            try:
                await self.pilot.fly(spot)
                heading, tilt = views.aim_from(spot, Point(north=north, east=east, up=half), 0)
                await self.drone.aim(AimAt(heading=heading, tilt=max(-90.0, min(45.0, tilt))))
                found = await Eyes.find(self, what, await self.look())
            except SkillError as error:
                log.info('cannot go to a "%s" %.0f m away: %s', what, away, error)
                break
            if found:
                return found
            if not self.unmeasured:
                break  # the model does not see it any more
            box, look = max(self.unmeasured, key=lambda u: u[0][3] - u[0][1])  # the largest of what is still without depth
            base = ground_range(look, (box[0] + box[2]) / 2, box[3]) or base
        if base:
            self.tell_user(f'A {what} was seen about {base[2]:.0f} m away, at about {placed(base[0], base[1])}, but could not be measured.')
        else:
            self.tell_user(f'A {what} was seen, but not how far away it is, so it could not be measured.')
        return []

    def _distance(self, thing):
        return self.sightings.best(thing.id)['distance']

    async def _whole(self, thing: Sighting) -> Sighting:
        """Back away along the side the drone is on until the thing fits into a photo; as good as it gets when it never does."""
        for _ in range(3):
            if not thing.cut_off:
                break
            here = (await self.drone.state()).position
            north, east = here.north - thing.north, here.east - thing.east
            level = math.hypot(north, east) or 1.0
            far = min(max(level, self._distance(thing)) * FARTHER, FARTHEST_M)
            if far < level + 1:
                break
            spot = Point(north=thing.north + north / level * far, east=thing.east + east / level * far, up=here.up)
            try:
                await self.pilot.fly(spot)
            except (Blocked, LimitReached) as error:
                log.info('cannot back away from "%s": %s', thing.label, error)
                break
            seen = await self._see_again(thing, MOVED_M)
            if not seen:
                break
            thing = seen
        return thing

    async def _see_again(self, thing: Sighting, within: float) -> Sighting | None:
        """Aim at where a thing was and find it there: the nearest one of its description."""
        here = (await self.drone.state()).position
        heading, tilt = views.aim_from(here, thing, 0)
        await self.drone.aim(AimAt(heading=heading, tilt=max(-90.0, min(45.0, tilt))))
        found = await super().find(thing.label, await self.look())
        near = sorted((math.dist((s.north, s.east), (thing.north, thing.east)), s.id) for s in found)
        return self.sightings.things[near[0][1]] if near and near[0][0] <= max(within, thing.size_m / 2) else None

    def _still_there(self, thing: Sighting):
        """A check for the pilot: whether the camera's depth, aimed at the thing, still ends there. Something nearer may hide
        it; when the depth goes on behind it, the model looks, and `Lost` is raised when it does not find it."""
        since = 0.0

        async def check(flown):
            nonlocal since
            since += flown
            here = (await self.drone.state()).position
            away = math.dist((here.north, here.east, here.up), (thing.north, thing.east, thing.up))
            if since < CHECK_EVERY_M or away > 25:
                return
            since = 0.0
            look, depth = await self.pilot.depth_there(*views.aim_from(here, thing, 0))
            middle = depth[look.height * 9 // 20:look.height * 11 // 20, look.width * 9 // 20:look.width * 11 // 20]
            seen = float(np.median(np.where(np.isnan(middle), np.inf, middle)))
            if seen > away + thing.size_m / 2 + 1.0 and not await self._see_again(thing, MOVED_M):
                self._lost(thing)
        return check

    def _lost(self, thing):
        self.sightings.forget(thing.id)  # or known() would send the drone there again
        raise Lost(f'the {thing.label} is no longer where it was seen')

    async def take_off(self, height: float) -> None:
        warm = getattr(self.model, 'warm', None)  # the model loads while the drone climbs
        if warm:
            self.warming = asyncio.create_task(warm())
        await self.drone.take_off(TakeOff(up=height))

    async def land(self) -> None:
        state = await self.drone.state()
        if not state.flying:
            return
        here = state.position
        for thing in self.sightings.known():
            if thing.top_m > LANDING_STEP_M and np.hypot(thing.north - here.north, thing.east - here.east) < thing.size_m / 2 + BESIDE_LANDING_M:
                raise Blocked(f'"{thing.label}" is below, {thing.top_m:.1f} m high; land beside it')
        await self.drone.land()

    async def go_to(self, point: Point, face: Point | None = None) -> None:
        await self.pilot.fly(point)
        if face:
            heading, tilt = views.aim_from((await self.drone.state()).position, face, 0)  # north at the top of a picture taken straight down
            await self.drone.aim(AimAt(heading=heading, tilt=max(-90.0, min(45.0, tilt))))

    async def move(self, forward: float, right: float, up: float) -> None:
        here, turn = (await self.drone.state()).position, await self.pilot.heading()
        await self.pilot.fly(Point(north=here.north + forward * math.cos(turn) - right * math.sin(turn),
                                   east=here.east + forward * math.sin(turn) + right * math.cos(turn), up=here.up + up))
        await self.drone.aim(AimAt(heading=math.degrees(turn) % 360 % 360))

    async def aim(self, target: Aim) -> None:
        if isinstance(target, Heading):
            command = AimAt(heading=target.degrees)
        elif isinstance(target, Tilt):
            command = AimAt(tilt=target.degrees)
        elif isinstance(target, tuple):
            command = AimAt(heading=target[0] % 360 % 360, tilt=target[1])
        else:
            heading, tilt = views.aim_from((await self.drone.state()).position, target, 0)
            command = AimAt(heading=heading, tilt=tilt)
        await self.drone.aim(command)

    async def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None:
        known = target.id in self.sightings.things
        if known:
            target = await self._whole(target)
        spot = views.around(target, max(distance, target.size_m / 2 + BESIDE_M), bearing, height)
        await self.pilot.fly(spot, self._still_there(target) if known else None)
        await self.go_to(spot, Point(north=target.north, east=target.east, up=target.up))
        if not known:
            return
        seen = await self._see_again(target, MOVED_M) or await self._see_again(target, MOVED_M)
        if not seen:
            self._lost(target)
        if seen.id != target.id and math.dist((seen.north, seen.east), (target.north, target.east)) > SAME_PLACE_M:
            self.sightings.forget(target.id)
            await self.go_to(views.around(seen, max(distance, seen.size_m / 2 + BESIDE_M), bearing, height),
                             Point(north=seen.north, east=seen.east, up=seen.up))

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

    async def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
        """Its size is measured first if no photo shows it whole, because the views keep clear of its sides."""
        if target.cut_off and target.id in self.sightings.things and (await self.drone.state()).flying:
            target = await self._whole(target)
        return views.ring(target, max(distance, target.size_m / 2 + BESIDE_M), heights, count)

    async def distance(self, a: Point | Sighting, b: Point | Sighting) -> float:
        if isinstance(a, Sighting) and isinstance(b, Sighting) and a.id == b.id:
            raise ValueError('that is the same thing twice; measure between two different things, each one taken from its own list')
        return math.hypot(a.north - b.north, a.east - b.east)

    async def state(self) -> State:
        return await self.drone.state()

    def tell_user(self, text: str) -> None:
        self.tell(text)

    async def ask_user(self, question: str, options: list[Sighting | str] = [], wait_s: int = LONGEST_WAIT_S) -> Reply:
        return await self.ask(question, options, min(wait_s, LONGEST_WAIT_S))
