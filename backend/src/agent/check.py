"""One check of what a find really is: the model says what it sees inside an outline, and plain rules decide how far to trust it."""
import re

from contracts.agent import Check

COLOURS = {'red', 'blue', 'green', 'yellow', 'orange', 'purple', 'pink', 'brown', 'black', 'white', 'grey', 'gray', 'silver', 'gold', 'beige', 'tan'}
FILLER = {'a', 'an', 'the', 'my', 'our', 'any', 'some', 'of', 'and', 'or', 'with', 'toy', 'small', 'big', 'large', 'little', 'old', 'new'}
ALIKE = {'gray': 'grey'}


def words(text: str) -> set[str]:
    """The lower-case words of a text, without endings of plurals and without words that name nothing."""
    out = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        word = word[:-1] if len(word) > 3 and word.endswith('s') and not word.endswith('ss') else word
        if word not in FILLER:
            out.add(ALIKE.get(word, word))
    return out


def judged(what: str, name: str, colour: str, answer: str) -> str:
    """'clear' when the name, the colour and the model's yes all fit what was asked for; 'no' when it says no and what it names is
    not that; 'maybe' for everything else, because a yes alone has been wrong while sure of itself (a plain tree for a coconut tree),
    and a name that only nearly fits ("palm tree" for a coconut tree, "truck" for a van) is a reason to look again, not to drop it."""
    wanted = words(what)
    if not wanted:
        return 'maybe'
    given = words(name) | words(colour)
    fits = wanted <= given
    if answer == 'yes' and fits:
        return 'clear'
    if answer == 'no' and not fits:
        return 'no'
    return 'maybe'


def result(what: str, answered: dict) -> Check:
    name, colour, answer = (str(answered.get(k, '')).strip() for k in ('name', 'colour', 'answer'))
    return Check(verdict=judged(what, name, colour, answer), name=name, colour=colour, answer=answer if answer in ('yes', 'no', 'unsure') else 'unsure',
                 reason=str(answered.get('reason', '')).strip())
