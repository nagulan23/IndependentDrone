"""Phase 4 gimbal check, with text commands and Gazebo's true positions as the reference.

1. Pointing the gimbal from the Mac moves the camera.
2. "Find the red car and hover over it": the car is behind the drone, so the gimbal
   has to search. It must end up about 5 m above the car.
3. The car drives away at 1 m/s and the drone follows.
Needs the camera simulation linked to this Mac (scripts/phase4_gimbal_check.sh does both).
"""
from concurrent.futures import ThreadPoolExecutor
import math
import time

from .harness import api, need, NO_MODEL, numbers_on_vm, on_vm, run_check, wait_for

HOVER_TOLERANCE_M = 0.6
FOLLOW_TOLERANCE_M = 2.5  # the car drives at 1 m/s; a drone left behind drifts past 7 m
ALTITUDE_M = 5


def truth():
    """The drone's heading in degrees, and its distance from the car."""
    dx, dy, yaw, cx, cy = numbers_on_vm('./phase4_car.sh --truth')
    return yaw, math.hypot(cx - dx, cy - dy)


def check():
    # 1. The gimbal answers the ground.
    api('POST', '/api/drone/gimbal', {'pitch': -45, 'yaw': 20})
    print('[1] gimbal command accepted')

    # 2. Find the car, which starts behind the drone.
    start_yaw, start_distance = truth()
    reply = api('POST', '/api/ai/dispatch',
                {'prompt': f'Take off to {ALTITUDE_M} meters and find the red car and hover over it'})
    need(any(r['status'] == 'HOVERING_OVER_CAR' for r in reply['results']), f'no hover result: {reply}')
    yaw, distance = truth()
    altitude = api('GET', '/api/drone/telemetry')['relativeAltitudeMeters']
    print(f'[2] hovering {distance:.2f} m from the car (true), {altitude:.1f} m up; '
          f'the car started {start_distance:.1f} m away')
    need(distance <= HOVER_TOLERANCE_M, 'not over the car')
    need(abs(altitude - ALTITUDE_M) <= 1, 'wrong altitude')
    need(start_distance >= 8, 'the car started too close to prove a search')
    print(f'    heading changed {abs((yaw - start_yaw + 180) % 360 - 180):.0f} degrees on the way')

    # 3. The car drives off; the drone follows.
    on_vm('./phase4_car.sh --drive 0 1 40')
    time.sleep(1)
    with ThreadPoolExecutor() as pool:  # following ends well after the samples below
        follow = pool.submit(api, 'POST', '/api/drone/hover-over-car', {'altitude': ALTITUDE_M, 'followSeconds': 20})
        time.sleep(6)  # allow the first catch-up
        errors = []
        for _ in range(8):
            time.sleep(1)
            errors.append(truth()[1])
        result = follow.result()
    print(f"[3] {result['status']}; distances while following (m):", ' '.join(f'{e:.1f}' for e in errors))
    need(max(errors) <= FOLLOW_TOLERANCE_M, 'fell behind the car')

    on_vm('./phase4_car.sh --stop')
    api('POST', '/api/drone/land')
    down = wait_for('landing', lambda t: t['relativeAltitudeMeters'] < 0.3, 40)
    print(f"[4] landed, altitude {down['relativeAltitudeMeters']:.2f} m")


if __name__ == '__main__':
    run_check(check, timeout=170, env=NO_MODEL)
