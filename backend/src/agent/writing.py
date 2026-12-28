"""From a request to a program that is fit to fly: what the model is told, and the check, rehearsal and second tries."""
from dataclasses import dataclass, field
import math
import re

from contracts.agent import Decision, ModelClient, State

from .rehearsal import NO_VALUE, problems, rehearse, STAYS_UP
from .sandbox import Sandbox
from .skill_api import LIST

TRIES = 3

EXAMPLES = '''Request: Is the garden gate closed?
The drone is on the ground at its start.

It turns round to find the gate and judges it. It ends landed at the start: the user said nothing about the end.
```python
take_off(4)
gates = []
for heading in range(0, 360, 45):
    aim((heading, -10))
    gates = find("garden gate")
    if gates:
        break
if gates:
    gate = max(gates, key=lambda g: g.confidence)
    verdict = judge("Is this gate closed?", gate)
    words = {"yes": "Yes, it is closed", "no": "No, it is open", "unsure": "I could not tell"}[verdict.answer]
    answer, missed = f"{words}: {verdict.reason}", []
else:
    answer, missed = "I could not find a garden gate from here.", ["anything hidden from the start"]
go_to(Point(north=0, east=0, up=4))
land()
done(answer, gates, missed)
```

Request: Hover above the blue tent and tell me how tall and how big it is.
The drone is on the ground at its start.

It looks for the tent from two places and flies over it. It ends in the air there: the user said hover.
```python
take_off(6)
tents = []
for place in [Point(north=0, east=0, up=6), Point(north=20, east=0, up=6)]:
    go_to(place)
    for heading in range(0, 360, 45):
        aim((heading, -15))
        tents = find("blue tent")
        if tents:
            break
    if tents:
        break
if tents:
    tent = max(tents, key=lambda t: t.confidence)
    go_to(Point(north=tent.north, east=tent.east, up=tent.top_m + 4))
    answer = f"I am above the blue tent. It is {tent.top_m:.1f} m tall and {tent.size_m:.1f} m across."
else:
    answer = "I found no blue tent from two places."
done(answer, tents, [])
```

Request: Are there molehills in the paddock? Land there afterwards.
The drone is on the ground at its start.

It finds the paddock and sweeps it. It ends landed in the paddock, as the user said.
```python
take_off(10)
paddocks = []
for heading in range(0, 360, 45):
    aim((heading, -30))
    paddocks = find("paddock")
    if paddocks:
        break
missed = []
if paddocks:
    paddock = max(paddocks, key=lambda p: p.size_m)
    for view in sweep(area(paddock), 0.4):
        try:
            go_to(view.point, view.aim)
            find("molehill")
        except SkillError as error:
            missed.append(view)
    go_to(Point(north=paddock.north, east=paddock.east, up=5))
    answer = f"I found {len(known('molehill'))} molehills in the paddock and landed there."
else:
    answer = "I could not find the paddock, so I landed at the start."
land()
done(answer, known("molehill"), missed)
```

Request: Go to 8 m south and 12 m east of the start, 9 m up.
The drone is already flying, 3 m up, 2 m south and 5 m east of its start.

It flies there. It ends in the air there: the user asked only to go.
```python
go_to(Point(north=-8, east=12, up=9))
done("I am hovering 9 m up, 8 m south and 12 m east of the start.", [], [])
```

Request: Fly at 7 m and count the wheelbarrows 5 to 20 m south and between 10 m west and 4 m east.
The drone is on the ground at its start.

It sweeps the area and counts. It ends landed at the start: the user said nothing about the end.
```python
take_off(7)
yard = rectangle("5 to 20 m south", "10 m west to 4 m east")
missed = []
for view in sweep(yard, 1.0, 7):
    try:
        go_to(view.point, view.aim)
        find("wheelbarrow")
    except SkillError as error:
        missed.append(view)
barrows = known("wheelbarrow")
go_to(Point(north=0, east=0, up=7))
land()
places = ", ".join(f"{b.north:.0f} m north and {b.east:.0f} m east" for b in barrows)
done(f"I counted {len(barrows)} wheelbarrows. {places}", barrows, missed)
```'''

RULES = f'''You fly a camera drone by writing one short Python program for each request.

Rules:
- The program flies the whole flight; nothing happens that it does not do. The request says where the drone is: on the ground, take_off(height) comes first; already flying, there is no take_off().
- You choose every height, place and direction the user did not give: low and near for small things, higher for a wide view, always above the top_m of what is below.
- How the flight ends depends on the request:
  - take off, climb, wait, fly to a place, hover over or follow something: end in the air there, without land().
  - land here: land(), which comes down right there, onto whatever is below. Land on something: go over it first.
  - come home: go_to Point(north=0, east=0, up=height), then land().
  - look for, count, check or measure something, with no word about the end: come home and land.
- The skills and types below are already loaded: never define or import them. Besides them there is only plain Python and math.
- Places are metres north and east of the start; south and west are negative: 15 m west at 4 m height is Point(north=0, east=-15, up=4).
- You do not know what is there: the program must work whether find() gives none, one or several.
- find() sees only what the camera is aimed at, so plan where to look. Some ways: turn round on the spot, look from several places or heights, sweep() an area, ring() round a thing. A place given in metres is not something to find(): copy the user's distances and directions into rectangle() and sweep that. A place given by name, such as a yard, has to be found before area() can outline it. known() has only what find() found before.
- find() and known() return a list: take one thing from it, as the examples do with max(), before using its fields, and give that one a name of its own. Its place, size and height are already measured: take them from its fields. judge() is only for yes-or-no questions about how something looks, such as open or closed.
- To be over a thing, go_to its north and east, higher than its top_m. view_from() stays beside it.
- done(answer, evidence, not_checked) ends the program at once, so write it only once, as the last line, after the flight has ended. Put the answer together before it, in if and else. The answer is a full sentence to the user with what was measured or seen, or that nothing was found.
- Do only what was asked. If the request is no job for a drone with a camera, the program is only done() with a sentence that says so, without taking off. You cannot follow moving things, touch or carry anything, or fly indoors. Then do the part you can and say what you could not: asked to follow a dog, find it, hover over it and say that you cannot follow it.

{LIST}
First two sentences for the user, as in the examples: what the program does, and how the flight ends and why. Then the program in one ```python block.

{EXAMPLES}'''

BLOCK = re.compile(r'```(?:python|py)?[ \t]*\n(.*?)(?:```|\Z)', re.S)
DEGREES = r'(-?\d{1,3}\.\d{3,})'
PLACE = re.compile(rf'(?:lat(?:itude)?\.?\s*)?{DEGREES}°?\s*(?:,|and|\s)\s*(?:lon(?:g(?:itude)?)?\.?\s*)?{DEGREES}°?', re.I)
METRES_PER_DEGREE = 111_319.5


def read_answer(text: str) -> Decision:
    """The words before the program, and the program. Raises ValueError without one."""
    block = BLOCK.search(text)
    if not block or not block[1].strip():
        raise ValueError('the answer has no ```python block')
    return Decision(description=text[:block.start()].strip(), program=block[1].strip() + '\n')


def in_metres(request: str, home: tuple[float, float] | None) -> str:
    """The request with latitude and longitude as metres from the start, which is all the model ever sees."""
    def place(found):
        north = (float(found[1]) - home[0]) * METRES_PER_DEGREE
        east = (float(found[2]) - home[1]) * METRES_PER_DEGREE * math.cos(math.radians(home[0]))
        return (f'the point {abs(north):.1f} m {"north" if north >= 0 else "south"} and '
                f'{abs(east):.1f} m {"east" if east >= 0 else "west"}')
    return PLACE.sub(place, request) if home else request


def whereabouts(state: State) -> str:
    """Where the drone is, in words."""
    p = state.position
    away = (f'{abs(p.north):.0f} m {"north" if p.north >= 0 else "south"} and {abs(p.east):.0f} m {"east" if p.east >= 0 else "west"} of its start'
            if math.hypot(p.north, p.east) > 1 else 'over its start' if state.flying else 'at its start')
    return f'The drone is already flying, {p.up:.0f} m up, {away}.' if state.flying else f'The drone is on the ground {away}.'


def first_summary(request: str, state: State, home: tuple[float, float] | None = None) -> str:
    limits = state.limits
    return (f'Request: {in_metres(request, home)}\n{whereabouts(state)}\n\n'
            f'Battery {state.battery_percent:.0f}%, about {state.minutes_left:.0f} minutes. '
            f'Height limit {limits.height_max_m:g} m, distance limit {limits.home_radius_m:g} m.')


@dataclass
class Written:
    """`decision` is None when no try was fit to fly. `tries` has each answer with what was wrong with it."""
    decision: Decision | None = None
    tries: list[tuple[Decision | None, list[str]]] = field(default_factory=list)
    rehearsals: list = field(default_factory=list)


async def examine(sandbox, decision, state):
    """The program with its unset names set, its rehearsals, and what is wrong with it. A small model often forgets that a
    name set inside an `if` has no value when nothing was found, and does not understand it when told. So a name that the
    program itself sets somewhere starts empty, and the program must then pass everything as it stands. Nothing that
    flies is ever added."""
    program, repaired = decision.program, set()
    while True:
        wrong = await sandbox.check(program)
        if wrong:
            break
        rehearsals = await rehearse(sandbox, program, state.limits, state)
        unset = {name for _, _, result in rehearsals for name in NO_VALUE.findall(result.event.note)} - repaired
        unset = {name for name in unset if re.search(rf'^\s+(for )?{name}\b[^=(]*(=[^=]| in )', program, re.M)}
        if not unset:
            wrong = problems(rehearsals)
            if (re.search(r'^\s*land\(\)', program, re.M)
                    and not any(call.skill == 'land' for _, _, result in rehearsals for call in result.calls)):
                wrong.append('land() is never reached, because done() ends the program before it; land first, then done()')
            return decision.model_copy(update={'program': program}), rehearsals, wrong
        repaired |= unset
        program = ''.join(f'{name} = []\n' for name in sorted(unset)) + program
    # The model gets its own program back, not one with lines it did not write.
    if repaired:
        rehearsals = await rehearse(sandbox, decision.program, state.limits, state)
        wrong = problems(rehearsals)
    return decision, [], wrong


async def write_program(model: ModelClient, sandbox: Sandbox, summary: str, state: State) -> Written:
    """Ask for a program until one passes the type check and every rehearsal, three times at most. One that only forgets to
    land when it finds nothing is safe (the drone hovers there), so on the last try it is taken, and the user is told."""
    written, asked = Written(), summary
    for attempt in range(TRIES):
        decision, rehearsals = None, []
        try:
            decision = await model.decide(asked, attempt)
            decision, rehearsals, wrong = await examine(sandbox, decision, state)
        except ValueError as error:
            wrong = [str(error)]
        written.tries.append((decision, wrong))
        if attempt == TRIES - 1 and len(wrong) == 1 and STAYS_UP in wrong[0]:
            decision = decision.model_copy(update={'description': f'{decision.description} If it finds nothing, it stays in the air.'.strip()})
            wrong = []
        if not wrong:
            written.decision, written.rehearsals = decision, rehearsals
            return written
        before = f'\n\nYour last program:\n```python\n{decision.program}```' if decision else ''
        asked = (f'{summary}{before}\n\nIt cannot be flown:\n' + '\n'.join(f'- {w}' for w in wrong[:6])
                 + f'\n\nWrite the whole program again with this put right. {summary.splitlines()[0]}')
    return written
