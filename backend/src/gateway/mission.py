"""One flying job at a time, watched by the dashboard and interruptible by the operator.

A mission is a list of steps (from a typed command, or one button) run in a task of its own. When
the operator presses Stop, Land or Return that task is cancelled: its code gets no further than the
`await` it is waiting at, so the mission cannot send the drone anything more.
"""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any

from contracts.gateway import Mission, MissionSnapshot, Search, Step


class Busy(Exception):
    pass


class Interrupted(Exception):
    pass


@dataclass
class Tools:
    """What a step works with."""
    drone: Any
    companion: Any
    on_progress: Callable[[dict], None]
    service: Any = None    # the drone service, which flies round things; None leaves candidates as the sweep saw them
    candidates: tuple = ()  # those of the last search


def now_ms():
    return int(time.time() * 1000)


class MissionControl:
    """Calls `on_change` with a snapshot whenever something the dashboard shows has changed."""

    def __init__(self, drone, companion, on_change=lambda snapshot: None, service=None):
        self.drone = drone
        self.service = service
        self.companion = companion
        self.on_change = on_change
        self.current = None
        self.search = None  # the last search and its candidates; kept when other missions follow
        self._next_id = 1
        self._work = None
        self._stop_reason = None

    @property
    def busy(self):
        return self._work is not None

    def snapshot(self):
        return MissionSnapshot(mission=self.current, search=self.search)

    def _changed(self):
        self.on_change(self.snapshot())

    async def run(self, prompt, plan, execute):
        """Run one mission. `await plan()` gives the steps ([{tool, args}]); `await execute(step, tools)`
        runs one. Returns (steps, results); raises the first error. Refuses to start while another runs."""
        if self.busy:
            raise Busy('The drone is busy with another task. Stop it first.')
        mission = Mission(id=self._next_id, prompt=prompt, startedAt=now_ms())
        self._next_id += 1
        self.current = mission
        self._stop_reason = None
        self._work = asyncio.create_task(self._fly(mission, plan, execute))
        self._changed()
        try:
            answer = await self._work
            mission.state = 'done'
            return answer
        except (Exception, asyncio.CancelledError) as error:
            # Whatever a step raised after an interruption, the interruption is the reason.
            stopped = self._stop_reason is not None or isinstance(error, asyncio.CancelledError)
            mission.state = 'stopped' if stopped else 'failed'
            mission.error = (self._stop_reason or 'The backend is stopping') if stopped else str(error)
            for step in mission.steps:
                if step.state == 'running':
                    step.state = mission.state
            if self.search and self.search.missionId == mission.id:
                self.search.state = mission.state
            if self._stop_reason is not None:
                raise Interrupted(self._stop_reason) from None
            raise
        finally:
            mission.endedAt = now_ms()
            self._work = None
            self._changed()

    async def _fly(self, mission, plan, execute):
        planned = await plan()
        mission.steps = [Step(tool=s['tool'], args=s.get('args') or {}) for s in planned]
        mission.state = 'running'
        results = []
        for step in mission.steps:
            step.state = 'running'
            self._changed()
            tools = Tools(self.drone, self.companion, lambda progress, step=step: self._progress(mission, step, progress),
                          self.service, tuple(self.search.candidates) if self.search else ())
            step.result = await execute(step, tools)
            step.state = 'done'
            results.append(step.result)
            if step.tool == 'searchArea':
                self._keep_search(mission, step.result)
        return planned, results

    def _progress(self, mission, step, progress):
        if mission is not self.current or mission.endedAt:
            return
        step.progress = progress
        if step.tool == 'searchArea':
            self.search = Search(
                missionId=mission.id, startedAt=mission.startedAt, target=step.args.get('target') or step.args.get('colour'),
                state=progress['phase'], candidates=progress.get('candidates') or [])
        self._changed()

    def _keep_search(self, mission, result):
        self.search = Search(
            missionId=mission.id, startedAt=mission.startedAt, target=result.get('target') or result.get('colour'),
            state=result['status'], candidates=result['candidates'])

    async def take_over(self, reason, command, settle=0.2):
        """The operator takes over: end the mission and fly `command` (land, hold, return) instead.

        The command goes out at once. A sweep is flown by the drone itself, which would send its next
        waypoint over ours, so it is ended as well and the command is then repeated.
        """
        if self._work and self._work.cancel() and self._stop_reason is None:
            self._stop_reason = reason
        first, was_sweeping = await asyncio.gather(command(), self.companion.end_sweep(), return_exceptions=True)
        if was_sweeping is True:
            await asyncio.sleep(settle)
            return await command()
        if isinstance(first, BaseException):
            raise first
        return first
