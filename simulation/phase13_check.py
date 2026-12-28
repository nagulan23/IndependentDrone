#!/usr/bin/env python3
"""Do the cameras, the depth camera and the lidar keep running, and do they measure a mesh right?

Usage: phase13_check.py [seconds]   (default 600). phase13_check.sh runs this on drone-vm. The drone hovers
in front of an arch, one mesh with an opening, and every sensor is compared with Gazebo's true positions.
"""
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

import numpy as np
from rclpy.qos import QoSProfile
from sensor_msgs.msg import Image, LaserScan, PointCloud2

from drone_companion.sim_lidar import ANGLE_DEG, COUNT, scan
from phase12_check import call, GroundStation, need, World

RATE = 9.0          # of the 10 a second every sensor is set to
LONGEST_GAP_S = 1.0
TOLERANCE_M = 0.2
FULL_S = 600
CAP_MB = 3072       # MemoryMax in phase1_up.sh
UP = 3.0
ARCH = 9.0          # m east of the start; its opening is 3 m wide and 4 m high
PILLARS = [(ARCH, side, 0.5, 0.5, 0.0, 0.0, 5.0) for side in (-2.0, 2.0)]
TREE_EAST, CANOPY_UP, CANOPY_R, CANOPY_HALF = 15.0, 4.0, 1.3, 2.0  # phase4_tree.sh, 6 m; behind the opening
CAMERA_AHEAD_M = 0.16
FOCAL_PX = 640 / math.tan(math.radians(30))  # 1280 pixels, 60 degrees
TOPICS = {'camera': (Image, '/camera/image_raw'), 'depth': (Image, '/camera/depth'),
          'down camera': (Image, '/down_camera/image_raw'), 'lidar points': (PointCloud2, '/lidar/points'),
          'scan': (LaserScan, '/lidar/scan')}


def stamp(msg):
    return msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9


class Heard:
    """Counts a topic, keeps its newest message and says when it paused."""

    def __init__(self, node, name, kind, topic):
        self.name = name
        self.count, self.gap, self.at, self.last, self.stamps = 0, 0.0, None, None, set()
        node.create_subscription(kind, topic, self.on, QoSProfile(depth=10))

    def on(self, msg):
        now = time.monotonic()
        if self.at is not None:
            if now - self.at > 0.3:
                print(f'    {time.strftime("%H:%M:%S")} {self.name}: nothing for {now - self.at:.2f} s, '
                      f'{stamp(msg) - stamp(self.last):.2f} s in the simulation')
            self.gap = max(self.gap, now - self.at)
        self.count, self.at, self.last = self.count + 1, now, msg
        self.stamps.add(round(stamp(msg), 3))

    def restart(self):
        self.count, self.gap, self.at, self.stamps = 0, 0.0, time.monotonic(), set()


class GazeboMemory:
    """The memory group phase1_up.sh puts Gazebo in."""

    def __init__(self):
        for pid in subprocess.run(['pgrep', '-f', 'gz sim'], capture_output=True, text=True).stdout.split():
            try:
                group = Path(f'/proc/{pid}/cgroup').read_text().strip().split('::')[1]
            except OSError:
                continue
            path = Path('/sys/fs/cgroup' + group)
            limit = (path / 'memory.max').read_text().strip()
            if limit != 'max':
                self.path, self.limit_mb = path, int(limit) / 2 ** 20
                return
        raise RuntimeError('Gazebo does not run under a memory cap')

    def used_mb(self):
        return int((self.path / 'memory.current').read_text()) / 2 ** 20

    def killed(self):
        events = dict(line.split() for line in (self.path / 'memory.events').read_text().splitlines())
        return int(events['oom_kill'])


def vm_mb(field):
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith(field + ':'):
            return int(line.split()[1]) / 1024
    raise KeyError(field)


def pose(w):
    """North, east, up and the nose as an angle from east, counter-clockwise, all from Gazebo."""
    return (*w.here(), w.nose)


def scan_errors(ranges, north, east, up, nose):
    """Differences from the truth at every angle well inside a pillar, and the range through the opening
    with what it should be: the tree behind."""
    sweep = math.radians(ANGLE_DEG)
    truth = scan(east, north, up, nose, PILLARS, -sweep, sweep, COUNT, 0.1, 30)
    errors = [ranges[i] - truth[i] for i in range(1, COUNT - 1)
              if all(math.isfinite(truth[j]) and abs(truth[j] - truth[i]) < 0.5 for j in (i - 1, i + 1))]
    to_tree = math.atan2(-north, TREE_EAST - east)
    index = round(math.degrees(to_tree - nose)) + ANGLE_DEG
    radius = CANOPY_R * math.sqrt(1 - ((up - CANOPY_UP) / CANOPY_HALF) ** 2)
    return errors, ranges[index], math.hypot(north, TREE_EAST - east) - radius


def depth_errors(msg, north, east, nose):
    """Depth is the distance along the camera's axis. Differences at the middle of both pillars."""
    picture = np.frombuffer(msg.data, np.float32).reshape(msg.height, msg.width)
    c, s = math.cos(nose), math.sin(nose)
    errors = []
    for side in (-2.0, 2.0):
        dx, dy = ARCH - 0.5 - east, side - north
        ahead, left = dx * c + dy * s - CAMERA_AHEAD_M, dy * c - dx * s
        column = round(msg.width / 2 - FOCAL_PX * left / ahead)
        errors.append(float(picture[msg.height // 2, column]) - ahead)
    return errors


def place_arch():
    sdf = f"<sdf version=\"1.9\"><include><uri>model://arch</uri><pose>{ARCH} 0 0 0 0 0</pose></include></sdf>"
    done = subprocess.run(['gz', 'service', '-s', '/world/default/create', '--reqtype', 'gz.msgs.EntityFactory', '--reptype',
                           'gz.msgs.Boolean', '--timeout', '5000', '--req', f"sdf: '{sdf}'"], capture_output=True, text=True, timeout=20)
    need('true' in done.stdout, f'could not place the arch: {done.stdout} {done.stderr}')


def watch_nose(w):
    """phase12_check.World keeps the position; the nose is needed too."""
    from gz.msgs10.pose_v_pb2 import Pose_V

    def on_poses(msg):
        for p in msg.pose:
            if p.name == 'x500_companion_0':
                q = p.orientation
                w.nose = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
    w.nose = None
    need(w.gz.subscribe(Pose_V, '/world/default/pose/info', on_poses), 'no attitude from Gazebo')


def run(seconds):
    w = World()
    watch_nose(w)
    end = time.monotonic() + 30
    while not (w.status and w.battery and w.position and w.track and w.nose is not None):
        need(time.monotonic() < end, 'no data from PX4 or Gazebo')
        time.sleep(0.2)
    GroundStation()
    heard = {name: Heard(w.node, name, *topic) for name, topic in TOPICS.items()}
    memory = GazeboMemory()
    need(memory.limit_mb <= CAP_MB, f'the cap is {memory.limit_mb:.0f} MB')
    place_arch()
    w.climb(UP)
    time.sleep(5)  # the hover settles
    need(all(h.last is not None for h in heard.values()), f"nothing on {[n for n, h in heard.items() if h.last is None]}")
    for h in heard.values():
        h.restart()
    swap, began = vm_mb('SwapFree'), time.monotonic()
    pillar, depth, opening, used, free, nearest = [], [], [], [], [], []
    told = 0
    while (elapsed := time.monotonic() - began) < seconds:
        time.sleep(0.5)
        north, east, up, nose = pose(w)
        errors, through, tree = scan_errors(heard['scan'].last.ranges, north, east, up, nose)
        need(len(errors) >= 6, f'only {len(errors)} rays should hit the pillars from {pose(w)}')
        pillar += errors
        opening.append(through - tree)
        depth += depth_errors(heard['depth'].last, north, east, nose)
        nearest.append(call('http://127.0.0.1:8093/guard', timeout=2)[1]['nearest_meters'])
        used.append(memory.used_mb())
        free.append(vm_mb('MemAvailable'))
        stuck = [n for n, h in heard.items() if time.monotonic() - h.at > 10]
        need(not stuck, f'{stuck} stopped after {elapsed:.0f} s')
        if elapsed >= told + 60:
            told += 60
            print(f'    {told} s: Gazebo {used[-1]:.0f} MB, ' + ', '.join(f'{n} {h.count / elapsed:.1f}' for n, h in heard.items()))
    elapsed = time.monotonic() - began
    counts = {n: (h.count, max(h.gap, time.monotonic() - h.at)) for n, h in heard.items()}
    matched = len(heard['camera'].stamps & heard['depth'].stamps) / max(1, len(heard['camera'].stamps))
    failed = []

    def judge(ok, text):
        print(f"    {'ok  ' if ok else 'FAIL'} {text}")
        if not ok:
            failed.append(text)
    for name, (count, gap) in counts.items():
        judge(count / elapsed >= RATE and gap <= LONGEST_GAP_S,
              f'{name}: {count / elapsed:.2f} a second for {elapsed:.0f} s, longest gap {gap:.2f} s')
    judge(matched >= 0.9, f'{matched:.0%} of the pictures have a depth image from the same moment')
    judge(max(used) < CAP_MB and memory.killed() == 0,
          f'Gazebo used {used[0]:.0f} MB at the start, at most {max(used):.0f}, {used[-1]:.0f} at the end, of {memory.limit_mb:.0f}; '
          f'the VM had at least {min(free):.0f} MB free, swap grew {max(0, swap - vm_mb("SwapFree")):.0f} MB')
    for name, errors in (('scan of the mesh', pillar), ('depth of the mesh', depth), ('scan through its opening', opening)):
        size = [abs(e) for e in errors]
        limit = TOLERANCE_M if 'mesh' in name else 0.3  # the ring has 0.5 m of height, and the tree is round
        # One ray in a hundred may be off: the drone sways, and a pose and a scan are up to 0.1 s apart.
        part = sorted(size)[int(0.99 * (len(size) - 1))]
        judge(part <= limit, f'{name}: error {statistics.fmean(errors):+.3f} m on average, 99% within {part:.3f}, '
                             f'at most {max(size):.3f} ({len(size)} measurements, limit {limit})')
    seen = [n for n in nearest if n is not None]
    judge(len(seen) == len(nearest) and min(seen) > 7.5 and max(seen) < 9.5, f'the supervisor sees the nearest thing {min(seen, default=0):.2f} to {max(seen, default=0):.2f} m away')
    w.land()
    return failed


def main():
    sys.stdout.reconfigure(line_buffering=True)
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else FULL_S
    try:
        failed = run(seconds)
    except (RuntimeError, OSError, KeyError, subprocess.SubprocessError) as error:
        failed = [str(error)]
    if failed:
        print(f"FAIL: {'; '.join(failed)}")
    elif seconds < FULL_S:
        print(f'Nothing failed in {seconds:.0f} s, but only {FULL_S} s is a pass')
    os._exit(1 if failed else 2 if seconds < FULL_S else 0)  # ROS's and Gazebo's threads do not end by themselves


if __name__ == '__main__':
    main()
