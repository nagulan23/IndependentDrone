"""Obstacle guard check: the drone stops itself short of a wall, whatever the plan says.

The test flies west: the tree is 15 m east of the start and would be an obstacle too.
1. Fly 30 m west with nothing in the way: no false stop.
2. Put a wall 60 m west and fly toward 80 m west: the drone must stop short and report it.
3. Fly back: moving away from the wall must not be blocked.
Positions come from Gazebo, not from the drone. scripts/phase4_obstacle_check.sh runs this.
"""
import time

from gateway.chase import offset_position

from .harness import api, need, NO_MODEL, numbers_on_vm, on_vm, run_check

WALL_DISTANCE = 60
WALL_HALF_THICKNESS = 0.15
MIN_GAP_M = 1.5  # never closer than this to the wall face
MAX_GAP_M = 20  # and it must not stop absurdly early


def metres_west():
    """How far west of the start the drone is, from Gazebo."""
    return -numbers_on_vm('./phase4_car.sh --truth')[0]


def fly_west(origin, west, timeout, done=lambda x: False):
    latitude, longitude = offset_position(origin['latitude'], origin['longitude'], 0, -west)
    api('POST', '/api/drone/fly-to', {'latitude': latitude, 'longitude': longitude, 'altitude': 5})
    end = time.monotonic() + timeout
    x = metres_west()
    while time.monotonic() < end and not done(x):
        time.sleep(1.5)
        x = metres_west()
    return x


def check():
    on_vm('./phase4_wall.sh --remove')
    api('POST', '/api/ai/dispatch', {'prompt': 'Take off to 5 meters'})
    time.sleep(9)
    origin = api('GET', '/api/drone/telemetry')

    # 1. Open air.
    x = fly_west(origin, 30, 45, lambda x: x > 29)
    guard = api('GET', '/api/drone/safety')
    print(f"[1] flew to {x:.1f} m west in open air; guard says {guard['state']}")
    need(x >= 28.5, 'did not reach the target in open air')
    need(guard['state'] == 'clear', f'false stop: {guard}')

    # 2. A wall in the way.
    on_vm(f'./phase4_wall.sh {-WALL_DISTANCE} 0')
    time.sleep(2.5)  # the lidar learns about it
    fly_west(origin, 80, 50)
    time.sleep(2.5)
    x = metres_west()
    stop = api('GET', '/api/drone/safety')
    gap = WALL_DISTANCE - WALL_HALF_THICKNESS - x
    blocked = stop.get('blocked') or {}
    print(f"[2] stopped at {x:.1f} m west, {gap:.1f} m from the wall; guard: {stop['state']}, "
          f"obstacle was {blocked.get('obstacle_meters')} m ahead at {blocked.get('speed')} m/s")
    need(gap >= MIN_GAP_M, f'too close to the wall ({gap:.2f} m)')
    need(gap <= MAX_GAP_M, f'stopped too early ({gap:.2f} m from the wall)')
    need(stop['state'] == 'blocked', 'the guard did not report the stop')

    # 3. Away from the wall is allowed.
    x = fly_west(origin, 38, 40, lambda x: abs(x - 38) < 1.5)
    guard = api('GET', '/api/drone/safety')
    print(f"[3] flew back to {x:.1f} m west; guard says {guard['state']}")
    need(abs(x - 38) <= 1.5, 'moving away from the wall was blocked')
    need(guard['state'] == 'clear', 'the guard still reports a stop after the drone moved away')

    on_vm('./phase4_wall.sh --remove')
    api('POST', '/api/drone/land')
    time.sleep(15)
    print('[4] landing commanded')


if __name__ == '__main__':
    run_check(check, timeout=220, env=NO_MODEL)
