"""What words mean: which option of a question the user picks, and whether a description fits what is looked for."""
import json
import re

ORDER = ('first', 'second', 'third', 'fourth', 'fifth', 'sixth')
CHOICE_WORDS = r'(?:option|number|no\.?|nr\.?|#|the|picture|it is|it\'s)?'
YES_NO = ['come back', 'stay here']  # "Shall I come back?"

CHOOSE = '''A drone asked its user a question, and the user answered. Decide what the answer means.

Question: {question}
Options:
{options}

The user's answer: "{text}"

"meaning" is the number of the option the answer picks, "new" if the answer tells the drone to do something else that is not one of the options, or "unclear" if it is neither.'''


def CHOOSE_SCHEMA(count):
    return {'type': 'object', 'required': ['meaning'], 'properties': {
        'meaning': {'type': 'string', 'enum': [*(str(n) for n in range(1, count + 1)), 'new', 'unclear']}}}


COMPARE = '''Somebody is looking for: "{wanted}"
A camera saw a thing and described it, without knowing what is looked for, as: "{seen}"

Compare the two, kind and colour. A colour counts only when the one looked for has a colour.
"same": the description says it is what is looked for, in the same or other usual words.
"could be": the description is less exact, or leaves out something that is asked for, so it neither confirms it nor rules it out.
"different": the description names another kind of thing or another colour.'''
COMPARE_SCHEMA = {'type': 'object', 'required': ['answer'], 'properties': {'answer': {'type': 'string', 'enum': ['same', 'could be', 'different']}}}


def compared(answer: str) -> str:
    try:
        found = json.loads(answer)['answer']
    except (ValueError, KeyError, TypeError):
        return 'could be'
    return found if found in ('same', 'different') else 'could be'


def meant(answer: str) -> int | str:
    try:
        meaning = json.loads(answer)['meaning']
    except (ValueError, KeyError, TypeError):
        return 'unclear'
    return int(meaning) if meaning.isdigit() else meaning


def plain(text):
    return re.sub(r'\s+', ' ', re.sub(r"[^\w#' ]", ' ', text)).strip().casefold()


def picked(text: str, options: list[str]) -> int | None:
    """The option, from 1, that the words name outright; None when that takes understanding."""
    said, labels = plain(text), [plain(o) for o in options]
    bare = re.sub(r'^((yes|yeah|no|ok|okay|sure|please|just) )+|( (please|now|thanks|thank you))+$', '', said)  # "yes, come back please"
    for words in (said, bare):
        if words in labels:
            return labels.index(words) + 1
    n = None
    if found := re.fullmatch(rf'{CHOICE_WORDS} ?(\d+)(?:st|nd|rd|th)?(?: one)?', said):
        n = int(found[1])
    elif found := re.fullmatch(rf'(?:the )?({"|".join(ORDER)}|last)(?: one)?', said):
        n = len(options) if found[1] == 'last' else ORDER.index(found[1]) + 1
    elif labels == YES_NO:
        n = 1 if re.fullmatch(r'(yes|yeah|ok|okay|sure)( please)?', said) else 2 if re.fullmatch(r'no( thanks| thank you)?', said) else None
    return n if n and n <= len(options) else None
