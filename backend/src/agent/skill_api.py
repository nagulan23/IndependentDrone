"""The skills as a program sees them, made from `contracts.agent.Skills`, so there is one definition.

STUBS is what a program is type-checked against. LIST is the same for the model to read, not written as Python: shown
definitions, a small model copies them into its program. PRELUDE is the code that runs in the sandbox before the program:
plain classes for the types, and one function for each skill that hands the call to the Mac.
"""
import inspect
import math
import types
from typing import Annotated, Any, get_args, get_origin, get_type_hints, Literal, NoReturn, Union

from contracts import agent
from contracts.agent import Blocked, LimitReached, Lost, Message, SkillError, Skills, TooDark
from pydantic import TypeAdapter
from pydantic_core import PydanticUndefined
from pydantic_monty import MontyClassProxy

# The sandbox has no classes of errors of its own, so ours borrow the names of file errors, which nothing else can raise:
# a program that touches a file is ended, not answered.
ERRORS = {SkillError: 'OSError', Blocked: 'NotADirectoryError', LimitReached: 'IsADirectoryError',
          TooDark: 'FileNotFoundError', Lost: 'FileExistsError'}

TYPES = [agent.Point, agent.Heading, agent.Tilt, agent.View, agent.SeenFrom, agent.Photo, agent.Sighting, agent.Verdict,
         agent.Search, agent.Area, agent.Reply, agent.Limits, agent.State]
NOTES = {
    'Point': 'metres from the start: south and west are negative, up is the height',
    'Heading': '0 is north, 90 is east',
    'Tilt': '0 is level, -90 straight down',
    'Sighting': 'one thing that was found, all in metres; up is the height of its middle and top_m the level of its top, both above the start (to fly over it: higher than top_m); height_m is how tall it stands above the ground at its foot; size_m its larger side; '
                'recess_m over 0.3 is an opening one can see into, None is unknown; cut_off: only part of it was in the photo',
    'Photo': 'comes only from look()',
    'Area': 'the corners, in order',
}
# Left out of the list the model reads, to keep it short; a program may still use them.
UNLISTED = {'Limits': None, 'SeenFrom': None, 'State': {'limits'}, 'Photo': {'id', 'taken_at', 'width', 'height'}, 'Sighting': {'id', 'photo', 'seen_from'}}


def spell(hint):
    """A type as it is written in a program."""
    origin, args = get_origin(hint), get_args(hint)
    if origin is Annotated:
        return spell(args[0])
    if origin in (Union, types.UnionType):
        return ' | '.join(spell(a) for a in args)
    if origin is Literal:
        return f'Literal[{", ".join(map(repr, args))}]'
    if origin in (list, tuple):
        return f'{origin.__name__}[{", ".join(spell(a) for a in args)}]'
    return {type(None): 'None', NoReturn: 'NoReturn'}.get(hint) or hint.__name__


def fields(model):
    """(name, type, default as code or None) of each field; those without a default come first, as a dataclass needs."""
    for name, field in sorted(model.model_fields.items(), key=lambda f: f[1].default is not PydanticUndefined):
        default = None if field.default is PydanticUndefined else repr(field.default)
        if isinstance(field.default, list):
            default = f'field(default_factory=lambda: {default})'
        yield name, spell(field.annotation), default


SKILLS = {name: (inspect.signature(f), get_type_hints(f, include_extras=True), ' '.join(inspect.getdoc(f).split()))
          for name, f in vars(Skills).items() if inspect.isfunction(f) and not name.startswith('_')}
READERS = {name: {p: TypeAdapter(hints[p]) for p in signature.parameters if p != 'self'}
           for name, (signature, hints, _) in SKILLS.items()}


def takes_one(skill, name):
    hint = spell(SKILLS[skill][1][name])
    return 'Sighting' in hint and 'list[' not in hint


def head(name, typed, lists=False):
    signature, hints, _ = SKILLS[name]
    out = []
    for p in signature.parameters.values():
        if p.name != 'self':
            default = '' if p.default is p.empty else f'={p.default!r}'
            more = ' | list[Sighting]' if lists and takes_one(name, p.name) else ''
            out.append(p.name + (f': {spell(hints[p.name])}{more}' if typed else '') + default)
    return f'def {name}({", ".join(out)})' + (f' -> {spell(hints["return"])}' if typed else '') + ':'


def stubs():
    """Lists that a skill takes are sequences here: a list of views is then also a list of views and words."""
    lines = ['from collections.abc import Sequence', 'from dataclasses import dataclass, field', 'from typing import Literal, NoReturn', '']
    for model in TYPES:
        lines += ['@dataclass', f'class {model.__name__}:']
        lines += [f'    {name}: {hint}' + (f' = {default}' if default else '') for name, hint, default in fields(model)]
    lines += ['class SkillError(Exception): ...']
    lines += [f'class {error.__name__}(SkillError): ...' for error in ERRORS if error is not SkillError]
    for name in SKILLS:
        taken, arrow, given = head(name, typed=True, lists=True).partition(' -> ')
        lines.append(taken.replace('list[', 'Sequence[') + arrow + given + ' ...')
    return '\n'.join(lines) + '\n'


def listing():
    lines = ['Skills:']
    for name, (_, _, doc) in SKILLS.items():
        lines.append(f'- {head(name, typed=True)[4:-1]}: {doc}'.replace(' -> None', '').replace('NoReturn', 'ends the program'))
    lines += ['', 'Types:']
    for model in TYPES:
        unlisted = UNLISTED.get(model.__name__, ())
        if unlisted is None:
            continue
        note = NOTES.get(model.__name__)
        lines.append(f'- {model.__name__}({", ".join(f"{n}: {t}" for n, t, _ in fields(model) if n not in unlisted)})' + (f': {note}' if note else ''))
    lines += ['', 'Errors, all of them a SkillError; str(error) says why the skill could not finish. One that is not caught ends the program:',
              '- Blocked: something is in the way. From skills that fly.',
              '- LimitReached: too far or battery low, from skills that fly; too many photos or too small an object, from sweep(); '
              'too little ground seen, from area().',
              '- TooDark: from find(). Lost: no contact or position, or not in the air, from skills that fly or take a photo.']
    return '\n'.join(lines) + '\n'


def prelude():
    lines = ['from dataclasses import dataclass, field']
    for model in TYPES:
        lines += ['@dataclass', f'class {model.__name__}:']
        lines += [f'    {name}: object' + (f' = {default}' if default else '') for name, _, default in fields(model)]
    lines.append('_types = {' + ', '.join(f"'{m.__name__}': {m.__name__}" for m in TYPES) + '}')
    lines += [f'{error.__name__} = {name}' for error, name in ERRORS.items()]
    lines.append('''
def _made(value):
    if isinstance(value, list):
        return [_made(v) for v in value]
    if isinstance(value, dict):
        return _types[value['_type']](**{k: _made(v) for k, v in value.items() if k != '_type'})
    return value
''')
    for name in SKILLS:
        given = ', '.join(f"'{p}': {p}" for p in READERS[name])
        lines += [head(name, typed=False), f"    return _made(_call('{name}', {{{given}}}))"]
    return '\n'.join(lines) + '\n'


def packed(value):
    """An answer of a skill as the prelude's `_made` takes it."""
    if isinstance(value, Message):
        return {'_type': type(value).__name__, **{name: packed(getattr(value, name)) for name in type(value).model_fields}}
    return [packed(v) for v in value] if isinstance(value, (list, tuple)) else value


def unpacked(value) -> Any:
    """What a program handed over, with the contract's types in place of the sandbox's."""
    if isinstance(value, MontyClassProxy):
        model = next((m for m in TYPES if m.__name__ == value.name), None)
        if not model:
            raise ValueError(f'a skill does not take a {value.name}')
        return model.model_validate({k: unpacked(v) for k, v in value.attributes.items()})
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError('a number is not finite')
    return type(value)(unpacked(v) for v in value) if isinstance(value, (list, tuple)) else value


def one_thing(skill, name, value):
    """A list given where one sighting belongs stands for its surest one: small models mix the two up, and mean this."""
    if not takes_one(skill, name) or not isinstance(value, list):
        return value
    if not value:
        raise ValueError(f'{skill} was given an empty list; use it only after `if` has shown that something was found')
    return max(value, key=lambda thing: thing.confidence) if all(isinstance(v, agent.Sighting) for v in value) else value


def arguments(skill, given):
    """The arguments of a call, checked against the contract. Raises ValueError."""
    if skill not in READERS:
        raise ValueError('there is no such skill')
    if set(given) != set(READERS[skill]):
        raise ValueError(f'{skill} takes {", ".join(READERS[skill])}')
    return {name: reader.validate_python(one_thing(skill, name, unpacked(given[name]))) for name, reader in READERS[skill].items()}


STUBS, LIST, PRELUDE = stubs(), listing(), prelude()
