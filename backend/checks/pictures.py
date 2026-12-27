"""Phase 10 self-check, pictures: while the drone flies a sweep, so that every vision node is at
work, count the share of the camera's pictures that reaches each of them.

Needs the camera simulation linked to this Mac (scripts/phase10_check.sh does both).
"""
import subprocess
import threading
import time

import httpx

from .harness import api, need, NO_MODEL, run_check, wait_for

PAD = 'http://192.168.64.3:8091/pad'
AREA = {'north_min': 5, 'north_max': 45, 'east_min': -10, 'east_max': 10}
COUNT = ('source ~/IndependentDrone/simulation/phase1_env.sh; source_ros; '
         'timeout 40 ros2 run drone_companion picture_check --search')


def height_known():
    return httpx.get(PAD, trust_env=False).json().get('height_meters') is not None


def check():
    # The vision nodes learn the ground's level only while the drone stands on it.
    for _ in range(30):
        if height_known():
            break
        time.sleep(1)
    else:
        raise RuntimeError('the vision nodes do not know their height')
    api('POST', '/api/ai/dispatch', {'prompt': 'Take off to 6 meters'})
    wait_for('climb', lambda t: t['relativeAltitudeMeters'] >= 5.5, 30)

    # The sweep answers when it ends; it takes longer than the count, and Land ends it.
    ended = []

    def sweep():
        try:
            ended.append(api('POST', '/api/drone/search', {'colour': 'red', 'area': AREA, 'altitude': 6})['status'])
        except Exception as error:
            ended.append(error)
    threading.Thread(target=sweep, daemon=True).start()
    time.sleep(4)
    need(not ended, f'the sweep ended early: {ended}')
    try:
        counted = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm', COUNT],
                                 timeout=50, stdout=subprocess.PIPE, text=True)
        print(counted.stdout.strip())
        need(counted.returncode == 0, 'pictures were lost')
    finally:
        api('POST', '/api/drone/land')
    wait_for('landing', lambda t: not t['isArmed'], 40)
    print('landed')


if __name__ == '__main__':
    run_check(check, timeout=150, env=NO_MODEL)
