"""The mission manager (docs/ARCHITECTURE_AND_SETUP.md 5.4, 5.5 and 5.9): from a request to a report. It has programs written
and flown one after the other, asks the user, plans again when something happens, counts the budgets and keeps the record.
It flies nothing itself, except home when a mission fails in the air.
"""
import asyncio
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path
import time

from contracts.agent import (
    AgentMission, AgentUpdate, Ask, Budgets, Event, Findings, LimitReached, Lost, MissionReport, MissionRequest, MissionStarted,
    Option, Photo, Picture, Point, ProgramRun, Question, Reply, Sighting, SkillError, UserReply, View,
)

from .answers import picked
from .records import Records
from .report import described, placed, without_minus, worded
from .runtime import LONGEST_WAIT_S, Runtime
from .sandbox import Sandbox
from .writing import first_summary, next_summary, where, write_program

log = logging.getLogger('mission')
LOW_MINUTES = 2.0       # before the supervisor flies home: about 10 points of battery
CONTACT_S = .5          # the drone hovers after 1.5 s without a sign of life, and goes home after 5 s
SAME_PLACE_M = 1.0      # a photo taken this close to a planned view counts as that view
MOST_PICTURES = 12
HOME_HEIGHT_M = 6.0
WHY = {
    'blocked': 'the last program ended because something is in the way: {}. Go another way, higher or round another side, or do '
               'without that place and say so in done().',
    'battery_low': 'the battery is low. Finish with what is known: come home, land, then done().',
    'checkpoint': 'the last program ended so that a new one is planned: {}. If the same search was tried already, end with done() and say so.',
}
OTHERWISE = 'the last program ended early: {}. Do it another way.'


class Busy(Exception):
    pass


def now_ms():
    return int(time.time() * 1000)


class MissionSkills(Runtime):
    """The skills of one mission: they count its budgets, keep its pictures and tell the manager what goes on."""

    def __init__(self, manager: 'MissionManager', before: 'MissionSkills | None' = None):
        super().__init__(manager.drone, manager.model)
        self.manager, self.budgets = manager, manager.budgets
        self.photos = self.questions = 0
        self.flew = self.looked = False
        self.used_up = None   # the budget that ended the mission
        self.views = []       # planned by sweep(), each with whether a photo was taken there
        self.verdict = None
        self.wanted = set()   # the descriptions this command looked for or used
        self.photos_before = self.events_before = 0  # those of earlier commands of this mission, left out of the record
        if before:  # the same flight goes on: what was found stays known, with the pictures that show it best
            self.sightings, self.pilot = before.sightings, before.pilot
            for photo in {self.sightings.best(id)['photo'] for id in self.sightings.things}:
                self.looks[photo], self.pictures[photo], self.depths[photo] = before.looks[photo], before.pictures[photo], before.depths[photo]

    def new_command(self):
        self.looked, self.views, self.verdict, self.wanted = False, [], None, set()
        self.photos_before, self.events_before = self.photos, len(self.manager.mission.events)

    async def known(self, what: str | None = None) -> list[Sighting]:
        found = await super().known(what)
        self.wanted |= {s.label for s in found} if what is None else {what}
        return found

    async def take_off(self, height: float) -> None:
        self.flew = True
        self.manager.doing('Taking off')
        await super().take_off(height)

    async def land(self) -> None:
        self.manager.doing('Landing')
        await super().land()

    async def go_to(self, point: Point, face: Point | None = None) -> None:
        self.flew = True
        self.manager.doing(f'Flying to {placed(point.north, point.east)}, {point.up:.0f} m up')
        await super().go_to(point, face)

    async def move(self, forward: float, right: float, up: float) -> None:
        self.flew = True
        await super().move(forward, right, up)

    async def look(self) -> Photo:
        if self.photos >= self.budgets.photos:
            self.used_up = f'all {self.budgets.photos} photos of a mission are taken'
            raise LimitReached(self.used_up)
        self.photos += 1
        self.looked = True
        photo = await super().look()
        self.manager.keep(photo.id, self.pictures[photo.id])
        at = (await self.drone.state()).position
        for view in self.views:
            if abs(view[0].north - at.north) < SAME_PLACE_M and abs(view[0].east - at.east) < SAME_PLACE_M:
                view[1] = True
        return photo

    async def find(self, what: str, photo: Photo | None = None) -> list[Sighting]:
        self.manager.doing(f'Looking for "{what}", photo {self.photos + (photo is None)}')
        before = set(self.sightings.things)
        self.wanted.add(what)
        found = await super().find(what, photo)
        for s in found:
            if s.id not in before:
                self.manager.note('found', f'{s.label}, {where(s)}')
        return found

    async def judge(self, question, about):
        self.manager.doing(f'Looking closely: {question}')
        self.looked, self.verdict = True, None
        self.verdict = await super().judge(question, about)
        return self.verdict

    async def sweep(self, area, object_size: float, height: float | None = None) -> list[View]:
        views = await super().sweep(area, object_size, height)
        self.views += [[v.point, False] for v in views]
        return views

    def tell_user(self, text: str) -> None:
        self.manager.note('told', without_minus(text))

    async def ask_user(self, question: str, options: list[Sighting | str] = [], wait_s: int = LONGEST_WAIT_S) -> Reply:
        if self.questions >= self.budgets.questions:
            self.manager.note('limit_used', f'the drone has asked {self.questions} questions and decides this alone: {question}')
            return Reply()
        self.questions += 1
        return await self.manager.ask(without_minus(question), options, wait_s)


class MissionManager:
    """`on_message` gets each AgentUpdate and Ask. `come_home` flies home when the drone service cannot. `home` gives latitude
    and longitude of the start, or None."""

    def __init__(self, drone, model, on_message: Callable, folder: Path, *, budgets: Budgets | None = None,
                 come_home: Callable[[], Awaitable] | None = None, home: Callable = lambda: None,
                 longest_wait_s: float = LONGEST_WAIT_S, contact_s: float = CONTACT_S):
        self.drone, self.model, self.on_message, self.records = drone, model, on_message, Records(folder)
        self.budgets, self.come_home, self.home = budgets or Budgets(), come_home, home
        self.longest_wait_s, self.contact_s = longest_wait_s, contact_s
        self.mission: AgentMission | None = None
        self.skills: MissionSkills | None = None
        self.state = None          # the drone's, twice a second
        self.answers = None        # a queue while a question is open
        self.message = None        # what the user said when nothing was asked
        self._question = None      # (Question, when it ends)
        self._landed = True        # since the last mission
        self._told_low = False
        self._task = self._contact = None

    # What the gateway calls -------------------------------------------------------------------
    @property
    def busy(self):
        return bool(self.mission and not self.mission.ended_at)

    async def start(self, request: MissionRequest) -> MissionStarted:
        if self.busy:
            raise Busy('The drone is busy with another task. Stop it first.')
        before = None if self._landed or not self.mission else self.mission.request
        self.mission = AgentMission(id=self.records.next_id(), request=request.request, state='planning', started_at=now_ms())
        self.message, self._told_low, self._landed = None, False, False
        self.records.write(self.mission.id, 'request.txt', request.request)
        if not self._contact or self._contact.done():
            self._contact = asyncio.create_task(self._keep_in_touch())
        self._task = asyncio.create_task(self._run(before))
        self._show()
        return MissionStarted(id=self.mission.id)

    async def reply(self, reply: UserReply) -> None:
        """An answer to the open question, or something new that the user wants."""
        if not self.busy or reply.id != self.mission.id or self.mission.state == 'reporting':
            raise ValueError('that task is over; send it as a new one')
        if self.answers:
            self.answers.put_nowait(reply.text)
        else:
            self.message = reply.text

    def answers_question(self, text: str) -> bool:
        """Whether the words name an option of the open question outright."""
        return bool(self.answers and self._question and picked(text, [o.label for o in self._question[0].options]))

    async def stop(self, reason: str) -> None:
        """Ends the mission at once, without the model. The drone is the caller's from here."""
        if not self.busy:
            return
        self._task.cancel()
        self.answers = self._question = None
        self._close('stopped', f'could not tell\n{reason}.{self._found_so_far()}\n{self._facts()}', self._pictures(self.skills.sightings.known() if self.skills else []))

    async def close(self):
        for task in (self._task, self._contact):
            if task:
                task.cancel()
        await asyncio.gather(*(t for t in (self._task, self._contact) if t), return_exceptions=True)

    def current(self) -> list:
        """What a page that has just connected needs."""
        if not self.mission:
            return []
        out = [AgentUpdate(data=self.mission.model_copy(deep=True), timestamp=now_ms())]
        if self._question:
            question, until = self._question
            out.append(Ask(data=question.model_copy(update={'wait_s': max(0, round(until - time.monotonic()))}), timestamp=now_ms()))
        return out

    def photo(self, name: str) -> bytes | None:
        return self.records.photo(name)

    def report(self, id: int) -> MissionReport | None:
        return self.records.report(id)

    # What the user sees -----------------------------------------------------------------------
    def _show(self, state=None, **changes):
        if self.mission.ended_at:
            return
        self.mission = self.mission.model_copy(update={**({'state': state} if state else {}), **changes})
        self.on_message(AgentUpdate(data=self.mission.model_copy(deep=True), timestamp=now_ms()))

    def doing(self, what: str):
        self._show(doing=what)

    def note(self, kind: str, words: str):
        self._log(Event(at=now_ms(), kind=kind, note=words))

    def _log(self, event: Event):
        if self.mission.ended_at:
            return
        self.records.event(self.mission.id, event)
        self._show(events=[*self.mission.events, event])

    def keep(self, name: str, picture: bytes) -> str:
        return self.records.keep_photo(self.mission.id, name, picture)

    async def ask(self, question: str, options: list, wait_s: float) -> Reply:
        """Hover, ask, wait. Words that fit no option are asked about once more; a new command ends the program."""
        labels = [f'{o.label}, {where(o)}' if isinstance(o, Sighting) else o for o in options]
        shown = [Option(n=n, label=label, image=self.keep(f's{o.id}', self.skills._close_up(o)) if isinstance(o, Sighting) else None)
                 for n, (o, label) in enumerate(zip(options, labels), 1)]
        wait_s = min(wait_s, self.longest_wait_s)
        until, self.answers = time.monotonic() + wait_s, asyncio.Queue()
        self.note('asked', question)

        def put(words):
            self._question = Question(id=self.mission.id, question=words, options=shown, wait_s=max(0, round(until - time.monotonic()))), until
            self._show('asking', doing='Waiting for your answer')
            self.on_message(Ask(data=self._question[0], timestamp=now_ms()))
        try:
            put(question)
            for more in (True, False):
                text = await self._answer(until)
                if text is None:
                    self.note('answered', 'Nobody answered, so the drone goes on alone')
                    return Reply()
                self.note('answered', text)
                if not options:
                    return Reply(text=text)
                n = picked(text, labels) or await self.model.choose(question, labels, text)
                if isinstance(n, int):
                    return Reply(text=text, choice=options[n - 1])
                if n == 'new':
                    self.message = text
                    break
                if more:
                    put(f'I did not understand "{text}". {question}')
            return Reply(text=text)
        finally:
            self.answers = self._question = None
            if self.busy:
                self._show('flying', doing='')

    async def _answer(self, until):
        while (left := until - time.monotonic()) > 0 and not self._low():
            try:
                return await asyncio.wait_for(self.answers.get(), min(left, .5))
            except TimeoutError:
                pass
        return None

    # The mission ------------------------------------------------------------------------------
    async def _keep_in_touch(self):
        """The drone goes home when it does not hear from the Mac, so this goes on for as long as it is in the air, also
        between two missions."""
        while True:
            try:
                self.state = await self.drone.state()
                if not self.busy and not self.state.flying:
                    self._landed = True
                    return
            except (SkillError, ValueError):
                if not self.busy and self._landed:
                    return
            await asyncio.sleep(self.contact_s)

    def _low(self, minutes=LOW_MINUTES):
        return bool(self.state and self.state.flying and self.state.minutes_left <= minutes)

    def _pause(self) -> Event | None:
        """Asked before every skill call: whether the program must end here."""
        if self.message:
            return Event(at=now_ms(), kind='user_message', note=self.message)
        if self._low(0):
            return Event(at=now_ms(), kind='battery_return', note='the battery or the flight time is used up, so the drone flies home by itself')
        if self._low() and not self._told_low:
            self._told_low = True
            return Event(at=now_ms(), kind='battery_low', note=f'about {self.state.minutes_left:.0f} minutes of flight are left')
        return None

    async def _run(self, before):
        try:
            await self._fly([before] if before else [])
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception('mission %s', self.mission.id)
            await self._fail(str(error) or type(error).__name__)

    async def _fly(self, before):
        self.state = await self.drone.state()
        skills = self.skills = MissionSkills(self, self.skills if before and self.state.flying else None)
        said, flown, last = [], [], ''
        async with Sandbox(self.budgets) as sandbox:
            while True:
                if self.message:
                    before.append(self.mission.request)
                    self._show(request=self.message)
                    self.message, last, said, flown = None, '', [], []
                    skills.new_command()
                if len(self.mission.programs) >= self.budgets.programs:
                    self.note('limit_used', f'all {self.budgets.programs} programs of a mission are used up')
                    return await self._fail('I tried as many plans as I may, and none came to an answer')
                state = self.state = await self.drone.state()
                if self._low(0):
                    return await self._fail('the battery or the flight time is used up, so the drone flies home by itself', home=False)
                known, request = skills.sightings.known(), self.mission.request
                if known or said:
                    left = self.budgets
                    summary = next_summary(
                        request, state, known=known, before=before, programs=said, last=last, home=self.home(),
                        left=f'{left.programs - len(self.mission.programs)} programs, {left.photos - skills.photos} photos, {left.questions - skills.questions} questions')
                else:
                    summary = first_summary(request, state, self.home())
                again = bool(self.mission.programs)
                written = await write_program(self.model, sandbox, summary, state, known=known, flown=flown, on_step=lambda step: self._show(
                    'redeciding' if again and step == 'planning' else step, doing=''))
                if self.message:
                    continue
                if not written.decision:
                    log.warning('no program was fit to fly: %s', [wrong for _, wrong in written.tries])
                    return await self._fail('I could not work out a plan that is safe to fly')
                last = await self._fly_one(sandbox, written.decision, said)
                if last is None:
                    return
                flown.append(written.decision.program)

    async def _fly_one(self, sandbox, decision, said) -> str | None:
        """Fly one program. Gives why the next one is needed, or None when the mission is over."""
        skills, n = self.skills, len(self.mission.programs) + 1
        self.records.write(self.mission.id, f'plan_{n}.py', decision.program)
        self._show('flying', description=decision.description, programs=[*self.mission.programs, ProgramRun(n=n, state='running')])
        result = await sandbox.run(decision.program, skills, self._pause)
        event = result.event
        if event.kind != 'done':
            self.state = await self.drone.state()
            if skills.used_up:
                event = Event(at=now_ms(), kind='limit_used', note=skills.used_up)
            elif self._low(0):
                event = Event(at=now_ms(), kind='battery_return', note='the battery or the flight time is used up, so the drone flies home by itself')
        ended = {'done': 'done', 'checkpoint': 'done', 'user_message': 'stopped'}.get(event.kind, 'failed')
        self._show(programs=[*self.mission.programs[:-1], ProgramRun(n=n, state=ended)], doing='')
        if event.kind == 'done' and skills.looked and not result.findings.evidence:
            self.note('not_found', event.note)
        self._log(event)
        said.append(f'{decision.description.splitlines()[0][:160] if decision.description else "(no words)"} It ended: {event.kind}, {event.note[:120]}')
        if event.kind == 'done':
            await self._finish(result.findings)
        elif event.kind == 'battery_return':
            await self._fail(event.note, home=False)
        elif event.kind == 'limit_used':
            await self._fail(event.note)
        else:
            return '' if event.kind == 'user_message' else WHY.get(event.kind, OTHERWISE).format(event.note)

    # How it ends ------------------------------------------------------------------------------
    async def _finish(self, findings: Findings):
        skills = self.skills
        findings = findings.model_copy(update={'answer': without_minus(findings.answer)})
        self._show('reporting', doing='Writing the report')
        record = self._record(findings)
        self.records.write(self.mission.id, 'record.txt', record)
        found = [e for e in findings.evidence if isinstance(e, Sighting)]
        if not skills.looked and not found:  # nothing was asked that a report has to answer
            answer, words = 'done' if skills.flew or self.state.flying else 'not done', findings.answer
        else:
            verdict = skills.verdict and {'yes': 'yes', 'no': 'no'}.get(skills.verdict.answer, 'could not tell')
            answer, words = await worded(self.model, record, bool(findings.evidence), (
                verdict or ('found' if findings.evidence else 'not found'), findings.answer))
        self._close('done', f'{answer}\n{words}\n{self._facts()}', self._pictures(findings.evidence))

    async def _fail(self, reason: str, home=True):
        """Ends a mission without an answer. A drone that this mission sent into the air comes home; one that was waiting
        there before it stays, as the user chose."""
        skills = self.skills
        if home and skills and skills.flew:
            await self._bring_home()
        reason = reason[:1].upper() + reason[1:]
        self._close('failed', f'could not tell\n{reason}.{self._found_so_far()}\n{self._facts()}', self._pictures(skills.sightings.known() if skills else []))

    async def _bring_home(self):
        try:
            state = await self.drone.state()
            if not state.flying:
                return
            self.doing('Coming home')
            await Runtime.go_to(self.skills, Point(north=0, east=0, up=max(HOME_HEIGHT_M, state.position.up)))
            await self.drone.land()
        except (SkillError, ValueError) as error:
            log.warning('could not come home through the drone service: %s', error)
            if self.come_home:
                try:
                    await self.come_home()
                except Exception as problem:
                    self.note('error', f'the drone could not be brought home: {problem}')

    def _close(self, state, report, pictures):
        if self.mission.ended_at:
            return
        programs = [p.model_copy(update={'state': 'stopped'}) if p.state == 'running' else p for p in self.mission.programs]
        ended = self.mission.model_copy(update={
            'state': state, 'doing': '', 'programs': programs, 'report': report.strip(), 'pictures': pictures, 'ended_at': now_ms()})
        self.records.end(ended)
        self.mission = ended
        self.on_message(AgentUpdate(data=ended.model_copy(deep=True), timestamp=now_ms()))

    def _pictures(self, evidence) -> list[Picture]:
        out = []
        for e in evidence[:MOST_PICTURES]:
            if isinstance(e, Photo):
                if e.id in self.skills.pictures:
                    out.append(Picture(label=described(e), image=self.keep(e.id, self.skills.pictures[e.id])))
            elif e.id in self.skills.sightings.things:
                out.append(Picture(label=f'{e.label}, {where(e)}', image=self.keep(f's{e.id}', self.skills._close_up(e))))
        return out

    def _found_so_far(self):
        known = self.skills.sightings.known() if self.skills else []
        return ' Found until then: ' + '; '.join(f'{s.label}, {where(s)}' for s in known[:MOST_PICTURES]) + '.' if known else ''

    def _seen_share(self):
        views = self.skills.views if self.skills else []
        return f'{sum(done for _, done in views)} of {len(views)} places of the searched area seen' if views else ''

    def _facts(self):
        """The line that code adds to every report."""
        parts = [f'{max(1, round((now_ms() - self.mission.started_at) / 60000))} min']
        if self.state:
            parts.append(f'battery {self.state.battery_percent:.0f}%')
        if self.skills:
            parts += [f'{self.skills.photos} photos', self._seen_share()]
        return ', '.join(p for p in parts if p)

    def _record(self, findings: Findings) -> str:
        skills = self.skills
        shown = {e.label for e in findings.evidence if isinstance(e, Sighting)}
        known = [s for s in skills.sightings.known() if s.label in skills.wanted | shown]
        lines = [f'Request: {self.mission.request}', f'Answer of the program: {findings.answer}']
        for label in dict.fromkeys(s.label for s in known):
            things = [s for s in known if s.label == label]
            lines += [f'Found, "{label}": {len(things)}', *(f'- {described(s)}' for s in things)]
        if not known:
            lines.append('Found: nothing')
        if findings.evidence:
            lines += ['The answer is shown by:', *(f'- {described(e)}' for e in findings.evidence)]
        if findings.not_checked:
            lines.append('Not checked: ' + '; '.join(
                n if isinstance(n, str) else f'the view from {placed(n.point.north, n.point.east)}' for n in findings.not_checked))
        for event in self.mission.events[skills.events_before:]:
            if event.kind in ('asked', 'answered', 'blocked', 'told'):
                lines.append({'asked': 'Asked the user', 'answered': 'The user answered', 'blocked': 'Blocked', 'told': 'Told the user'}[event.kind] + f': {event.note}')
        lines.append(', '.join(p for p in (f'{skills.photos - skills.photos_before} photos taken', self._seen_share()) if p))
        return '\n'.join(lines)
