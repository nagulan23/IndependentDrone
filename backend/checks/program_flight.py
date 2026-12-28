"""One request flown for real: the model writes the program, the sandbox runs it, the drone flies it over the phase 14 scene
and the model looks at the photos. Shows that the pieces of phases 12 to 15 fit; a try-out, not a gate.

`python -m checks.program_flight ["request"]`. Needs the simulation with the phase 14 scene, linked to PX4.
"""
import asyncio
import json
import math
import sys
import time

from agent.drone import DroneClient
from agent.model import LocalModel
from agent.runtime import Runtime
from agent.sandbox import Sandbox
from agent.writing import first_summary, write_program

from .harness import api, need, NO_MODEL, on_vm, run_check, wait_for
from .programs import HOME

REQUEST = 'Search the area from 11 to 19 m north and from 1 to 10 m east for a red toy car and tell me where it is.'


async def mission(request):
    model, drone = LocalModel(), DroneClient()
    runtime = Runtime(drone, model, tell=lambda text: print(f'    says: {text}'))
    state = await drone.state()
    began = time.monotonic()
    async with drone.in_touch(), Sandbox() as sandbox:
        written = await write_program(model, sandbox, first_summary(request, state, HOME), state.limits, state.position)
        need(written.decision, f'no program was fit to fly: {[wrong for _, wrong in written.tries]}')
        print(f'    {written.decision.description}\n    written in {time.monotonic() - began:.0f} s, {len(written.tries)} tries:')
        print('        ' + written.decision.program.replace('\n', '\n        ').rstrip())
        began, model.seconds = time.monotonic(), []
        result = await sandbox.run(written.decision.program, runtime)
    print(f'    {len(result.calls)} skill calls in {time.monotonic() - began:.0f} s, {len(model.seconds)} looks by the model '
          f'({max(model.seconds, default=0):.1f} s at most)')
    print(f'    {result.event.kind}: {result.event.note}')
    return result


def fly(request):
    truth = json.loads(on_vm('./phase14_objects.sh truth'))
    api('POST', '/api/drone/takeoff', {'altitude': 5})
    time.sleep(1)
    wait_for('5 m', lambda t: t['relativeAltitudeMeters'] > 4.5 and t['flightMode'] == 'HOLD', 60)
    try:
        result = asyncio.run(mission(request))
    finally:
        api('POST', '/api/drone/rtl')
    need(result.event.kind == 'done', 'the program did not come to an answer')
    for s in result.findings.evidence:
        off, label = min((math.hypot(s.north - o['north'], s.east - o['east']), o['label']) for o in truth['objects'])
        print(f'    "{s.label}" at {s.north:.2f} N {s.east:.2f} E is {off:.2f} m from the {label}')
    if request == REQUEST:
        car = next(o for o in truth['objects'] if o['label'] == 'red toy car')
        need(any(math.hypot(s.north - car['north'], s.east - car['east']) < .5 for s in result.findings.evidence),
             'the red toy car was not found within 0.5 m')


if __name__ == '__main__':
    wanted = ' '.join(sys.argv[1:]) or REQUEST
    run_check(lambda: fly(wanted), timeout=600, env=NO_MODEL)
