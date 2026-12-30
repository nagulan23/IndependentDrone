"""Trying a program on a stand-in drone before anything flies: once where there is nothing to find, then one thing, then
three, and three with a user who picks the first or the last answer. The stand-in starts where the drone is, keeps the limits and plans views like the real skills.
"""
import re
from collections import Counter
import math

from contracts.agent import Area, Budgets, LimitReached, Limits, Lost, Photo, Point, ProgramResult, Reply, Search, Sighting, State, Verdict, View
from contracts.fakes import FakeSkills, inside

from . import views
from .views import MOST_VIEWS

THINGS = (Point(north=12, east=4, up=1.6), Point(north=18, east=-6, up=1.6), Point(north=9, east=-9, up=1.6))

SAME_LOOKS = 3  # finds of one thing with the same aim from one place


class Rehearsal(FakeSkills):

    def __init__(self, limits: Limits, things=(), start: State | None = None, answers: int | None = None,
                 known=()):
        super().__init__(things, budgets=Budgets(skill_calls=10 ** 6))  # the sandbox counts
        self.limits, self.answers = limits, answers
        self.position = start.position if start else Point(north=0, east=0, up=0)
        self.flying = bool(start and start.flying)
        self.has_landed = False
        self.seen = list(known)  # what the mission had found before this program
        self.asked_too_early = None  # what known() was asked for before anything was looked for
        self.asked_known = []  # the words known() was asked for while nothing of that name was found
        self.asked_at = []  # where the drone was at each question
        self.searched = []  # (what, from where, which way, tilt) of each find

    def _must_fly(self):
        if not self.flying and self.has_landed:
            raise Lost('the drone has already landed and cannot fly on. Come home and land in one place only: at the end, after ask_user(). '
                       'Take the earlier land() out, also where nothing was found')
        if not self.flying:
            raise Lost('the drone is on the ground; take_off(height) comes first. Add it as the first line and keep the rest and the ending as they are')

    def take_off(self, height: float) -> None:
        if self.flying:
            raise Lost('the drone is already in the air; take the line with take_off() out')
        super().take_off(height)
        self._fly(self.position)

    def land(self) -> None:
        super().land()
        self.has_landed = True

    def _fly(self, point):
        self._must_fly()
        limits = self.limits
        if math.hypot(point.north, point.east) > limits.home_radius_m or not inside(limits.geofence, point.north, point.east):
            raise LimitReached('that point is outside the area the drone may fly in')
        self.position = point.model_copy(update={'up': min(max(point.up, limits.height_min_m), limits.height_max_m)})

    def go_to(self, point: Point, face: Point | None = None) -> None:
        self._called('go_to')
        self._fly(point)
        if face:
            self.heading, self.tilt = views.aim_from(point, face, 0)

    def move(self, forward: float, right: float, up: float) -> None:
        self._called('move')
        turn, p = math.radians(self.heading), self.position
        self._fly(Point(north=p.north + forward * math.cos(turn) - right * math.sin(turn),
                        east=p.east + forward * math.sin(turn) + right * math.cos(turn), up=p.up + up))

    def aim(self, target) -> None:
        self._called('aim')
        self._must_fly()
        if isinstance(target, tuple):
            self.heading, self.tilt = target[0] % 360, target[1]
        elif hasattr(target, 'north'):
            self.heading, self.tilt = views.aim_from(self.position, target, 0)
        elif type(target).__name__ == 'Heading':
            self.heading = target.degrees
        else:
            self.tilt = target.degrees

    def view_from(self, target: Sighting, distance: float, bearing: float, height: float) -> None:
        self._called('view_from')
        self._fly(views.around(target, distance, bearing, height))
        self.heading, self.tilt = views.aim_from(self.position, Point(north=target.north, east=target.east, up=target.up), 0)

    def find(self, what: str, photo: Photo | None = None) -> list[Sighting]:
        self._must_fly()
        at = photo or self
        self.searched.append((what, at.position, at.heading, at.tilt))
        return super().find(what, photo)

    def known(self, what: str | None = None) -> list[Sighting]:
        if not self.searched and not any(what in (None, s.label) for s in self.seen):
            self.asked_too_early = self.asked_too_early or what or ''
        if what and not any(what == s.label for s in self.seen):
            self.asked_known.append(what)
        return super().known(what)

    def look_around(self, what: str, tilt: float = -15) -> list[Sighting]:
        self._called('look_around')
        found = []
        for heading in range(0, 360, 45):
            self.aim((heading, tilt))
            found = self.find(what)
        return found

    def search(self, what: str, until: str = 'all', views: list | None = None) -> Search:
        self._called('search')
        if until not in ('all', 'first', 'mine'):
            raise ValueError("until is 'all', 'first' or 'mine'")
        if views is not None and not views:
            raise ValueError('views is empty')
        found = []
        if views:
            for view in views:
                self.go_to(view.point, view.aim)
                found = self.find(what)
        else:
            found = self.look_around(what)
        return Search(things=found[:1] if until != 'all' else found, stopped='early' if found and until != 'all' else 'finished', left=0)

    def judge(self, question: str, about: Photo | Sighting) -> Verdict:
        views.yes_or_no(question)
        return super().judge(question, about)

    def rectangle(self, north_south: str, east_west: str) -> Area:
        self._called('rectangle')
        return views.rectangle(north_south, east_west)

    def sweep(self, area: Area | Sighting, object_size: float, height: float | None = None) -> list[View]:
        self._called('sweep')
        return views.sweep(self.area(area), object_size, self.limits, height)

    def ring(self, target: Sighting, distance: float, heights: list[float], count: int) -> list[View]:
        self._called('ring')
        return views.ring(target, distance, heights, count)

    def state(self) -> State:
        self._called('state')
        return State(battery_percent=80, minutes_left=12, flying=self.flying, position=self.position, limits=self.limits)

    def ask_user(self, question: str, options: list = [], wait_s: int = 120) -> Reply:
        self._called('ask_user')
        self.asked_at.append(self.position)
        if self.answers is None:
            return Reply()
        return Reply(text='1', choice=options[self.answers]) if options else Reply(text='yes')


# How many things there are, and which option the user picks; None is no answer.
CASES = {'there is nothing to find': (0, None), 'there is one thing to find': (1, None), 'there are three things to find': (3, None),
         'there are three and the user picks the first answer': (3, 0), 'there are three and the user picks the last answer': (3, -1)}


async def rehearse(sandbox, program: str, limits: Limits, start: State | None = None, known=()) -> list[tuple[str, Rehearsal, ProgramResult]]:
    """Each case with the stand-in as the program left it and how the program ended."""
    out = []
    for case, (count, answers) in CASES.items():
        drone = Rehearsal(limits, THINGS[:count], start, answers, known)
        out.append((case, drone, await sandbox.run(program, drone)))
    return out


STAYS_UP = 'it comes to done() without land() and is left in the air'
NO_VALUE = re.compile(r"NameError: name '(\w+)' is not defined")


def problems(rehearsals) -> list[str]:
    """What went wrong, each thing once, for the model to put right."""
    found = {}
    looked_for = {what for _, drone, _ in rehearsals for what, *_ in drone.searched}
    for case, drone, result in rehearsals:
        looks = Counter((what, at.north, at.east, at.up, heading, tilt) for what, at, heading, tilt in drone.searched)
        if looks and max(looks.values()) > SAME_LOOKS:
            found.setdefault(f'find("{max(looks, key=looks.get)[0]}") is called {max(looks.values())} times without flying or '
                             'aiming in between, so every photo shows the same' + (
                                 '; in the loop over the views, call go_to(view.point, view.aim) before find()'
                                 if any(call.skill in ('sweep', 'ring') for call in result.calls) else ''), case)
        if drone.asked_too_early is not None and not drone.searched:
            found.setdefault(f'known("{drone.asked_too_early}") is always empty before a find(): look for it first, with '
                             f'`look_around("{drone.asked_too_early}")`, and call known() after it', case)
        elif other := next((what for what in drone.asked_known if what not in looked_for), None):
            found.setdefault(f'known("{other}") is always empty, because find() never looked for "{other}"; use the same words in both: '
                             + ' or '.join(f'known("{what}")' for what in sorted(looked_for)), case)
        if len(drone.searched) > MOST_VIEWS:
            found.setdefault(f'it takes {len(drone.searched)} photos; {MOST_VIEWS} is the most for a mission', case)
        if not (result.event.kind == 'done' or (result.event.kind == 'checkpoint' and result.calls
                                                and result.calls[-1].skill == 'checkpoint')):
            found.setdefault(NO_VALUE.sub(r'\1 never got a value on this path; give it one at the top, before the first if or for: `\1 = []`, '
                                          'or a sentence if it is the answer', result.event.note), case)
    ends = {case: drone.flying for case, drone, result in rehearsals if result.event.kind == 'done'}
    lands = next((case for case, flying in ends.items() if not flying and CASES[case][1] is None), None)
    told = next((case for case, flying in ends.items() if not flying and CASES[case][1] is not None), None)
    nothing = next(iter(CASES))
    if lands and ends.get(nothing):
        asks = any(drone.asked_at for _, drone, _ in rehearsals)
        found.setdefault(f'{STAYS_UP}, but when {lands} it lands; ' + ('put ask_user() and coming home after the if and else, not inside, so that they '
                         'happen every time' if asks else 'put land() on '
                         'the line right before done(), not inside an if or else, or leave land() out if the user asked to stay up'), nothing)
    if told and not lands and any(ends.get(case) for case in CASES if CASES[case][1] is None):
        found.setdefault('nobody may answer ask_user(), and then the drone hovers until the battery is low; come home and land '
                         'unless the user picked to stay', 'nobody answers')
    return [f'when {case}: {note}' for note, case in found.items()]
