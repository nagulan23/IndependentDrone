"""Score a model on writing programs, with the real Ollama and the stand-in drone; nothing flies.

Usage, from backend/: ../.venv/bin/python -m checks.programs [--min 19] [--others | --second | --unseen] [--only 3,7] [--save FOLDER] [model]
Exits 1 when fewer than --min of the 20 sentences give a program that passes rehearsal and does what was asked.
"""
import argparse
import asyncio
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time

from agent.model import agent_model, LocalModel
from agent.sandbox import Sandbox
from agent.writing import first_summary, write_program
from contracts.agent import Limits, Point, State

from .program_cases import IN_THE_AIR, OTHERS, PROGRAMS, SECOND, UNSEEN

HOME = (47.397971, 8.546164)  # where the simulated drone starts
LIMITS = Limits(**json.loads((Path(__file__).parents[2] / 'simulation/worlds/companion.limits.json').read_text()))
GROUND = State(battery_percent=95, minutes_left=14, flying=False, position=Point(north=0, east=0, up=0), limits=LIMITS)
AIR = GROUND.model_copy(update={'flying': True, 'position': Point(north=9, east=-6, up=8)})


def swap_gb():
    return float(re.search(r'used = ([\d.]+)M', subprocess.check_output(['sysctl', 'vm.swapusage'], text=True))[1]) / 1024


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--min', type=int, default=0)
    parser.add_argument('--others', action='store_true')
    parser.add_argument('--second', action='store_true')
    parser.add_argument('--unseen', action='store_true')
    parser.add_argument('--only', type=lambda s: [int(n) for n in s.split(',')])
    parser.add_argument('--save', type=Path)
    parser.add_argument('model', nargs='?', default=agent_model())
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    cases = [(s, None) for s in OTHERS] if args.others else SECOND if args.second else UNSEEN if args.unseen else PROGRAMS
    chosen = [(n, *case) for n, case in enumerate(cases, 1) if not args.only or n in args.only]
    model, swap, began = LocalModel(args.model), swap_gb(), time.monotonic()
    fit = right = first = 0
    async with Sandbox() as sandbox:
        for n, sentence, expected in chosen:
            started = time.monotonic()
            start = AIR if sentence in IN_THE_AIR else GROUND
            written = await write_program(model, sandbox, first_summary(sentence, start, HOME), start)
            took = time.monotonic() - started
            wrong = 'not fit to fly' if not written.decision else expected and expected(*written.rehearsals[:2])
            fit += bool(written.decision)
            first += bool(written.decision) and len(written.tries) == 1
            right += not wrong
            print(f'{n:3} {"ok   " if not wrong else "WRONG"} {len(written.tries)} tries {took:5.1f} s  {sentence[:70]}'
                  + (f'\n      {wrong}' if wrong else ''))
            for _, problems in written.tries:
                for problem in problems[:3]:
                    print(f'      - {problem[:220]}')
            if args.save:
                args.save.mkdir(parents=True, exist_ok=True)
                (args.save / f'{"other" if args.others else "second" if args.second else "unseen" if args.unseen else "case"}_{n:02}.txt').write_text(sentence + '\n\n' + '\n\n'.join(
                    f'{d.description}\n---\n{d.program}' + '\n'.join(p) if d else '\n'.join(p) for d, p in written.tries))
    calls = model.seconds
    print(f'{args.model}: {fit}/{len(chosen)} fit to fly ({first} at the first try)'
          + ('' if args.others else f', {right}/{len(chosen)} of them all do what was asked')
          + f'. {len(calls)} calls, {statistics.median(calls):.1f} s in the middle, {max(calls):.1f} s at most, '
          f'{(time.monotonic() - began) / len(chosen):.0f} s a sentence. Swap {swap:.1f} GB before, {swap_gb():.1f} GB after.')
    sys.exit(right < args.min)


if __name__ == '__main__':
    asyncio.run(main())
