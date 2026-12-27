"""Phase 5 check: the real vision model answers questions about saved photos through
POST /api/vision/ask. Nothing flies. scripts/phase5_vision_check.sh runs this.

It must rank the right photos clearly first for every description, never say yes to a wrong
one, and place a box. A cautious "no" to a right photo (MISS) is printed but does not fail:
the simulator's things are simple shapes, and ranking, not the yes, is what the search uses.
"""
import base64
import time

from .harness import api, need, run_check
from .photos import photo, questions, ranking

VAN_IN_SWEEP = {'x': 285, 'y': 228, 'width': 136, 'height': 113}  # the marked box in sweep_frame.jpg


def overlap(a, b):
    w = min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x'])
    h = min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y'])
    both = max(w, 0) * max(h, 0)
    return both / (a['width'] * a['height'] + b['width'] * b['height'] - both)


def ask(name, question, box):
    return api('POST', '/api/vision/ask',
               {'image': base64.b64encode(photo(name)).decode(), 'question': question, 'box': box})


def check():
    problems, answers = [], []
    right = 0
    started = time.monotonic()
    for name, question, about, want in questions():
        r = ask(name, question, False)
        right += r['answer'] == want
        answers.append((about, want, r['likelihood']))
        if want == 'no' and r['answer'] != 'no':
            problems.append(f'{name} taken for {about}')
        print(f"{'ok  ' if r['answer'] == want else 'MISS'} {name}: {about}? {r['answer']} (likelihood {r['likelihood']})")
    for about, low, high, first in ranking(answers):
        print(f'ranking for "{about}": right photos {low} or more, wrong photos {high} or less')
        if not first:
            problems.append(f'"{about}" is not clearly ranked first')
    box = ask('sweep_frame', 'Is there a white van in this picture?', True)['box']
    fit = overlap(box, VAN_IN_SWEEP) if box else 0
    print(f'box for the van in a whole frame: {box}, overlap {fit:.2f}')
    if fit < 0.5:
        problems.append('the box does not fit the van')
    print(f'{right}/{len(answers)} plain yes/no answers right, {time.monotonic() - started:.0f} s in all')
    need(not problems, '; '.join(problems))


if __name__ == '__main__':
    run_check(check, timeout=290, flies=False)
