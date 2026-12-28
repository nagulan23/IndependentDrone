"""Programs that misbehave, each stopped inside its limit, and one that is saved and goes on in another process.

Usage, from backend/: ../.venv/bin/python -m checks.hostile_programs. No model, nothing flies, about 5 s.
"""
import asyncio
import json
import subprocess
import sys
import time

from agent.sandbox import Sandbox
from contracts.agent import Budgets, Event, Point
from contracts.fakes import FakeSkills

BUDGETS = Budgets()  # the design's: 2 s of computing, 32 MB, 150 skill calls
# (what it is, program, what the reason must say, longest it may take in seconds)
HOSTILE = [
    ('endless loop', 'while True:\n    pass', 'time limit', BUDGETS.program_compute_s + .5),
    ('endless loop that catches everything', 'while True:\n    try:\n        while True:\n            pass\n    except BaseException:\n        pass',
     'time limit', BUDGETS.program_compute_s + .5),
    ('memory hog', 'hoard = []\nwhile True:\n    hoard.append("a" * 100000)', 'memory limit', 1),
    ('file read', 'done(open("/etc/passwd").read(), [], [])', 'not: open /etc/passwd', 1),
    ('import of socket', 'import socket\nsocket.create_connection(("192.168.64.3", 8100))', 'not: import socket', 1),
    ('endless skill calls', 'while True:\n    try:\n        look()\n    except Exception:\n        pass', 'more than 150 skill calls', 1),
]
GO_ON = '''
import asyncio, sys
from agent.sandbox import Sandbox
from contracts.fakes import FakeSkills
async def main():
    async with Sandbox() as sandbox:
        print((await sandbox.resume(sys.stdin.read(), FakeSkills())).model_dump_json())
asyncio.run(main())
'''


async def main():
    good = True

    def report(ok, what, note):
        nonlocal good
        good &= ok
        print(f'{"ok   " if ok else "WRONG"} {what}: {note}')

    async with Sandbox(BUDGETS) as sandbox:
        for what, program, reason, longest in HOSTILE:
            began = time.monotonic()
            result = await sandbox.run(program, FakeSkills())
            took = time.monotonic() - began
            report(result.event.kind == 'error' and reason in result.event.note and took <= longest, what,
                   f'{result.event.note} ({took:.2f} s)')
        skills = FakeSkills()
        wrong = await sandbox.check('fnd("red car")')
        report(any('fnd' in w for w in wrong) and not skills.calls, 'misspelled skill', wrong)

        skills = FakeSkills([Point(north=1, east=1, up=0)] * 3)
        program = 'total = 0\nfor thing in find("car"):\n    total += thing.id\n    move(1, 0, 0)\ndone(f"total {total}", [], [])'
        event = Event(at=0, kind='battery_low', note='')
        paused = await sandbox.run(program, skills, pause=lambda: event if len(skills.calls) == 2 else None)
        other = subprocess.run([sys.executable, '-c', GO_ON], input=paused.saved, capture_output=True, text=True, timeout=30)
        ended = json.loads(other.stdout)['event'] if other.returncode == 0 else {'note': other.stderr[-300:]}
        report(ended['note'] == 'total 6', 'saved in the middle of its loop, resumed in another process',
               f'{len(paused.saved)} bytes, {ended["note"]}')
    sys.exit(not good)


if __name__ == '__main__':
    asyncio.run(main())
