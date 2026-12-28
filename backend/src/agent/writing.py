"""From a request to a program that is fit to fly: what the model is told, and the check, rehearsal and second tries."""
from dataclasses import dataclass, field
import math
import re

from contracts.agent import Decision, Limits, ModelClient, Point, State

from .rehearsal import problems, rehearse
from .sandbox import Sandbox
from .skill_api import LIST

TRIES = 3

EXAMPLES = '''Request: Is the garden gate closed?

```python
gates = []
for heading in range(0, 360, 45):
    aim((heading, -10))
    gates = find("garden gate")
    if gates:
        break
if not gates:
    done("I could not find a garden gate from here.", [], ["anything hidden from the start"])
gate = max(gates, key=lambda g: g.confidence)
verdict = judge("Is this gate closed?", gate)
if verdict.answer == "unsure":
    view_from(gate, 5, 0, 3)
    verdict = judge("Is this gate closed?", look())
if verdict.answer == "unsure":
    done("I found the gate but could not tell whether it is closed.", [gate], [])
answer = "Yes, it is closed" if verdict.answer == "yes" else "No, it is not closed"
done(f"{answer}: {verdict.reason}", [gate], [])
```

Request: Climb to 6 m, go and hover above the blue tent and tell me how tall and how big it is.

```python
go_to(Point(0, 0, 6))
tents = []
for heading in range(0, 360, 45):
    aim((heading, -15))
    tents = find("blue tent")
    if tents:
        break
if not tents:
    done("I could not find a blue tent from here.", [], ["anything hidden from the start"])
tent = max(tents, key=lambda t: t.confidence)
go_to(Point(tent.north, tent.east, tent.top_m + 3))
done(f"I am above the blue tent. It is {tent.top_m:.1f} m tall and {tent.size_m:.1f} m across.", [tent], [])
```

Request: Fly at 7 m and count the wheelbarrows 5 to 20 m south and between 10 m west and 4 m east.

```python
yard = rectangle("5 to 20 m south", "10 m west to 4 m east")
missed = []
for view in sweep(yard, 1.0, 7):
    try:
        go_to(view.point, view.aim)
        find("wheelbarrow")
    except SkillError as error:
        missed.append(view)
barrows = known("wheelbarrow")
if barrows:
    places = ", ".join(f"{b.north:.0f} m north and {b.east:.0f} m east" for b in barrows)
    done(f"I counted {len(barrows)}, at: {places}.", barrows, missed)
done("I found no wheelbarrow there.", [], missed)
```

Request: Are there molehills in the paddock?

```python
paddocks = []
for heading in range(0, 360, 45):
    aim((heading, -20))
    paddocks = find("paddock")
    if paddocks:
        break
if not paddocks:
    done("I could not find the paddock from here.", [], ["anything hidden from the start"])
paddock = max(paddocks, key=lambda p: p.size_m)
for view in sweep(area(paddock), 0.4):
    go_to(view.point, view.aim)
    find("molehill")
hills = known("molehill")
done(f"I found {len(hills)} molehills in the paddock.", hills, [])
```'''

RULES = f'''You fly a camera drone by writing one short Python program for each request.

Rules:
- The drone is already in the air, 5 m above its start. There is no skill for taking off or landing: after done() the drone flies home and lands by itself.
- Asked to take off or climb to a height: go_to that height above the start, then done(). Asked to land on something: find it, go over it, then done(). Asked to land here or to come home: only done(). Leave out what is done for you, and do the rest.
- Use the skills and types below; they are already loaded, so never define or import them. Besides them there is only plain Python and math: no other imports, no files.
- Places are metres north and east of the start; south and west are negative.
- You do not know what is there. find() can return an empty list. The program must work whether there are none, one or several of a thing.
- To search a place given in metres, copy the user's distances and directions into rectangle(), then go_to() and find() at every view of sweep(). To search a named place such as a yard, find() the place first and sweep(area(place), size). If no place is given, turn round and look from here. known() has only what find() found before.
- find() and known() return a list: take one thing from it, as the examples do with max(), before using its fields. Each thing has its place, size and height already measured, so take those from its fields. judge() is only for yes-or-no questions about how something looks, such as open or closed.
- To be over a thing, go_to a point with its north and east and 3 m above its top_m. view_from() stays beside it.
- End every path with done(answer, evidence, not_checked). The answer is a full sentence to the user with what was measured or seen, or that nothing was found.
- Do only what was asked. If the request is no job for a drone with a camera, the program is only done() with a sentence that says so. You cannot follow moving things, touch or carry anything, or fly indoors. Then do the part you can and say in the answer what you could not do: asked to follow a dog, find it, go over it and say that you cannot follow it.

{LIST}
Answer with two sentences for the user on what the program does and what counts as an answer, then the program in one ```python block.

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


def first_summary(request: str, state: State, home: tuple[float, float] | None = None) -> str:
    limits = state.limits
    return (f'Request: {in_metres(request, home)}\n\n'
            f'Battery {state.battery_percent:.0f}%, about {state.minutes_left:.0f} minutes. '
            f'Height limit {limits.height_max_m:g} m, distance limit {limits.home_radius_m:g} m.')


@dataclass
class Written:
    """`decision` is None when no try was fit to fly. `tries` has each answer with what was wrong with it."""
    decision: Decision | None = None
    tries: list[tuple[Decision | None, list[str]]] = field(default_factory=list)
    rehearsals: list = field(default_factory=list)


async def write_program(model: ModelClient, sandbox: Sandbox, summary: str, limits: Limits, start: Point | None = None) -> Written:
    """Ask for a program until one passes the type check and every rehearsal, three times at most."""
    written, asked = Written(), summary
    for _ in range(TRIES):
        decision = None
        try:
            decision = await model.decide(asked)
            wrong = await sandbox.check(decision.program)
        except ValueError as error:
            wrong = [str(error)]
        if not wrong:
            rehearsals = await rehearse(sandbox, decision.program, limits, start)
            wrong = problems(rehearsals)
        written.tries.append((decision, wrong))
        if not wrong:
            written.decision, written.rehearsals = decision, rehearsals
            return written
        before = f'\n\nYour last program:\n```python\n{decision.program}```' if decision else ''
        asked = (f'{summary}{before}\n\nIt cannot be flown:\n' + '\n'.join(f'- {w}' for w in wrong[:6])
                 + '\n\nWrite the whole program again with this put right.')
    return written
