#!/usr/bin/env python3
"""Compare the height PX4 reported in each flight with Gazebo's true height, from PX4's own logs.

Usage: height_check.py <unix time> <flights>. Looks at logs written since then, and fails when
there are fewer flights than expected or one reported a height more than 0.5 m wrong.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from pyulog import ULog

LOGS = Path.home() / 'PX4-Autopilot/build/px4_sitl_default/rootfs/fs/log'
TAKEOFF = 17       # vehicle_status.nav_state
LIMIT_M = 0.5      # normal flights are up to 0.3 m off for a moment; the barometer step gave 0.8 to 2.3 m
WATCH_S = 25.0


def flight(path):
    """(name, true peak, largest error of the reported height), or None without a takeoff."""
    topics = ['vehicle_status', 'vehicle_global_position', 'vehicle_global_position_groundtruth',
              'home_position']
    data = {d.name: d.data for d in ULog(str(path), topics, True).data_list if d.multi_id == 0}
    status = data.get('vehicle_status')
    if status is None or TAKEOFF not in status['nav_state']:
        return None
    start = int(status['timestamp'][np.argmax(status['nav_state'] == TAKEOFF)])

    def at(topic, times):
        found = np.searchsorted(data[topic]['timestamp'], times, 'right') - 1
        return data[topic]['alt'][np.maximum(found, 0)]

    end = min(start + WATCH_S * 1e6, int(status['timestamp'][-1]))
    times = np.arange(start, end, 1e5)
    true = at('vehicle_global_position_groundtruth', times)
    true = true - true[0]  # the takeoff command comes before the motors lift the drone
    reported = at('vehicle_global_position', times) - at('home_position', times)
    return path.name, float(true.max()), float(np.abs(reported - true).max())


def main():
    since, expected = float(sys.argv[1]), int(sys.argv[2])
    logs = sorted(p for p in LOGS.glob('*/*.ulg') if p.stat().st_mtime > since)
    with ProcessPoolExecutor(4) as pool:
        flights = [f for f in pool.map(flight, logs) if f]
    wrong = [f for f in flights if f[2] > LIMIT_M]
    for name, peak, error in flights:
        print(f'  {name}: climbed {peak:.2f} m, reported height at most {error:.2f} m off')
    print(f'{len(flights) - len(wrong)} of {len(flights)} flights reported their height within {LIMIT_M} m')
    if wrong or len(flights) < expected:
        print(f'FAIL: {len(wrong)} wrong, {len(flights)} of {expected} flights found')
        sys.exit(1)


if __name__ == '__main__':
    main()
