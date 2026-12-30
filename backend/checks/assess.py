"""Scores the one check of a find (`Eyes.check`) on saved photos whose truth is known; nothing flies, it needs Ollama or a cloud model.

`python -m checks.assess <folder> [model]`. The folder holds the photos and `cases.json`:
`[{"photo": "palm.jpg", "box": [x1, y1, x2, y2], "what": "coconut tree", "is": true, "size_m": 6.7}, ...]` (boxes in pixels; "is" says
whether the thing in the box truly is what is asked for). `test_photos/finds` has 31 finds from the simulator, `paste_*` put together
from parts of its photos; "tuned_on" marks those the question and the rule were made with. It fails when a thing that is not it comes out as a clear match, or when fewer than
`ENOUGH` of the true ones do. `--plain` asks without the outline, to compare.
"""
import asyncio
import json
from pathlib import Path
import statistics
import sys

from dotenv import load_dotenv

from agent.eyes import Eyes
from agent.model import LocalModel

ENOUGH = .6  # of the true things that must come out as clear matches: the rest are looked at again, which costs time and nothing else


class Saved:
    def __init__(self, box):
        self.box = box

    def best(self, id):
        return {'box': self.box, 'photo': '0'}


class Thing:
    photo, id, recess_m = '0', 0, None

    def __init__(self, size_m):
        self.size_m = size_m


async def score(folder: Path, name, outline=True):
    model = LocalModel(name)
    rows, failed = [], []
    for case in json.loads((folder / 'cases.json').read_text()):
        eyes = Eyes(None, model)
        eyes.pictures['0'] = (folder / case['photo']).read_bytes()
        eyes.sightings = Saved(case['box'])
        if not outline:
            eyes._close_up = lambda s, seen=None, outline=False, bare=eyes._close_up: bare(s, seen, False)
        try:
            check = await eyes.check(case['what'], Thing(case['size_m']))
        except RuntimeError as error:
            failed.append(f"{case['photo']}: {error}")
            continue
        rows.append((case, check))
        bad = check.verdict == 'clear' and not case['is']
        print(f"  {'FAIL' if bad else 'ok  '} {case['photo']} asked for '{case['what']}' (is it: {case['is']}): {check.verdict}; "
              f"named '{check.name}', '{check.colour}', said {check.answer}")
        if bad:
            failed.append(f"{case['photo']}: a clear match for something that is not a {case['what']}")
    true = [c for case, c in rows if case['is']]
    clear = sum(c.verdict == 'clear' for c in true)
    dropped = [case['photo'] for case, c in rows if case['is'] and c.verdict == 'no']
    print(f'  of {len(true)} true things: {clear} clear, {sum(c.verdict == "maybe" for c in true)} maybe, {len(dropped)} dropped {dropped}')
    print(f'  of {len(rows) - len(true)} wrong things: {sum(c.verdict == "no" for case, c in rows if not case["is"])} dropped, '
          f'{sum(c.verdict == "maybe" for case, c in rows if not case["is"])} maybe')
    if model.seconds:
        print(f'  {model.eyes}: {len(model.seconds)} calls, {statistics.median(model.seconds):.1f} s in the middle, {max(model.seconds):.1f} s at most')
    if true and clear < ENOUGH * len(true):
        failed.append(f'only {clear} of {len(true)} true things were clear matches (needed {ENOUGH:.0%})')
    if dropped:
        failed.append(f'true things dropped: {dropped}')
    return failed


def main():
    load_dotenv('.env')
    sys.stdout.reconfigure(line_buffering=True)
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    failed = asyncio.run(score(Path(args[0]), args[1] if len(args) > 1 else None, '--plain' not in sys.argv))
    print(f'FAIL: {failed}' if failed else 'PASS')
    sys.exit(bool(failed))


if __name__ == '__main__':
    main()
