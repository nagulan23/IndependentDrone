"""Score a model on writing programs, with the real model and the stand-in drone; nothing flies.

Usage, from backend/: ../.venv/bin/python -m checks.programs [--min 19] [--others | --second | --third | --unseen | --pairs] [--runs 3] [--min-asks 8] [--only 3,7] [--save FOLDER] [model]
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

from dotenv import load_dotenv

from agent.model import agent_model, LocalModel
from agent.sandbox import Sandbox
from agent.writing import first_summary, write_program
from contracts.agent import Limits, Point, State
from gateway import cloud

from .program_cases import asks_there, Garden, IN_THE_AIR, OTHERS, PAIRS, PROGRAMS, SECOND, SHOULD_ASK, THIRD, UNSEEN

HOME = (47.397971, 8.546164)  # where the simulated drone starts
LIMITS = Limits(**json.loads((Path(__file__).parents[2] / 'simulation/worlds/companion.limits.json').read_text()))
GROUND = State(battery_percent=95, minutes_left=14, flying=False, position=Point(north=0, east=0, up=0), limits=LIMITS)
AIR = GROUND.model_copy(update={'flying': True, 'position': Point(north=9, east=-6, up=8)})


def swap_gb():
    try:
        return float(re.search(r'used = ([\d.]+)M', subprocess.check_output(['sysctl', 'vm.swapusage'], text=True))[1]) / 1024
    except (OSError, subprocess.CalledProcessError):
        return 0.0  # not a Mac


def in_garden(things, answer):
    def wrong(said, drone):
        if missed := [t for t in things if not any(re.search(rf'\b{t}\b', what.lower()) for what, *_ in drone.searched)]:
            return f'it does not search for {" or ".join(missed)}; it says "{said}"'
        return None if re.search(answer, re.sub(r' than (the|a) \w+', '', said), re.I) else f'it says "{said}"'
    return wrong


async def main():
    load_dotenv('.env')
    parser = argparse.ArgumentParser()
    parser.add_argument('--min', type=int, default=0)
    parser.add_argument('--others', action='store_true')
    parser.add_argument('--second', action='store_true')
    parser.add_argument('--third', action='store_true')
    parser.add_argument('--unseen', action='store_true')
    parser.add_argument('--pairs', action='store_true')
    parser.add_argument('--runs', type=int, default=1)
    parser.add_argument('--min-asks', type=int, default=0)
    parser.add_argument('--only', type=lambda s: [int(n) for n in s.split(',')])
    parser.add_argument('--save', type=Path)
    parser.add_argument('model', nargs='?', default=agent_model())
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    cases = [(s, in_garden(things, answer)) for s, things, answer in PAIRS] if args.pairs else [(s, None) for s in OTHERS] if args.others else SECOND if args.second else THIRD if args.third else UNSEEN if args.unseen else PROGRAMS
    chosen = [(n, *case) for n, case in enumerate(cases, 1) if not args.only or n in args.only] * args.runs
    model, swap, began = LocalModel(args.model), swap_gb(), time.monotonic()
    fit = right = first = asks = should = errors = 0
    async with Sandbox() as sandbox:
        for n, sentence, expected in chosen:
            started = time.monotonic()
            start = AIR if sentence in IN_THE_AIR else GROUND
            try:
                written = await write_program(model, sandbox, first_summary(sentence, start, HOME), start)
            except RuntimeError as error:  # a cloud model that is out of calls, or an answer cut short
                print(f'{n:3} ERROR {sentence[:70]}\n      {error}')
                errors += 1
                if errors == 3:
                    print('      three errors: giving up')
                    break
                continue
            took = time.monotonic() - started
            if not written.decision:
                wrong = 'not fit to fly'
            elif args.pairs:
                drone = Garden(LIMITS, start=start)
                result = await sandbox.run(written.decision.program, drone)
                wrong = expected(result.event.note, drone)
                print(f'      in the garden: {result.event.kind}: {result.event.note}')
            else:
                wrong = expected and expected(*written.rehearsals[:2])
            fit += bool(written.decision)
            first += bool(written.decision) and len(written.tries) == 1
            right += not wrong
            unasked = None
            if sentence in SHOULD_ASK:
                should += 1
                unasked = asks_there(written.rehearsals) if written.decision else 'not fit to fly'
                asks += not unasked
            print(f'{n:3} {"ok   " if not wrong else "WRONG"} {len(written.tries)} tries {took:5.1f} s  {sentence[:70]}'
                  + (f'\n      {wrong}' if wrong else '') + (f'\n      the end: {unasked}' if unasked else ''))
            for _, problems in written.tries:
                for problem in problems[:3]:
                    print(f'      - {problem[:220]}')
            if args.save:
                args.save.mkdir(parents=True, exist_ok=True)
                (args.save / f'{"pair" if args.pairs else "other" if args.others else "second" if args.second else "third" if args.third else "unseen" if args.unseen else "case"}_{n:02}.txt').write_text(sentence + '\n\n' + '\n\n'.join(
                    f'{d.description}\n---\n{d.program}' + '\n'.join(p) if d else '\n'.join(p) for d, p in written.tries))
    calls = model.seconds or [0]
    if cloud.waits:
        print(f'{len(cloud.waits)} calls were refused for a while (HTTP {", ".join(sorted({str(status) for _, status, _ in cloud.waits}))}), '
              f'{sum(wait for *_, wait in cloud.waits):.0f} s of waiting, not counted in the seconds of a call.')
    print(f'{args.model}: {fit}/{len(chosen)} fit to fly ({first} at the first try)'
          + ('' if args.others else f', {right}/{len(chosen)} of them all do what was asked')
          + (f', {asks}/{should} ask at the thing whether to come back' if should else '')
          + f'. {len(calls)} calls, {statistics.median(calls):.1f} s in the middle, {max(calls):.1f} s at most, '
          f'{(time.monotonic() - began) / len(chosen):.0f} s a sentence. Swap {swap:.1f} GB before, {swap_gb():.1f} GB after.')
    sys.exit(right < args.min or asks < args.min_asks)


if __name__ == '__main__':
    asyncio.run(main())
