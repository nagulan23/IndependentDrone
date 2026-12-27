"""Score language models as planners on planner_cases.py, against the real Ollama; nothing flies.

Usage, from backend/: ../.venv/bin/python -m checks.planner [--min 0.9] model [model...]
Exits 1 if the first model scores below --min.
"""
import argparse
import asyncio
import sys
import time

from gateway.planner import plan_with

from .planner_cases import CASES, judge


async def score(model):
    good = 0
    started = time.monotonic()
    for say, expected in CASES:
        try:
            wrong = judge(expected, await plan_with(model, say))
        except Exception as error:
            wrong = str(error)
        if wrong:
            print(f'  [{model}] "{say}": {wrong}')
        good += not wrong
    print(f'{model}: {good}/{len(CASES)} right, {(time.monotonic() - started) / len(CASES):.1f} s each')
    return good / len(CASES)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--min', type=float, default=0)
    parser.add_argument('models', nargs='+')
    args = parser.parse_args()
    scores = [await score(model) for model in args.models]
    sys.exit(scores[0] < args.min)


if __name__ == '__main__':
    asyncio.run(main())
