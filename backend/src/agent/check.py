"""One check of what a find really is: the model says what it sees inside an outline, and plain rules decide how far to trust it."""
import re

from contracts.agent import Check

FILLER = {'a', 'an', 'the', 'my', 'our', 'any', 'some', 'of', 'and', 'or', 'with', 'toy', 'small', 'big', 'large', 'little', 'old', 'new'}
ALIKE = {'gray': 'grey'}
COLOURS = {'red', 'blue', 'green', 'yellow', 'orange', 'purple', 'pink', 'brown', 'black', 'white', 'grey', 'silver', 'gold'}
SMALL_COPY, SMALL_COPY_M = {'toy', 'miniature', 'mini'}, 1.0  # words for a small copy of something, and the most one measures across


def words(text: str) -> set[str]:
    """The lower-case words of a text, without endings of plurals and without words that name nothing."""
    out = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        word = word[:-1] if len(word) > 3 and word.endswith('s') and not word.endswith('ss') else word
        if word not in FILLER:
            out.add(ALIKE.get(word, word))
    return out


def fits(what: str, name: str, colour: str) -> bool:
    """Whether every word asked for is in what the model called the thing."""
    return words(what) <= words(name) | words(colour)


def small_enough(what: str, size_m: float | None) -> bool:
    """The model calls a full-size car a toy car when that is what is asked for; the measured size does not."""
    return size_m is None or size_m <= SMALL_COPY_M or not SMALL_COPY & set(re.findall('[a-z]+', what.lower()))


def judged(what: str, name: str, colour: str, answer: str, meaning: str = '', size_m: float | None = None) -> str:
    """'clear' when the model says yes and what it called the thing says the same: every word fits, or `meaning`, the comparison of the
    two, is 'same' ("sphere" for a ball). 'no' when it says no and its words are not that either. 'no' too when the colour it names is another than the colour asked for. 'maybe' for everything else, because
    a yes alone has been wrong while sure of itself (a plain tree for a coconut tree)."""
    if not words(what):
        return 'maybe'
    asked, seen = words(what) & COLOURS, (words(colour) | words(name)) & COLOURS
    if asked and seen and not asked & seen:
        return 'no'  # it names a colour and not the one asked for: another look from another side does not change that
    alike = meaning == 'same' or fits(what, name, colour)
    if answer == 'yes' and alike:
        return 'clear' if small_enough(what, size_m) else 'no'  # a full-size car is no toy car, and no side shows it to be one
    if answer == 'no' and not alike:
        return 'no'
    return 'maybe'


def result(what: str, answered: dict, meaning: str = '', size_m: float | None = None) -> Check:
    name, colour, answer = (str(answered.get(k, '')).strip() for k in ('name', 'colour', 'answer'))
    return Check(verdict=judged(what, name, colour, answer, meaning, size_m), name=name, colour=colour,
                 answer=answer if answer in ('yes', 'no', 'unsure') else 'unsure', reason=str(answered.get('reason', '')).strip())
