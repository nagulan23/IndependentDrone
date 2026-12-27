"""Score vision models on the saved photos: how well the right photos outrank the wrong ones
(what the search relies on), the plain yes/no answers, and the time per question. Nothing flies.

Usage, from backend/: OLLAMA_THINK=false ../.venv/bin/python -m checks.bakeoff_vision model [model...]
"""
import asyncio
import os
import sys
import time

from gateway.vision import ask_vision

from .photos import photo, questions, ranking


async def score(model):
    os.environ['VISION_MODEL'] = model
    answers = []
    right = unsure = 0
    started = time.monotonic()
    try:
        for name, question, about, want in questions():
            r = await ask_vision(photo(name), question, want_box=False)
            right += r['answer'] == want
            unsure += r['answer'] == 'unsure'
            answers.append((about, want, r['likelihood']))
    except RuntimeError as error:
        print(f'{model}: FAILED {error}')
        return
    seconds = (time.monotonic() - started) / len(answers)
    rows = list(ranking(answers))
    for about, low, high, first in rows:
        print(f'  [{model}] "{about}": right photos >= {low}, wrong photos <= {high} {"ranked" if first else "NOT RANKED"}')
    print(f'{model}: ranked {sum(r[3] for r in rows)}/{len(rows)}, plain answers {right}/{len(answers)} right '
          f'({unsure} unsure), {seconds:.1f} s each')


async def main():
    for model in sys.argv[1:]:
        await score(model)


if __name__ == '__main__':
    asyncio.run(main())
