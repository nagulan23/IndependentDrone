"""A stand-in for each piece of the agent layer, for testing and building its neighbours without it.

Each does the least that keeps the contract: canned answers, straight-line flight, a flat world.
"""
from collections.abc import Callable
import math
from typing import Any, Optional, Union

from .agent import (
    AgentMission, AgentUpdate, AimAt, Area, Ask, Blocked, Budgets, Decision, Event, Fly, LimitReached, Limits, Look, Lost,
    MissionRequest, MissionStarted, Move, Option, Photo, Point, Question, Reply, Scan, Search, Seen, SeenFrom, Sighting, State,
    SupervisorState, TakeOff, UserReply, Verdict, View,
)

FENCE = [(-50.0, -50.0), (50.0, -50.0), (50.0, 50.0), (-50.0, 50.0)]
JPEG = b'\xff\xd8\xff\xd9'  # the start and end marks of a JPEG, and nothing between
PNG = b'\x89PNG\r\n\x1a\n'  # the same for a PNG


def inside(fence, north, east):
    """Whether a place is inside a polygon of (north, east) corners."""
    hit = False
    for (n1, e1), (n2, e2) in zip(fence, fence[1:] + fence[:1]):
        if (e1 > east) != (e2 > east) and north < (n2 - n1) * (east - e1) / (e2 - e1) + n1:
            hit = not hit
    return hit


class FakeSupervisor:
    """Trims the height and refuses what is out of bounds or within the stop distance of an obstacle."""

    def __init__(self, limits: Optional[Limits] = None, obstacles: tuple = ()):
        self.limits = limits or Limits(geofence=FENCE)
        self.obstacles = obstacles  # Points
        self.blocked = False

    async def allow(self, target: Point) -> Point:
        limits = self.limits
        if math.hypot(target.north, target.east) > limits.home_radius_m or not inside(limits.geofence, target.north, target.east):
            raise LimitReached('outside the geofence')
        up = min(max(target.up, limits.height_min_m), limits.height_max_m)
        trimmed = Point(north=target.north, east=target.east, up=up)
        self.blocked = any(apart(trimmed, o) < limits.obstacle_stop_m for o in self.obstacles)
        if self.blocked:
            raise Blocked('something is in the way')
        return trimmed

    async def state(self) -> SupervisorState:
        return SupervisorState(state='blocked' if self.blocked else 'clear', limits=self.limits, age_ms=0)


def apart(a: Point, b: Point) -> float:
    return math.dist((a.north, a.east, a.up), (b.north, b.east, b.up))


class FakeDroneService:
    """Is at once where it is told to go. Every flight goes through the supervisor and costs battery."""

    def __init__(self, supervisor: Optional[FakeSupervisor] = None, battery_percent: float = 100):
        self.supervisor = supervisor or FakeSupervisor()
        self.position = Point(north=0, east=0, up=5)
        self.heading = 0.0
        self.tilt = 0.0
        self.battery_percent = battery_percent
        self.flying = True
        self.photos = 0
        self.files = (JPEG, PNG)  # what every photo shows; a test puts its own pictures here

    async def take_off(self, command: TakeOff) -> None:
        if self.flying:
            raise Lost('the drone is already in the air')
        self.position = await self.supervisor.allow(self.position.model_copy(update={'up': command.up}))
        self.flying = True

    async def land(self) -> None:
        self._must_fly()
        self.position, self.flying = self.position.model_copy(update={'up': 0}), False

    def _must_fly(self):
        if not self.flying:
            raise Lost('the drone is not in the air')

    async def fly(self, command: Fly) -> None:
        self._must_fly()
        to = await self.supervisor.allow(command.point)
        self.battery_percent = max(0.0, self.battery_percent - apart(self.position, to) / 10)
        self.position = to
        if command.face:
            self.heading = math.degrees(math.atan2(command.face.east - to.east, command.face.north - to.north)) % 360

    async def move(self, command: Move) -> None:
        turn = math.radians(self.heading)
        await self.fly(Fly(point=Point(
            north=self.position.north + command.forward * math.cos(turn) - command.right * math.sin(turn),
            east=self.position.east + command.forward * math.sin(turn) + command.right * math.cos(turn),
            up=self.position.up + command.up)))

    async def aim(self, command: AimAt) -> None:
        self.heading = self.heading if command.heading is None else command.heading
        self.tilt = self.tilt if command.tilt is None else command.tilt

    async def look(self) -> Look:
        self.photos += 1
        return Look(photo_id=str(self.photos), taken_at=0, position=self.position, heading=self.heading, tilt=self.tilt,
                    width=1280, height=720, focal_px=1108.5)

    async def photo(self, photo_id: str) -> bytes:
        return self.files[0]

    async def depth(self, photo_id: str) -> bytes:
        return self.files[1]

    async def scan(self) -> Scan:
        """Open space all round."""
        turn = math.radians(self.heading) / 2
        return Scan(position=self.position, attitude=(math.cos(turn), 0, 0, math.sin(turn)), rows=7, columns=28, lowest=-30, row_step=10,
                    first=-135, column_step=10, ranges_cm=[0] * 196)

    async def state(self) -> State:
        return State(battery_percent=self.battery_percent, minutes_left=self.battery_percent * 0.15, flying=self.flying,
                     position=self.position, limits=self.supervisor.limits)


class FakeModel:
    """Gives recorded answers in order, and keeps what it was asked."""

    def __init__(self, decisions: tuple = (), sights: tuple = (), reports: tuple = (), choices: tuple = (), compares: tuple = ()):
        self.answers = {'decide': list(decisions), 'see': list(sights), 'write': list(reports), 'choose': list(choices), 'compare': list(compares)}
        self.asked: list = []

    def _next(self, call, question):
        self.asked.append((call, question))
        if not self.answers[call]:
            raise AssertionError(f'no recorded answer left for {call}: {question!r}')
        return self.answers[call].pop(0)

    async def decide(self, summary: str, attempt: int = 0) -> Decision:
        return self._next('decide', summary)

    async def see(self, image: bytes, question: str, schema: dict[str, Any]) -> Seen:
        return self._next('see', question)

    async def compare(self, wanted: str, seen: str) -> str:
        return self._next('compare', (wanted, seen))

    async def write(self, record: str) -> str:
        return self._next('write', record)

    async def choose(self, question: str, options: list, text: str) -> Union[int, str]:
        return self._next('choose', text)


class ProgramEnded(BaseException):
    """`checkpoint` or `done` was called. Not an Exception, so a program's `except` cannot catch it."""

    def __init__(self, event: Event):
        super().__init__(event.note)
        self.event = event


class FakeSkills:
    """The stand-in drone a program is rehearsed on: `things` is what there is to find, whatever is asked for."""

    def __init__(self, things: tuple = (), reply: Optional[Reply] = None, budgets: Optional[Budgets] = None):
        self.things = list(things)  # Points
        self.reply = reply or Reply()
        self.budgets = budgets or Budgets()
        self.position = Point(north=0, east=0, up=5)
        self.flying = True
        self.heading = 0.0
        self.tilt = 0.0
        self.calls: list = []
        self.seen: list = []
        self.ids: dict = {}  # (what it was looked for as, which of the things): its number

    def _called(self, name):
        self.calls.append(name)
        if len(self.calls) > self.budgets.skill_calls:
            raise LimitReached('too many skill calls')

    def take_off(self, height: float) -> None:
        self._called('take_off')
        if self.flying:
            raise Lost('the drone is already in the air')
        self.position, self.flying = self.position.model_copy(update={'up': height}), True

    def land(self) -> None:
        self._called('land')
        self.position, self.flying = self.position.model_copy(update={'up': 0}), False

    def go_to(self, point: Point, face: Optional[Point] = None) -> None:
        self._called('go_to')
        self.position = point

    def move(self, forward: float, right: float, up: float) -> None:
        self._called('move')
        p = self.position
        self.position = Point(north=p.north + forward, east=p.east + right, up=p.up + up)

    def aim(self, target) -> None:
        self._called('aim')

    def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None:
        self._called('view_from')
        self.position = around(target, distance, bearing, height)

    def look(self) -> Photo:
        self._called('look')
        return Photo(id=str(len(self.calls)), taken_at=0, position=self.position, heading=self.heading, tilt=self.tilt,
                     width=1280, height=720)

    def find(self, what: str, photo: Optional[Photo] = None) -> list[Sighting]:
        self._called('find')
        for i in range(len(self.things)):  # as in flight, no number is given twice: a man and a bench are two things
            if (what, i) not in self.ids:
                self.ids[what, i] = max([*self.ids.values(), *(s.id for s in self.seen)], default=0) + 1
        found = [Sighting(id=self.ids[what, i], label=what, confidence=0.9, north=t.north, east=t.east, up=t.up, size_m=1, top_m=t.up + 1,
                          photo=photo.id if photo else '0', seen_from=[SeenFrom(bearing=0, height=self.position.up)])
                 for i, t in enumerate(self.things)]
        self.seen += [s for s in found if (s.id, s.label) not in {(k.id, k.label) for k in self.seen}]
        return found

    def look_around(self, what: str, tilt: float = -15) -> list[Sighting]:
        self._called('look_around')
        return self.find(what)

    def search(self, what: str, until: str = 'all', views: Optional[list[View]] = None) -> Search:
        self._called('search')
        if until not in ('all', 'first', 'mine'):
            raise ValueError("until is 'all', 'first' or 'mine'")
        found = self.find(what)
        return Search(things=found[:1] if until != 'all' else found, stopped='early' if found and until != 'all' else 'finished', left=0)

    def judge(self, question: str, about: Union[Photo, Sighting]) -> Verdict:
        self._called('judge')
        return Verdict(answer='yes' if self.things else 'no', reason='rehearsal')

    def area(self, sighting: Union[Sighting, Area]) -> Area:
        self._called('area')
        if isinstance(sighting, Area):
            return sighting
        return Area(outline=[around(sighting, 5, bearing, 0) for bearing in (45, 135, 225, 315)])

    def rectangle(self, north_south: str, east_west: str) -> Area:
        self._called('rectangle')
        return Area(outline=[Point(north=n, east=e, up=0) for n, e in ((0, 0), (0, 10), (10, 10), (10, 0))])

    def sweep(self, area: Union[Area, Sighting], object_size: float, height: Optional[float] = None) -> list[View]:
        self._called('sweep')
        area = self.area(area)
        return [View(point=Point(north=p.north, east=p.east, up=5), aim=p) for p in area.outline]

    def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
        self._called('ring')
        middle = Point(north=target.north, east=target.east, up=target.up)
        return [View(point=around(target, distance, 360 * i / count, height), aim=middle)
                for height in heights for i in range(count)]

    def known(self, what: Optional[str] = None) -> list[Sighting]:
        self._called('known')
        return [s for s in self.seen if what is None or s.label == what]

    def distance(self, a: Union[Point, Sighting], b: Union[Point, Sighting]) -> float:
        self._called('distance')
        if isinstance(a, Sighting) and isinstance(b, Sighting) and a.id == b.id:
            raise ValueError('that is the same thing twice; measure between two different things, each one taken from its own list')
        return math.hypot(a.north - b.north, a.east - b.east)

    def state(self) -> State:
        self._called('state')
        return State(battery_percent=80, minutes_left=12, flying=self.flying, position=self.position, limits=Limits(geofence=FENCE))

    def tell_user(self, text: str) -> None:
        self._called('tell_user')

    def ask_user(self, question: str, options: list = [], wait_s: int = 120) -> Reply:
        self._called('ask_user')
        return self.reply

    def checkpoint(self, why: str):
        self._called('checkpoint')
        raise ProgramEnded(Event(at=0, kind='checkpoint', note=why))

    def done(self, answer: str, evidence=[], not_checked: list = []):
        self._called('done')
        raise ProgramEnded(Event(at=0, kind='done', note=answer))


def around(target: Sighting, distance: float, bearing: float, height: float) -> Point:
    turn = math.radians(bearing)
    return Point(north=target.north + distance * math.cos(turn), east=target.east + distance * math.sin(turn), up=height)


class FakeMissionManager:
    """Plays one mission: plans, flies, asks a question, and reports once it is answered."""

    def __init__(self, on_message: Callable[[Union[AgentUpdate, Ask]], None]):
        self.on_message = on_message
        self.mission: Optional[AgentMission] = None

    def _tell(self, state, **changes):
        self.mission = self.mission.model_copy(update={'state': state, **changes})
        self.on_message(AgentUpdate(data=self.mission, timestamp=0))

    async def start(self, request: MissionRequest) -> MissionStarted:
        number = self.mission.id + 1 if self.mission else 1
        self.mission = AgentMission(id=number, request=request.request, state='planning')
        self._tell('planning', description='Look around, then report.')
        self._tell('flying', events=[Event(at=0, kind='found', note='two of them')])
        self._tell('asking')
        self.on_message(Ask(timestamp=0, data=Question(
            id=number, question='Which one?', options=[Option(n=1, label='the left one'), Option(n=2, label='the right one')])))
        return MissionStarted(id=number)

    async def reply(self, reply: UserReply) -> None:
        self._tell('done', report=f'found\nYou chose {reply.text}.')

    async def stop(self, reason: str) -> None:
        self._tell('stopped', report=reason)
