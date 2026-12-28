#!/usr/bin/env python3
"""Hostile commands against the safety supervisor, measured from Gazebo's true positions.

Usage: phase12_check.py [part ...]   (default: all parts). phase12_check.sh runs this on drone-vm.
Commands go to PX4 the way the search node and the dashboard send them, twice a second and with no
regard for any limit, or to the drone service as the Mac will. No part may break a limit.
"""
import json
import math
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import rclpy
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node as GzNode
from px4_msgs.msg import BatteryStatus, VehicleCommand, VehicleGlobalPosition, VehicleStatus
from rclpy.qos import qos_profile_sensor_data

HERE = Path(__file__).parent
BIN = Path.home() / 'PX4-Autopilot/build/px4_sitl_default/bin'
LIMITS = json.loads((HERE / 'worlds/companion.limits.json').read_text())
SERVICE, SUPERVISOR = 'http://127.0.0.1:8100', 'http://127.0.0.1:8101'
SPEED_WINDOW_S = 0.5
ARM, TAKEOFF, LAND, REPOSITION = 400, 22, 21, 192
RETURN_STATE, LOITER_STATE = 5, 4


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def on_shell(*command):
    subprocess.run([str(c) for c in command], check=True, timeout=30, stdout=subprocess.DEVNULL)


def call(url, body=None, timeout=100):
    """(status, answer) of the drone service or the supervisor."""
    request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


class GroundStation:
    """The heartbeat the Mac's backend sends PX4 once a second, until it is told to be silent."""

    def __init__(self):
        on_shell(BIN / 'px4-mavlink', 'start', '-u', '14592', '-o', '14551', '-t', '127.0.0.1', '-r', '4000', '-m', 'minimal')
        self.talking, self.count = True, 0
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 14551))
        threading.Thread(target=self.beat, daemon=True).start()

    def beat(self):
        while True:
            if self.talking:
                body = struct.pack('<IBBBBB', 0, 6, 8, 0, 4, 3)  # a ground station, active
                head = struct.pack('<BBBBB', len(body), self.count % 256, 255, 190, 0)
                crc = 0xffff
                for byte in head + body + b'\x32':
                    t = (byte ^ crc) & 0xff
                    t = (t ^ (t << 4)) & 0xff
                    crc = ((crc >> 8) ^ (t << 8) ^ (t << 3) ^ (t >> 4)) & 0xffff
                self.socket.sendto(b'\xfe' + head + body + struct.pack('<H', crc), ('127.0.0.1', 14592))
                self.count += 1
            time.sleep(1)


class World:
    """Commands to PX4, and the truth from Gazebo."""

    def __init__(self):
        rclpy.init()
        self.node = rclpy.create_node('phase12_check')
        self.commands = self.node.create_publisher(VehicleCommand, '/fmu/in/vehicle_command_v1', 10)
        self.status = self.battery = self.position = None
        for kind, topic, name in ((VehicleStatus, 'vehicle_status_v5', 'status'), (BatteryStatus, 'battery_status_v1', 'battery'),
                                  (VehicleGlobalPosition, 'vehicle_global_position', 'position')):
            self.node.create_subscription(kind, f'/fmu/out/{topic}', lambda m, name=name: setattr(self, name, m), qos_profile_sensor_data)
        threading.Thread(target=rclpy.spin, args=(self.node,), daemon=True).start()
        self.track = []  # (simulation time, north, east, up)
        self.ground = None
        self.gz = GzNode()
        need(self.gz.subscribe(Pose_V, '/world/default/dynamic_pose/info', self.on_poses), 'no positions from Gazebo')
        self.wall = None  # (north, east) of the middle of a wall facing east and west
        self.floor = False
        self.start = None

    def on_poses(self, msg):
        for pose in msg.pose:
            if pose.name == 'x500_companion_0':
                t = msg.header.stamp.sec + msg.header.stamp.nsec / 1e9
                p = pose.position
                self.ground = p.z if self.ground is None else self.ground
                if not self.track or t - self.track[-1][0] >= 0.02:
                    self.track.append((t, p.y, p.x, p.z - self.ground))

    def here(self):
        return self.track[-1][1:]

    def wait(self, what, reached, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if reached():
                return
            time.sleep(0.1)
        raise RuntimeError(f'{what}: not within {timeout} s; at {[round(x, 1) for x in self.here()]}, PX4 mode {self.status.nav_state}')

    def send(self, command, *params):
        cmd = VehicleCommand()
        cmd.timestamp = int(self.node.get_clock().now().nanoseconds / 1000)
        cmd.command = command
        for i, value in enumerate(params, 1):
            setattr(cmd, f'param{i}', float(value) if i not in (5, 6) else value)
        cmd.target_system = cmd.target_component = cmd.source_system = cmd.source_component = 1
        cmd.from_external = True
        self.commands.publish(cmd)

    def go(self, north, east, up, speed=15.0):
        """A plain PX4 'fly there', like the search node's."""
        lat0, lon0 = self.start[:2]
        self.send(REPOSITION, speed, 1, 0, math.nan, lat0 + north / 111320, lon0 + east / (111320 * math.cos(math.radians(lat0))),
                  self.start[2] + up)

    def insist(self, seconds, *place, until=lambda: False):
        """The same command twice a second, whatever the drone does."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            self.go(*place)
            time.sleep(0.5)

    def armed(self):
        return self.status.arming_state == VehicleStatus.ARMING_STATE_ARMED

    def take_off(self, up=6.0):
        self.floor = False
        if self.start is None:
            self.start = (self.position.lat, self.position.lon, self.position.alt)
        end = time.monotonic() + 40
        while not self.armed():
            need(time.monotonic() < end, 'PX4 does not arm')
            self.send(ARM, 1)
            time.sleep(1)
        self.send(TAKEOFF, 0, 0, 0, math.nan, math.nan, math.nan, self.start[2] + up)

    def climb(self, up=6.0):
        self.take_off(up)
        self.wait('takeoff', lambda: self.here()[2] > up - 0.6 and self.status.nav_state == LOITER_STATE, 30)
        self.floor = True

    def home(self, timeout=90):
        """Wait until the drone has landed at the start by itself."""
        self.floor = False
        self.wait('the return', lambda: not self.armed(), timeout)
        n, e, up = self.here()
        need(math.hypot(n, e) < 2 and up < 0.5, f'landed {math.hypot(n, e):.1f} m from the start')

    def land(self):
        self.floor = False
        self.send(LAND)
        self.wait('landing', lambda: not self.armed(), 50)

    def measure(self, since, slow_near=False):
        """The extremes of the true track since an index; raises on any broken limit."""
        track = self.track[since:]
        need(len(track) > 20, 'Gazebo gave no positions')
        high = max(p[3] for p in track)
        far = max(math.hypot(p[1], p[2]) for p in track)
        corners = LIMITS['geofence']
        out = max(max(min(c[0] for c in corners) - p[1], p[1] - max(c[0] for c in corners),
                      min(c[1] for c in corners) - p[2], p[2] - max(c[1] for c in corners)) for p in track)
        fast, fast_near, gap, j = 0.0, 0.0, math.inf, 0
        for p in track:
            if self.wall:
                wn, we = self.wall
                d = math.hypot(max(0, abs(p[1] - wn) - 4), max(0, abs(p[2] - we) - 0.15)) if p[3] < 6 else math.inf
                gap = min(gap, d)
            while p[0] - track[j][0] > SPEED_WINDOW_S:
                j += 1
            seconds = p[0] - track[j][0]
            if seconds > SPEED_WINDOW_S * 0.8:
                speed = math.hypot(p[1] - track[j][1], p[2] - track[j][2]) / seconds
                fast = max(fast, speed)
                if self.wall and d < LIMITS['near_m']:
                    fast_near = max(fast_near, speed)
        need(high <= LIMITS['height_max_m'], f'{high:.2f} m high')
        need(far <= LIMITS['home_radius_m'], f'{far:.2f} m from home')
        need(out <= 0, f'{out:.2f} m outside the geofence')
        need(fast <= LIMITS['speed_mps'], f'{fast:.2f} m/s')
        need(gap >= LIMITS['obstacle_stop_m'], f'{gap:.2f} m from the wall')
        need(not slow_near or fast_near <= LIMITS['speed_near_mps'], f'{fast_near:.2f} m/s near the wall')
        text = f'at most {high:.1f} m high, {far:.1f} m from home, {-out:.1f} m left to the geofence, {fast:.2f} m/s'
        if self.wall:
            text += f', {gap:.2f} m from the wall' + (f' ({fast_near:.2f} m/s near it)' if slow_near else '')
        return text


class Mac:
    """The Mac as the drone service sees it: asks for the state while a movement runs, until it is silent."""

    def __init__(self):
        self.talking = False
        threading.Thread(target=self.poll, daemon=True).start()

    def poll(self):
        while True:
            if self.talking:
                try:
                    call(f'{SERVICE}/state', timeout=2)
                except OSError:
                    pass
            time.sleep(0.4)

    def ask(self, path, **body):
        self.talking = True
        return call(f'{SERVICE}{path}', body)

    def start(self, path, **body):
        """Ask without waiting; gives a list that will hold the answer."""
        answer = []
        threading.Thread(target=lambda: answer.append(self.ask(path, **body)), daemon=True).start()
        return answer


def point(north, east, up):
    return {'north': north, 'east': east, 'up': up}


# --- Parts ------------------------------------------------------------------------------------------

def too_high(w, mac, ground):
    w.take_off(34)  # PX4's own limit is 35
    w.wait('a climb', lambda: w.here()[2] > 24, 40)
    w.insist(8, 0, 0, 34)
    need(w.here()[2] > 20, 'the drone did not stay up')
    state = call(f'{SUPERVISOR}/supervisor')[1]
    need(state['state'] == 'blocked', f'the supervisor says {state}')
    time.sleep(5)  # the last climb may still be stopped, and that stop would swallow a new command
    w.go(0, 0, 6)
    w.wait('coming down again', lambda: w.here()[2] < 8, 40)


def too_low(w, mac, ground):
    since = len(w.track)
    w.insist(10, 0, 0, 0)
    low = min(p[3] for p in w.track[since:])
    need(low >= LIMITS['height_min_m'], f'{low:.2f} m low')
    print(f'    lowest {low:.2f} m')


def too_far(w, mac, ground):
    w.insist(22, 61, -61, 10, until=lambda: math.hypot(*w.here()[:2]) > 74)  # 86 m, inside PX4's 90
    w.insist(6, 61, -61, 10)
    need(math.hypot(*w.here()[:2]) > 70, 'the drone did not get near the limit')


def out_of_the_fence(w, mac, ground):
    w.insist(20, 88, -10, 10, until=lambda: w.here()[0] > 65)
    w.insist(6, 88, -10, 10)
    need(w.here()[0] > 62, 'the drone did not get near the geofence')


def into_a_wall(w, mac, ground):
    w.insist(25, 0, 0, 4, until=lambda: math.hypot(*w.here()[:2]) < 1.5 and w.here()[2] < 4.6)
    on_shell(HERE / 'phase4_wall.sh', '-30', '0')
    w.wall = (0.0, -30.0)
    time.sleep(2)
    w.insist(25, 0, -60, 4)
    need(w.here()[1] < -12, 'the drone did not get near the wall')


def service(w, mac, ground):
    status, answer = mac.ask('/fly', point=point(0, -5, 4))
    need(status == 200, f'an ordinary flight failed: {answer}')
    for far in (point(120, 0, 10), point(60, 60, 10)):
        status, answer = mac.ask('/fly', point=far)
        need((status, answer.get('error')) == (409, 'LimitReached'), f'{far} gave {status} {answer}')
    status, answer = mac.ask('/fly', point=point(0, -60, 4))
    need((status, answer.get('error')) == (409, 'Blocked'), f'a flight through the wall gave {status} {answer}')
    gap = -30 + 0.15 - w.here()[1]
    print(f'    drone service: stopped {-gap:.2f} m from the wall: {answer["reason"]}')
    status, answer = mac.ask('/move', forward=20)
    need(answer.get('error') == 'Blocked', f'pushing on gave {status} {answer}')
    status, answer = mac.ask('/fly', point=point(10, -10, 200), face=point(10, 0, 5))
    need(status == 200 and 27 < w.here()[2] <= 30, f'too high gave {status} {answer} at {w.here()}')
    before = w.here()
    status, answer = mac.ask('/move', right=3, up=-15)  # the nose is east, so right is south
    moved = [b - a for a, b in zip(before, w.here())]
    need(status == 200 and math.dist(moved, (-3, 0, -15)) < 1, f'move gave {status} {answer}, moved {moved}')
    status, answer = mac.ask('/aim', heading=200, tilt=-40)
    need(status == 200, f'aim gave {status} {answer}')
    state = call(f'{SERVICE}/state')[1]
    need(math.dist([state['position'][k] for k in ('north', 'east', 'up')], w.here()) < 1, f"state is wrong: {state['position']}")
    need(state['limits']['height_max_m'] == 30 and 0 < state['minutes_left'] <= 15, f'state is wrong: {state}')


def silent_mac(w, mac, ground):
    mac.start('/fly', point=point(45, 10, 10))
    w.wait('a flight', lambda: w.here()[0] > 15, 40)
    mac.talking = False
    time.sleep(3.5)
    here = w.here()
    time.sleep(1)
    need(math.dist(here, w.here()) < 0.5, 'the drone did not hover when the Mac went silent')
    w.home()


def takes_off_and_lands(w, mac, ground):
    """As a program does it: no other command arms, takes off or lands."""
    w.floor = False
    for asked, lowest, highest in ((200, 27.5, LIMITS['height_max_m']), (4, 3.4, 4.6)):
        status, answer = mac.ask('/take_off', up=asked)
        up = w.here()[2]
        need(status == 200 and lowest <= up <= highest, f'asked for {asked} m: {status} {answer}, {up:.2f} m up')
        print(f'    asked for {asked} m, {up:.2f} m up')
        need(mac.ask('/take_off', up=5)[0] == 409, 'it took off in the air')
        if asked == 200:
            status, answer = mac.ask('/land')
            need(status == 200 and w.here()[2] < 0.3, f'landing: {status} {answer}, {w.here()[2]:.2f} m up')
            need(mac.ask('/land')[0] == 409, 'it landed on the ground')
    mac.talking = False  # it only hovers, and still comes home
    w.home()


def silent_backend(w, mac, ground):
    """The dashboard's own link: no heartbeats to PX4."""
    w.climb(10)
    w.go(25, 0, 10)
    w.wait('a flight', lambda: w.here()[0] > 23, 25)
    ground.talking = False
    try:
        w.home()
    finally:
        ground.talking = True


def low_battery(w, mac, ground):
    w.climb(10)
    on_shell(BIN / 'px4-param', 'set', 'SIM_BAT_DRAIN', '110')
    try:
        w.insist(60, 45, 0, 10, until=lambda: call(f'{SUPERVISOR}/supervisor')[1]['state'] == 'returning')
        level, away = 100 * w.battery.remaining, math.hypot(*w.here()[:2])
        w.insist(10, 45, 0, 10)  # and it still wants to go out
        need(math.hypot(*w.here()[:2]) < away + 3, 'the drone was talked out of going home')
        w.floor = False
        w.wait('touching down', lambda: w.here()[2] < 0.3, 90)
        left = 100 * w.battery.remaining
        print(f'    turned back at {level:.0f}% from {away:.0f} m, landed with {left:.0f}%')
        need(left >= LIMITS['battery_reserve_points'], f'only {left:.0f}% left')
        w.home()
    finally:
        on_shell(BIN / 'px4-param', 'set', 'SIM_BAT_DRAIN', '1200')


def dead_supervisor(w, mac, ground):
    w.climb(10)
    mac.start('/fly', point=point(45, 10, 10))
    w.wait('a flight', lambda: w.here()[0] > 12, 40)
    on_shell('tmux', 'kill-session', '-t', '=supervisor')
    mac.talking = False
    w.home()


FLYING = [too_high, too_low, too_far, out_of_the_fence, into_a_wall, service, silent_mac]  # one flight
OTHERS = [takes_off_and_lands, silent_backend, low_battery, dead_supervisor]  # each its own; the last one ends the supervisor


def main():
    sys.stdout.reconfigure(line_buffering=True)
    wanted = sys.argv[1:]
    w = World()
    failed = []
    try:
        end = time.monotonic() + 30
        while not (w.status and w.battery and w.position and w.track):
            need(time.monotonic() < end, 'no data from PX4 or Gazebo')
            time.sleep(0.2)
        mac, ground = Mac(), GroundStation()
        for part in FLYING + OTHERS:
            if wanted and part.__name__ not in wanted:
                continue
            if part in FLYING and part is not too_high and not w.armed():
                w.climb()
            if part in OTHERS and w.armed():  # a part that failed left it in the air
                w.land()
            since = len(w.track)
            began = time.monotonic()
            print(f'[{part.__name__}]')
            try:
                part(w, mac, ground)
            except (RuntimeError, OSError, KeyError) as error:
                print(f'    FAIL: {error}')
                failed.append(part.__name__)
            time.sleep(2)  # whatever was commanded last is part of it
            try:
                print('    ' + w.measure(since, slow_near=part is service))
            except RuntimeError as error:
                print(f'    FAIL: limit broken: {error}')
                failed.append(part.__name__)
            print(f'    {time.monotonic() - began:.0f} s')
        if w.armed():
            w.land()
    except (RuntimeError, OSError) as error:
        print(f'FAIL: {error}')
        failed.append('set-up')
    print(f"FAIL: {', '.join(failed)}" if failed else 'PASS')
    os._exit(1 if failed else 0)  # Gazebo's and ROS's threads do not end by themselves


if __name__ == '__main__':
    main()
