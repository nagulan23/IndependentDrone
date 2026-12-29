"""From a request to a program that is fit to fly: what the model is told, and the check, rehearsal and second tries."""
import ast
from dataclasses import dataclass, field
import logging
import math
import re

from contracts.agent import Decision, ModelClient, State

from .rehearsal import NO_VALUE, problems, rehearse, STAYS_UP
from .sandbox import Sandbox
from .skill_api import LIST, SKILLS

TRIES = 3
log = logging.getLogger('writing')

# (words of requests it fits, the example), the most telling words first.
EXAMPLES = [
    (r'\d+(\.\d+)? ?(m|metres|meters)?\b.*\b(to|and)\b.*\d.*(north|south|east|west)', '''Request: Fly at 7 m and count the wheelbarrows 5 to 20 m south and between 10 m west and 4 m east.
The drone is on the ground at its start.

It sweeps the area, counts and goes over one of them. It stays there and asks whether to come back: the user said nothing about the end.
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
answer = "I found no wheelbarrows there."
if barrows:
    places = ", ".join(f"{b.north:.0f} m north and {b.east:.0f} m east" for b in barrows)
    answer = f"I counted {len(barrows)} wheelbarrows: {places}."
    barrow = max(barrows, key=lambda b: b.confidence)
    go_to(Point(north=barrow.north, east=barrow.east, up=barrow.top_m + 4))
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=7))
    land()
done(answer, barrows, missed)
```'''),
    (r'follow|track|chase|keep up|stay with|as (he|she|it|they) ', '''Request: Follow the goat.
The drone is on the ground at its start.

It cannot follow anything that moves, so it finds the goat, flies over it once and says so. It stays there and asks whether to come back.
```python
take_off(6)
answer = "I found no goat from here. I could not have followed it either."
goats = []
for heading in range(0, 360, 45):
    aim((heading, -15))
    goats = find("goat")
    if goats:
        break
if goats:
    goat = max(goats, key=lambda g: g.confidence)
    go_to(Point(north=goat.north, east=goat.east, up=goat.top_m + 4))
    answer = "I am above the goat, but I cannot follow it when it moves."
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=6))
    land()
done(answer, goats, [])
```'''),
    (r'hover|above|over\b|stay|hold|wait|watch', '''Request: Hover above the blue tent.
The drone is on the ground at its start.

It looks for the tent from two places and flies over it. It ends in the air there, without a question: the user said hover.
```python
take_off(6)
answer = "I found no blue tent from two places."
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
    answer = "I am above the blue tent."
done(answer, tents, [])
```'''),
    (r'photo|picture|photograph|image|snap', '''Request: Photograph the scarecrow from close by.
The drone is on the ground at its start.

It finds the scarecrow and takes a photo from 4 m away. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(5)
answer = "I found no scarecrow from here."
photo = None
for heading in range(0, 360, 45):
    aim((heading, -10))
    scarecrows = find("scarecrow")
    if scarecrows:
        scarecrow = max(scarecrows, key=lambda s: s.confidence)
        view_from(scarecrow, 4, 0, scarecrow.up + 1)
        photo = look()
        answer = "I took a photo of the scarecrow from 4 m away."
        break
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=5))
    land()
done(answer, photo, [])
```'''),
    (r'\bland\b|set .*down|put .*down|come back|bring|return|come down|touch (down|the ground)|descend|on the ground', '''Request: Land next to the water tank.
The drone is on the ground at its start.

It finds the water tank and lands 3 m beside it. It ends landed there, without a question: the user said to land.
```python
take_off(8)
answer = "I found no water tank, so I landed at the start."
tanks = []
for heading in range(0, 360, 45):
    aim((heading, -15))
    tanks = find("water tank")
    if tanks:
        break
if tanks:
    tank = max(tanks, key=lambda t: t.confidence)
    go_to(Point(north=tank.north, east=tank.east + tank.size_m / 2 + 3, up=tank.top_m + 3))
    answer = "I landed 3 m east of the water tank."
land()
done(answer, tanks, [])
```'''),
    (r'how many|count|which|tall|high|height|wide|width|big|size|long|measure|nearest|nearer|both|compare', '''Request: How many haystacks are there and how tall is the biggest?
The drone is on the ground at its start.

It turns all the way round, counts the haystacks and goes over the tallest. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(8)
answer = "I found no haystacks from here."
for heading in range(0, 360, 45):
    aim((heading, -15))
    find("haystack")
stacks = known("haystack")
if stacks:
    tallest = max(stacks, key=lambda s: s.height_m)
    answer = f"I found {len(stacks)} haystacks. The biggest is {tallest.height_m:.1f} m tall and {tallest.size_m:.1f} m across."
    go_to(Point(north=tallest.north, east=tallest.east, up=tallest.top_m + 4))
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=8))
    land()
done(answer, stacks, ["anything hidden from the start"])
```'''),
    (r'\b(in|on|behind|around|inside|under|at) (the|my|this|that|our)\b|lawn|yard|garden|roof|field', '''Request: Did I leave a rake in the paddock?
The drone is on the ground at its start.

It finds the paddock, sweeps it for the rake and goes over the rake. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(10)
answer, missed = "I could not find the paddock from here.", []
rakes = []
paddocks = []
for heading in range(0, 360, 45):
    aim((heading, -30))
    paddocks = find("paddock")
    if paddocks:
        break
if paddocks:
    paddock = max(paddocks, key=lambda p: p.size_m)
    answer = "I found the paddock, but no rake in it."
    for view in sweep(paddock, 1.0):
        try:
            go_to(view.point, view.aim)
            find("rake")
        except SkillError as error:
            missed.append(view)
    rakes = known("rake")
if rakes:
    rake = max(rakes, key=lambda r: r.confidence)
    answer = f"Yes, there is a rake {rake.north:.0f} m north and {rake.east:.0f} m east of the start."
    go_to(Point(north=rake.north, east=rake.east, up=rake.top_m + 4))
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=10))
    land()
done(answer, rakes, missed)
```'''),
    (r'\b(is|are|was|were|does|has)\b.*\?|open|closed|shut|clean|broken|torn|damaged|leaning', '''Request: Is the garden gate closed?
The drone is on the ground at its start.

It turns round to find the gate, judges it and goes over it. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(4)
answer, missed = "I could not find a garden gate from here.", ["anything hidden from the start"]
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
    go_to(Point(north=gate.north, east=gate.east, up=gate.top_m + 4))
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=8))
    land()
done(answer, gates, missed)
```'''),
    (r'\b(go|fly|move|climb|rise|up|take off|lift off)\b|\d m (north|south|east|west)', '''Request: Go to 8 m south and 12 m east of the start, 9 m up.
The drone is already flying, 3 m up, 2 m south and 5 m east of its start.

It flies there. It ends in the air there, without a question: the user asked only to go.
```python
go_to(Point(north=-8, east=12, up=9))
done("I am hovering 9 m up, 8 m south and 12 m east of the start.", [], [])
```'''),
    (r'^(please )?(play|order|switch|turn (on|off)|water|carry|bring me|cook|call|tell me an?|sing|write|open|close|clean|wash|mow|cut|paint|fix|repair|build|dig|pick|plant|feed|deliver|fetch|book|buy)\b|weather|what time|joke|music|^who\b', '''Request: Water the flowers.
The drone is on the ground at its start.

It cannot carry water, so it stays on the ground and says so.
```python
done("I cannot water flowers. I can only fly and take photos.", [], [])
```'''),
    (r'\b(find|where|look|search|spot|see|locate|lost|missing|seen)\b', '''Request: Where is the beehive?
The drone is on the ground at its start.

It looks for the beehive from three places and goes over it. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(6)
answer, missed = "I found no beehive from three places.", ["anything hidden from those places"]
hives = []
for place in [Point(north=0, east=0, up=6), Point(north=20, east=0, up=6), Point(north=-20, east=0, up=6)]:
    go_to(place)
    for heading in range(0, 360, 45):
        aim((heading, -20))
        hives = find("beehive")
        if hives:
            break
    if hives:
        break
if hives:
    hive = max(hives, key=lambda h: h.confidence)
    go_to(Point(north=hive.north, east=hive.east, up=hive.top_m + 4))
    answer, missed = f"The beehive is {hive.north:.0f} m north and {hive.east:.0f} m east of the start.", []
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=6))
    land()
done(answer, hives, missed)
```'''),
    (r'\b(my|mine|our|i (lost|left|missed|dropped|forgot))\b', '''Request: I lost my umbrella. Find it.
The drone is on the ground at its start.

It turns all the way round, and if there are several umbrellas it asks which one is the user's. It goes over that one, stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(6)
answer = "I found no umbrella from here."
for heading in range(0, 360, 45):
    aim((heading, -20))
    find("umbrella")
umbrellas = known("umbrella")
if umbrellas:
    umbrella = max(umbrellas, key=lambda u: u.confidence)
    if len(umbrellas) > 1:
        picked = ask_user(f"I found {len(umbrellas)} umbrellas. Which one is yours?", umbrellas).choice
        if isinstance(picked, Sighting):
            umbrella = picked
    go_to(Point(north=umbrella.north, east=umbrella.east, up=umbrella.top_m + 4))
    answer = f"Your umbrella is {umbrella.north:.0f} m north and {umbrella.east:.0f} m east of the start."
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=6))
    land()
done(answer, umbrellas, ["anything hidden from the start"])
```'''),
    (r'\b(openings?|holes?|gaps?|cracks?|way in(to)?|(all|every|other|each|far|back|any) sides?|all (a)?round|(sides?|walls?|back) of)\b', '''Request: Is there a hole in the wall of the stable?
The drone is on the ground at its start.

It finds the stable, flies round it and looks at every side, and goes over the hole. It stays there and asks whether to come back: the user said nothing about the end.
```python
take_off(5)
answer, missed = "I could not find a stable from here.", ["anything hidden from the start"]
holes = []
stables = []
for heading in range(0, 360, 45):
    aim((heading, -10))
    stables = find("stable")
    if stables:
        break
if stables:
    stable = max(stables, key=lambda s: s.size_m)
    answer, missed = "I saw no hole in the stable from any side.", []
    for view in ring(stable, stable.size_m / 2 + 5, [3], 8):
        try:
            go_to(view.point, view.aim)
            find("hole in the wall")
        except SkillError as error:
            missed.append(view)
    holes = known("hole in the wall")
if holes:
    hole = max(holes, key=lambda h: h.confidence)
    answer = f"Yes, there is a hole {hole.size_m:.1f} m wide, {hole.north:.0f} m north and {hole.east:.0f} m east of the start."
    go_to(Point(north=hole.north, east=hole.east, up=hole.top_m + 5))
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=8))
    land()
done(answer, holes, missed)
```'''),
]
KNOWN_EXAMPLE = '''Request: Go to the other haystack and tell me how tall it is.
The drone is already flying, 8 m up, 12 m north and 3 m east of its start.
Found before, and still in known():
- known("haystack"): 2

It takes the haystack that is farther from where the drone is now from known(), so it need not look again, and goes over it. It stays there and asks whether to come back: the user said nothing about the end.
```python
here = state().position
answer = "I know of no haystack."
stacks = known("haystack")
if stacks:
    other = max(stacks, key=lambda s: abs(s.north - here.north) + abs(s.east - here.east))
    go_to(Point(north=other.north, east=other.east, up=other.top_m + 4))
    answer = f"I am above the other haystack. It is {other.height_m:.1f} m tall."
reply = ask_user(answer + " Shall I come back?", ["Come back", "Stay here"])
if reply.choice != "Stay here":
    go_to(Point(north=0, east=0, up=8))
    land()
done(answer, stacks, [])
```'''
FOLLOW, HOVER, PHOTO = 1, 2, 3  # places in EXAMPLES, as the numbers below
NO_JOB, SEEK, MINE, ALL_ROUND = 9, 10, 11, 12
COUNT, IN_PLACE = 5, 6
USUAL = [SEEK, 7, 5]  # shown when too few words fit: look for, judge, count
NO_QUESTION = [HOVER, 8, 4]  # with a request to hover: go, land. The others end with a question, and the model copies that
SHOWN = 3
# Looking for something of the user's own, of which there may be several.
OWN = re.compile(r'\b(my|our)\b(?=.*\b(find|where|look|search|spot|see|locate|lost|missing|seen)\b)|\b(find|where|look|search|spot|see|locate|lost|missing|seen|missed|dropped|forgot|left)\b(?=.*\b(my|our)\b)|\bi (lost|left|missed|dropped|forgot)\b', re.I)

FLYING = 'already flying'
KNOWN_WORDS = re.compile(r'\b(other|another|again|first|second|third|last|next|nearest|farthest) (one|car|thing)\b|\bthat one\b|\bthem\b|^(go to|fly to|check|look at) it\b', re.I)
FOUND_BEFORE = 'Found before, and still in known():'
LAST_PROGRAM = 'Your last program:'  # a second try carries the refused program, which needs the room of an example
GROUND = 'The drone is on the ground at its start.'
HOME = re.compile(r'^(?!.*(not|n.t|without) land).*((come|fly|get|go|bring \w+|head) (back|home)|return|back (to|at) the start|land (back )?(at|on) (the|its|your) (start|pad)|land (afterwards|after that))', re.I)
ASKING = re.compile(r'^reply = ask_user\(.*\nif reply\.choice != "Stay here":\n    (go_to\(.*\))\n    land\(\)$', re.M)
ASKS = re.compile(r'It stays there and asks whether to come back(: the user said nothing about the end)?\.')


def fitted(example: str, asked: str, flying: bool) -> str:
    """An example as it would be for this drone and this ending. A small model copies an example's take_off() and its question
    even where the rules say otherwise."""
    if flying and GROUND in example:
        example = re.sub(r'^take_off\(.*\)\n', '', example.replace(GROUND, 'The drone is already flying, 6 m up, over its start.'), flags=re.M)
    if HOME.search(asked) and ASKING.search(example):
        example = ASKING.sub(r'\1\nland()', ASKS.sub('It comes back and lands, without a question: the user said so.', example))
        first, _, rest = example.partition('\n')
        example = f'{first} Then come back and land.\n{rest}'
    return example


def speaks_of_known(asked: str, labels) -> bool:
    """Whether a later request is about something found before: it names it, or says "it", "the other one" and the like."""
    things = {label.lower().split()[-1].rstrip('s') for label in labels}
    return bool(things & {w.rstrip('s') for w in re.findall(r'\w+', asked.lower())} or KNOWN_WORDS.search(asked))


def examples_for(summary: str) -> str:
    """The worked examples nearest to a request, the nearest last. All of them would fill the context, and a small model copies
    the shape of what it is shown."""
    asked, flying = summary.partition('\n')[0].removeprefix('Request: '), FLYING in summary
    fitting = [i for i, (cue, _) in enumerate(EXAMPLES) if re.search(cue, asked, re.I)]
    fitting.sort(key=lambda i: i not in (NO_JOB, ALL_ROUND))
    if HOVER in fitting and not {FOLLOW, PHOTO} & set(fitting):
        fitting = [i for i in fitting if i in NO_QUESTION] + NO_QUESTION
    elif HOME.search(asked) and set(fitting) - set(NO_QUESTION):  # what to do before coming home matters more than the landing
        fitting = [i for i in fitting if i not in NO_QUESTION]
    order = list(dict.fromkeys(fitting + USUAL))
    if OWN.search(asked):  # without those that stop at the first one found, or the model copies that and never asks which
        order = [MINE, IN_PLACE if IN_PLACE in fitting else COUNT]
    order = [i for i in order if i != MINE or OWN.search(asked)][:SHOWN]
    shown = [fitted(EXAMPLES[i][1], asked, flying) for i in reversed(order)]
    if LAST_PROGRAM in summary:
        shown = shown[-2:]
    if FOUND_BEFORE in summary:  # a longer request, so one example less: the context is full
        shown = [shown[-1], fitted(KNOWN_EXAMPLE, asked, flying)] if speaks_of_known(asked, re.findall(r'^- known\("(.+?)"\)', summary, re.M)) else shown[-2:]
    return '\n\n'.join(shown)


RULES = f'''You fly a camera drone by writing one short Python program for each request.

Rules:
- The program flies the whole flight; nothing happens that it does not do. The request says where the drone is: on the ground, take_off(height) comes first; already flying, there is no take_off().
- You choose every height, place and direction the user did not give: low and near for small things, higher for a wide view, always above the top_m of what is below. top_m is a level above the start; how tall a thing is, is its height_m.
- How the flight ends depends on the request:
  - take off, climb, wait, fly to a place, hover over something: end in the air there, without land().
  - land here: land(), which comes down right there, onto whatever is below. Land on something: go over it first.
  - come home: go_to Point(north=0, east=0, up=height), then land().
  - anything else, such as look for, count, check, measure or photograph, with no word about the end: go to what was found and stay there, then ask_user() whether to come back. Come home and land unless the user picks to stay; nobody may answer.
- The skills and types below are already loaded: never define or import them. Besides them there is only plain Python and math.
- Places are metres north and east of the start; south and west are negative: 15 m west at 4 m height is Point(north=0, east=-15, up=4).
- You do not know what is there: the program must work whether find() gives none, one or several.
- find() sees only what the camera is aimed at, so plan where to look. Some ways: turn round on the spot, look from several places or heights, sweep() an area, ring() round a thing. A place given in metres is not something to find(): copy the user's distances and directions into rectangle() and sweep that. A place given by name, such as a yard, has to be found before area() can outline it. known() has only what find() found before.
- find() and known() return a list: take one thing from it, as the examples do with max(), before using its fields, and give that one a name of its own. Its place, size and height are already measured: take them from its fields. judge() is only for yes-or-no questions about how something looks, such as open or closed.
- To be over a thing, go_to its north and east, higher than its top_m. view_from() stays beside it.
- Keep the program to 35 lines at most. Put what was not found into the answer instead of writing a branch for each thing that might be missing, and write the ending (ask_user() and the way home) once, after all the ifs, not again in each branch.
- done(answer, evidence, not_checked) ends the program at once, so write it only once, as the last line, after the flight has ended. Put the answer together before it: first the answer for when nothing is found, changed when something is. The answer is a full sentence to the user with what was measured or seen, or that nothing was found.
- Do only what was asked. If the request is no job for a drone with a camera, the program is only done() with a sentence that says so: no take_off(), no ask_user(), nothing else offered. You cannot follow moving things, touch or carry anything, fly indoors, or tell the weather. For the rest, fly the part you can and say what you could not. Never say that you did or saw something the program has not done.

{LIST}
First two sentences for the user, as in the examples: what the program does, and how the flight ends and why. Then the program in one ```python block.'''


def instructions(summary: str) -> str:
    return f'{RULES}\n\n{examples_for(summary)}'

BLOCK = re.compile(r'```(?:python|py)?[ \t]*\n(.*?)(?:```|\Z)', re.S)
BARE = re.compile(rf'^((?:(?:{"|".join(SKILLS)})\(|\w+(?:, \w+)* = ).*^\s*(?:done|checkpoint)\(.*)', re.S | re.M)
DEGREES = r'(-?\d{1,3}\.\d{3,})'
PLACE = re.compile(rf'(?:lat(?:itude)?\.?\s*)?{DEGREES}°?\s*(?:,|and|\s)\s*(?:lon(?:g(?:itude)?)?\.?\s*)?{DEGREES}°?', re.I)
METRES_PER_DEGREE = 111_319.5


def read_answer(text: str) -> Decision:
    """The words before the program, and the program. Raises ValueError without one. On a second try the model often leaves
    out the ``` around it."""
    block = BLOCK.search(text) or BARE.search(text)
    if not block or not block[1].strip():
        raise ValueError('the answer has no ```python block')
    return Decision(description=text[:block.start()].strip(), program=block[1].strip().rstrip('`').rstrip() + '\n')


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


WHICH = ('It is the user\'s own: as in the umbrella example, look everywhere first, take what known() has, and if there are several ask '
         'which one is theirs before going to it.')


def notes(request: str) -> str:
    return f'\n{WHICH}' if OWN.search(request) else ''


def first_summary(request: str, state: State, home: tuple[float, float] | None = None) -> str:
    limits = state.limits
    return (f'Request: {in_metres(request, home)}\n{whereabouts(state)}{notes(request)}\n\n'
            f'Battery {state.battery_percent:.0f}%, about {state.minutes_left:.0f} minutes. '
            f'Height limit {limits.height_max_m:g} m, distance limit {limits.home_radius_m:g} m.')


def where(thing) -> str:
    return (f'{abs(thing.north):.0f} m {"north" if thing.north >= 0 else "south"}, '
            f'{abs(thing.east):.0f} m {"east" if thing.east >= 0 else "west"}')


MOST_LINES = 8  # of things found and of programs flown, each; the context has no room for more


def next_summary(request: str, state: State, *, known=(), before=(), programs=(), last='', left='', home=None) -> str:
    """The summary for a program that goes on from others: what was asked, flown and found before, and why a new one is due. A new
    command about something else gets the plain summary: told of other things, a small model takes them for what is wanted."""
    if not programs and not last and not speaks_of_known(request, {s.label for s in known}):
        return first_summary(request, state, home)
    lines = [f'Request: {in_metres(request, home)}', whereabouts(state) + notes(request)]
    if known:
        lines.append(FOUND_BEFORE)
        for label in dict.fromkeys(s.label for s in known):
            things = [s for s in known if s.label == label]
            lines.append(f'- known("{label}"): {len(things)}, at ' + '; '.join(where(s) for s in things[:4]))
        lines = lines[:3 + MOST_LINES]
    if before:
        lines.append('Asked before, and over now: ' + ' / '.join(before[-2:]))
    if programs:
        lines += ['Programs flown so far:', *(f'{n}. {p}' for n, p in list(enumerate(programs, 1))[-3:])]
    if last:
        lines.append(f'Now: {last}')
    return '\n'.join(lines) + (
        f'\n\nBattery {state.battery_percent:.0f}%, about {state.minutes_left:.0f} minutes. '
        f'Height limit {state.limits.height_max_m:g} m, distance limit {state.limits.home_radius_m:g} m.' + (f' Left: {left}.' if left else ''))


@dataclass
class Written:
    """`decision` is None when no try was fit to fly. `tries` has each answer with what was wrong with it."""
    decision: Decision | None = None
    tries: list[tuple[Decision | None, list[str]]] = field(default_factory=list)
    rehearsals: list = field(default_factory=list)


def forgets(program: str) -> list[str]:
    """Names that keep only what the last photo of a loop showed, and are used after it as if they had everything."""
    out = []
    tree = ast.parse(program)
    names = [n for n in ast.walk(tree) if isinstance(n, ast.Name)]
    for loop in (n for n in ast.walk(tree) if isinstance(n, ast.For)):
        inside = list(ast.walk(loop))
        if any(isinstance(n, ast.Break) for n in inside):
            continue
        for a in inside:
            if (isinstance(a, ast.Assign) and isinstance(a.targets[0], ast.Name) and isinstance(a.value, ast.Call)
                    and getattr(a.value.func, 'id', '') == 'find'):
                name = a.targets[0].id
                later = sorted((n for n in names if n.id == name and n.lineno > loop.end_lineno), key=lambda n: n.lineno)
                if later and isinstance(later[0].ctx, ast.Load):
                    what = ast.unparse(a.value.args[0]) if a.value.args else '...'
                    out.append(f'after the loop `{name}` has only what the last photo showed; put `{name} = known({what})` right after the loop')
    return out


async def examine(sandbox, decision, state, known=()):
    """The program with its unset names set, its rehearsals, and what is wrong with it. A small model often forgets that a
    name set inside an `if` has no value when nothing was found, and does not understand it when told. So a name that the
    program itself sets somewhere starts empty, and the program must then pass everything as it stands. Nothing that
    flies is ever added."""
    program, repaired = decision.program, set()
    while True:
        wrong = await sandbox.check(program)
        if wrong:
            break
        rehearsals = await rehearse(sandbox, program, state.limits, state, known)
        unset = {name for _, _, result in rehearsals for name in NO_VALUE.findall(result.event.note)} - repaired
        unset = {name for name in unset if re.search(rf'^\s+(for )?{name}\b[^=(]*(=[^=]| in )', program, re.M)}
        if not unset:
            wrong = problems(rehearsals) + forgets(decision.program)
            if (not wrong and re.search(r'^\s*land\(\)', program, re.M)
                    and not any(call.skill == 'land' for _, _, result in rehearsals for call in result.calls)):
                wrong.append('land() is never reached, because done() ends the program before it; land first, then done()')
            return decision.model_copy(update={'program': program}), rehearsals, wrong
        repaired |= unset
        program = ''.join(f'{name} = []\n' for name in sorted(unset)) + program
    # The model gets its own program back, not one with lines it did not write.
    if repaired:
        rehearsals = await rehearse(sandbox, decision.program, state.limits, state, known)
        wrong = problems(rehearsals)
    return decision, [], wrong


async def write_program(model: ModelClient, sandbox: Sandbox, summary: str, state: State, *, known=(), flown=(),
                        on_step=lambda step: None) -> Written:
    """Ask for a program until one passes the type check and every rehearsal, three times at most. One that only forgets to
    land when it finds nothing is safe (the drone hovers there), so on the last try it is taken, and the user is told.

    `known` is what the mission found before, `flown` the programs that must not come again, and `on_step` is told
    'planning' and 'rehearsing'."""
    written, asked = Written(), summary
    for attempt in range(TRIES):
        decision, rehearsals = None, []
        try:
            on_step('planning')
            decision = await model.decide(asked, attempt)
            on_step('rehearsing')
            if not decision.description and written.tries and written.tries[-1][0]:
                decision = decision.model_copy(update={'description': written.tries[-1][0].description})
            decision, rehearsals, wrong = await examine(sandbox, decision, state, known)
            if decision.program in flown:
                wrong = ['this program was flown already and ended the same way; do it differently']
        except ValueError as error:
            wrong = [str(error)]
        written.tries.append((decision, wrong))
        if wrong:
            log.info('try %d cannot be flown: %s\n%s', attempt + 1, '; '.join(wrong), decision.program if decision else '')
        if attempt == TRIES - 1 and len(wrong) == 1 and STAYS_UP in wrong[0]:
            decision = decision.model_copy(update={'description': f'{decision.description} If it finds nothing, it stays in the air.'.strip()})
            wrong = []
        if not wrong:
            written.decision, written.rehearsals = decision, rehearsals
            return written
        before = f'\n\n{LAST_PROGRAM}\n```python\n{decision.program}```' if decision else ''
        asked = (f'{summary}{before}\n\nIt cannot be flown:\n' + '\n'.join(f'- {w}' for w in wrong[:6])
                 + f'\n\nWrite the whole program again with this put right. {summary.splitlines()[0]}')
    return written
