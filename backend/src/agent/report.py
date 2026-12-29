"""The report of a mission. The model writes the words from the record; code refuses any number that is not in it."""
import re
from typing import get_args

from contracts.agent import Photo, ReportAnswer

ANSWERS = get_args(ReportAnswer)
WORDS = {word: n for n, word in enumerate('two three four five six seven eight nine ten eleven twelve'.split(), 2)}  # "one" is seldom a number
UNITS = r'%|°|(?:m|metres?|meters?|percent|degrees|s|seconds|minutes?|min|cm|photos?|places)\b'
NUMBER = re.compile(rf'(?<![\w.])(\d+(?:\.\d+)?|{"|".join(WORDS)})(?!\w|\.\d)(?:[ -]?({UNITS}))?', re.I)
TRIES = 2

WRITE = f'''You write the report of a drone's mission for the person who sent it, from the record below.

The first line is only the answer to the request, one of: {", ".join(ANSWERS[:6])}.
- yes or no: for a question that has such an answer. found or not found: when it was to look for or count something. partly: when only a part could be done. could not tell: when the record does not settle it.
Then one to three short sentences: what was found and where, or what was looked at when nothing was found, and what could not be checked. The first of them answers the request.
Use only what the record says, with its numbers as they are. Add no advice, no headings and no lists.'''


def value(word):
    return WORDS.get(word.lower()) or float(word)


def numbers_not_in(text: str, record: str) -> list[str]:
    """The numbers of a text that the record does not have. One with a unit may be rounded; a count must be a count there too."""
    measures, counts = [], set()
    for word, unit in NUMBER.findall(record):
        measures.append(value(word))
        if not unit:
            counts.add(value(word))
    wrong = []
    for word, unit in NUMBER.findall(text):
        digits = len(word.partition('.')[2])
        fits = any(round(m, digits) == value(word) for m in measures) if unit or digits else value(word) in counts
        if not fits:
            wrong.append(word)
    return wrong


def checked(text: str, record: str, found: bool) -> tuple[str, str]:
    """The answer and the words of a report. Raises ValueError with the reason when it cannot be used."""
    first, _, rest = text.strip().partition('\n')
    answer, rest = first.strip(' .*#:').lower(), ' '.join(rest.split())
    if answer not in ANSWERS or not rest:
        raise ValueError('it does not begin with the answer, or says nothing after it')
    if answer == 'found' and not found:
        raise ValueError('it says found, but nothing was found')
    if wrong := numbers_not_in(rest, record):
        raise ValueError(f'these numbers are not in the record: {", ".join(wrong)}')
    return answer, rest


async def worded(model, record: str, found: bool, template: tuple[str, str]) -> tuple[str, str]:
    """The model's report, or the template after two that cannot be used."""
    asked = record
    for _ in range(TRIES):
        try:
            return checked(await model.write(asked), record, found)
        except ValueError as error:
            asked = f'{record}\n\nYour last report could not be used: {error}. Write it again.'
        except RuntimeError:  # the model is gone; the mission still ends with a report
            break
    return template


def described(thing) -> str:
    if isinstance(thing, Photo):
        p = thing.position
        return f'a photo from {placed(p.north, p.east)}, {p.up:.1f} m up'
    return f'{thing.label}, {placed(thing.north, thing.east)}, {thing.height_m:.1f} m tall, {thing.size_m:.1f} m across'


def placed(north, east) -> str:
    return f'{abs(north):.1f} m {"north" if north >= 0 else "south"}, {abs(east):.1f} m {"east" if east >= 0 else "west"}'


def without_minus(text: str) -> str:
    """"9 m west" for "-9 m east": programs put coordinates into sentences as they are."""
    opposite = {'north': 'south', 'south': 'north', 'east': 'west', 'west': 'east'}
    return re.sub(r'(?<![\w.])-(\d+(?:\.\d+)?)( ?(?:m|metres|meters)) (north|south|east|west)\b', lambda f: f'{f[1]}{f[2]} ' + (
        opposite[f[3]] if float(f[1]) else f[3]), text)
