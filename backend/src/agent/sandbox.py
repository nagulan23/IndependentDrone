"""Runs a program that a model wrote (docs/ARCHITECTURE_AND_SETUP.md 5.4). The program is run by Monty, a Python
interpreter in a process of its own with no files, network or imports from this Mac. It stops at every skill call; the
call is checked and done here, and its answer handed back.
"""
import asyncio
import base64
from collections.abc import Callable
import inspect
import json
import logging
import re
import time

from contracts.agent import Blocked, Budgets, Call, Event, Findings, Lost, ProgramResult, SkillError, TooDark
from pydantic import TypeAdapter, ValidationError
from pydantic_monty import (
    AsyncFunctionSnapshot, AsyncMonty, AsyncNameLookupSnapshot, MontyComplete, MontyError, MontyRuntimeError,
    MontySyntaxError, MontyTypingError,
)

from .skill_api import arguments, ERRORS, packed, PRELUDE, SKILLS, STUBS, TYPES

CHECK_S = .2  # computing before the first skill call, while only the types are checked
log = logging.getLogger('sandbox')
NAMES = {name: error for error, name in ERRORS.items()}
GIVEN = {*SKILLS, *(t.__name__ for t in TYPES), *(e.__name__ for e in ERRORS)}
AS_JSON = TypeAdapter(dict)


def ignored(*printed):
    pass


def now():
    return round(time.time() * 1000)


def in_our_words(line):
    """A line of a sandbox error, with the names a program uses for our errors."""
    kind, _, reason = line.partition(': ')
    return f'{NAMES[kind].__name__}: {reason}' if kind in NAMES else line


class Sandbox:
    """`async with Sandbox() as sandbox`. A program gets the budgets for computing, memory and skill calls."""

    def __init__(self, budgets: Budgets | None = None):
        self.budgets = budgets or Budgets()
        self.pool = AsyncMonty()

    async def __aenter__(self):
        await self.pool.__aenter__()
        return self

    async def __aexit__(self, *error):
        return await self.pool.__aexit__(*error)

    def _session(self, seconds, **options):
        limits = {'max_feed_duration_secs': seconds, 'max_memory': self.budgets.program_memory_mb * 2 ** 20}
        return self.pool.checkout(limits=limits, os_policy={'sleep': 'call_host'}, **options)  # sleeping is no skill

    async def check(self, program: str) -> list[str]:
        """What is wrong with a program before it is run: syntax, names, types. Empty when nothing is."""
        lines = program.splitlines()
        if copied := sorted(set(re.findall(r'^(?:class|def)\s+(\w+)', program, re.M)) & GIVEN):
            return [f'{", ".join(copied)}: already there, do not define it; write only the program itself']
        async with self._session(CHECK_S, type_check=True, type_check_stubs=STUBS, type_check_format='concise') as session:
            try:
                await session.feed_start(program)  # goes no farther than the first skill call
            except MontyTypingError as error:
                found = re.findall(r'^\S+?:(\d+):\d+: error\[\S+?\] (.*)$', error.display(), re.M)
                problems = {}
                for n, what in found:  # one for each line is enough
                    problems.setdefault(n, f'line {n}, `{"".join(lines[int(n) - 1:int(n)]).strip()}`: {advised(what, lines[int(n) - 1:int(n)])}')  # it can name the line after the last
                shown = error.display().strip()
                if problems:
                    return list(problems.values())
                # Warnings, such as a name that the checker takes for None, do not stop a program that can run.
                return [] if all('warning[' in line for line in shown.splitlines() if line.strip()) else [shown]
            except MontySyntaxError as error:
                return [error.display().strip()]
            except MontyError:
                pass  # a rehearsal shows what goes wrong while it runs
        return []

    async def run(self, program: str, skills, pause: Callable[[], Event | None] = lambda: None) -> ProgramResult:
        """Run a program to its end. `skills` is a contracts.agent.Skills, with plain or async functions.

        `pause` is asked before every skill call; when it gives an event, the program is saved as it is and comes back
        with that event, and `resume` goes on with the call that was due.
        """
        async with self._session(self.budgets.program_compute_s) as session:
            await session.feed_run(PRELUDE)
            return await self._drive(session.feed_start(program, print_callback=ignored), [], skills, pause)

    async def resume(self, saved: str, skills, pause: Callable[[], Event | None] = lambda: None) -> ProgramResult:
        """Go on with a paused program, with what it had used of its limits. Only for what `run` itself saved."""
        state = json.loads(saved)
        async with self._session(self.budgets.program_compute_s) as session:
            calls = [Call.model_validate(c) for c in state['calls']]
            paused = session.load_snapshot(base64.b64decode(state['program']), print_callback=ignored)
            return await self._drive(paused, calls, skills, pause)

    async def _drive(self, start, calls, skills, pause):
        def ended(kind, note, **more):
            return ProgramResult(event=Event(at=now(), kind=kind, note=note), calls=calls, **more)

        raised = None  # the last error a skill gave the program
        try:
            step = await start
            while not isinstance(step, MontyComplete):
                if isinstance(step, AsyncNameLookupSnapshot):
                    step = await step.resume()  # a NameError in the program
                    continue
                if not isinstance(step, AsyncFunctionSnapshot):
                    return ended('error', 'a program cannot wait for anything but a skill')
                if step.is_os_function or step.function_name != '_call':
                    what = ' '.join([step.function_name, *(str(a) for a in step.args[:1])])
                    return ended('error', f'a program has only the skills, not: {what}')
                if [type(a) for a in step.args] != [str, dict]:
                    return ended('error', 'a program has only the skills, not: _call')
                if event := pause():
                    program = base64.b64encode(step.dump()).decode()
                    return ProgramResult(event=event, calls=calls, saved=json.dumps(
                        {'program': program, 'calls': [c.model_dump(mode='json') for c in calls]}))
                if len(calls) >= self.budgets.skill_calls:
                    return ended('error', f'the program made more than {self.budgets.skill_calls} skill calls')
                skill, given = step.args
                calls.append(Call(skill=skill))
                try:
                    given = arguments(skill, given)
                    calls[-1] = Call(skill=skill, args=AS_JSON.dump_python(given, mode='json'))
                    if skill == 'done':
                        shown = given['evidence'] if isinstance(given['evidence'], list) else [given['evidence']]
                        findings = Findings(**{**given, 'evidence': [e for e in shown if e]})
                        return ended('done', findings.answer, findings=findings)
                    if skill == 'checkpoint':
                        return ended('checkpoint', given['why'])
                    answer = {'return_value': packed(await self._call(getattr(skills, skill), given))}
                except SkillError as error:
                    raised = error
                    answer = {'exc_type': ERRORS.get(type(error), ERRORS[SkillError]), 'message': error.reason}
                except ValueError as error:
                    answer = {'exc_type': 'ValueError', 'message': f'{skill}: {plainly(error)}'}
                except Exception as error:  # the model or this Mac, not the program
                    log.exception('%s failed', skill)
                    return ended('error', f'{skill} failed: {error}')
                step = await step.resume(answer)
        except MontyRuntimeError as error:
            line = in_our_words(error.display(format='type-msg').strip())
            if raised and line == f'{type(raised).__name__}: {raised.reason}':
                kind = 'blocked' if isinstance(raised, Blocked) else 'surprise' if isinstance(raised, (Lost, TooDark)) else 'error'
                return ended(kind, line)
            return ended('error', where(error) + line)
        except MontyError as error:  # not Python, or the sandbox itself broke
            return ended('error', f'{type(error).__name__}: {error}')
        return ended('checkpoint', 'the program ended without done() or checkpoint()')

    async def _call(self, skill, given):
        seconds = given['wait_s'] + 60 if 'wait_s' in given else self.budgets.skill_call_s  # the model may still be reading the answer
        try:
            async with asyncio.timeout(seconds):
                answer = skill(**given)
                return await answer if inspect.isawaitable(answer) else answer
        except TimeoutError:
            raise Lost(f'{skill.__name__} took longer than {seconds:g} s') from None


def advised(problem, line=()):
    """A type error, with what to do about the one that a small model makes most and does not understand. `line` is the line it is on."""
    if wrapped := re.search(r'max\(\[(\w+)\]', ''.join(line)):
        return (f'`{wrapped[1]}` already holds a list, so max([{wrapped[1]}], ...) is a list of one list. Take the one from it: '
                f'max({wrapped[1]}, key=lambda t: t.confidence), not max([{wrapped[1]}], ...)')
    if re.search(r'is not defined on `(list\[Sighting\]|None)', problem):
        return ('this name can still hold a whole list, or None; put the one you take under a new name, right after `if things:`, '
                'and use that: one = max(things, key=lambda t: t.confidence)')
    if re.search(r'is not defined on `\(?str\b.*in union `.*Sighting', problem):
        return ('what the user picked can be words instead of a sighting; take it only if it is one, as in the example: '
                'if isinstance(picked, Sighting): one = picked')
    if 'Cannot subscript object of type `Point`' in problem:
        return ('a place has .north, .east and .up, not [0], [1] and [2]; the aim of a view is such a place: '
                'for view in views: go_to(view.point, view.aim), then find()')
    if 'required parameters `id`, `taken_at`' in problem:
        return 'a Photo is only made by look(); fly to where the thing can be seen, aim() at it and call find() without a photo'
    if re.search(r'type `View` has no attribute|expected `Sighting`, found `View`', problem):
        return ('sweep() and ring() give views to fly to, not what is there: for view in views: go_to(view.point, view.aim), then find() '
                'at each, and known() after the loop')
    if 'function `done`' in problem and 'Expected `Sequence[View' in problem:
        return 'the third argument is only for what could not be checked, in words; photos and sightings belong in the second'
    if 'function `done`' in problem and 'list[' in problem.partition('found')[2]:
        return 'the second argument may be one sighting or a list of them; give the name as it is, without [ ] around it'
    if re.search(r'type `list\[Sighting\].* has no attribute|(expected|Expected) `(Photo \| )?Sighting`, found `list|found `list\[(list\[Sighting\]|.*\| list)', problem):
        return 'this is a list of sightings, not one; first take one from it: one = max(things, key=lambda t: t.confidence)'
    if re.search(r'overload of function `max`|found `.*(list\[|Area).*\|', problem):
        return (f'{problem}: this name can hold a list, an area or one sighting; use a new name for each, and take one sighting '
                'from a list with max(things, key=lambda t: t.confidence)')
    return problem


def plainly(error):
    if isinstance(error, ValidationError):
        return '; '.join(f'{".".join(map(str, e["loc"]))}: {e["msg"]}'.lstrip(': ') for e in error.errors())
    return error


def where(error):
    """The line of the program an error comes from; the prelude was fed before it."""
    lines = re.findall(r'File "<python-input-1>", line (\d+)', error.display())
    return f'line {lines[-1]}: ' if lines else ''
