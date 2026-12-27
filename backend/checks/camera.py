"""Phase 4 self-check, with text commands and Gazebo's true positions as the reference.

1. Take off and measure a tree, then a taller one, so a fixed answer cannot pass.
2. Land on the pad, then move the pad and do it again from the new spot.
Needs the camera simulation linked to this Mac (scripts/phase4_check.sh does both).
"""
import math
import time

from .harness import api, need, NO_MODEL, on_vm, run_check, wait_for

TOLERANCE = 0.1  # of the true height
TREES_M = (6, 8)
PAD_TOLERANCE_M = 0.3
PROMPT = 'Take off to 5 meters and measure the tree height'


def land_on_pad(step, prompt):
    reply = api('POST', '/api/ai/dispatch', {'prompt': prompt})
    landing = next((r for r in reply['results'] if r['status'] == 'PAD_LANDING_INITIATED'), None)
    need(landing, f'no pad landing: {reply}')
    wait_for('landing', lambda t: not t['isArmed'], 60)
    error = float(on_vm('./phase4_pad.sh --error'))
    start = math.hypot(landing['padNorthMeters'], landing['padEastMeters'])
    print(f'[{step}] "{prompt}": pad was {start:.2f} m away, landed {error:.2f} m from its centre')
    need(error <= PAD_TOLERANCE_M, 'missed the pad')
    need(start >= 1, 'the pad was already below the drone, so this proves nothing')


def verify(step, true_height, m):
    need(m and m['status'] == 'TARGET_MEASURED', f'no measurement: {m}')
    error = abs(m['estimatedHeightMeters'] - true_height)
    print(f"[{step}] true {true_height} m, measured {m['estimatedHeightMeters']} m "
          f"at {m['distanceMeters']} m, confidence {m['confidence']}")
    need(error <= TOLERANCE * true_height, f'off by {error:.2f} m')


def check():
    reply = api('POST', '/api/ai/dispatch', {'prompt': PROMPT})
    print(f'[1] "{PROMPT}" ->', ', '.join(a['tool'] for a in reply['actions']))
    verify(2, TREES_M[0], next((r for r in reply['results'] if r.get('target')), None))

    on_vm(f'./phase4_tree.sh {TREES_M[1]}')
    time.sleep(2)  # let frames of the old tree leave the filter
    verify(3, TREES_M[1], api('POST', '/api/drone/measure'))

    land_on_pad(4, 'Land on the pad')
    on_vm('./phase4_pad.sh -0.5 0.5')
    land_on_pad(5, 'Take off to 4 meters and land on the pad')


if __name__ == '__main__':
    run_check(check, timeout=190, env=NO_MODEL)
