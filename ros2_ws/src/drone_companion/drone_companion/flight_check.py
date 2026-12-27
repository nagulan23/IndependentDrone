"""Takeoff-and-land check: command PX4, confirm climb and landing from odometry."""
import os
import subprocess
import sys
import time

import rclpy
from px4_msgs.msg import VehicleOdometry
from rclpy.qos import qos_profile_sensor_data

from drone_companion.odometry_subscriber import TOPIC

BIN = os.path.expanduser('~/PX4-Autopilot/build/px4_sitl_default/bin')
COMMANDER = f'{BIN}/px4-commander'
PARAM = f'{BIN}/px4-param'
ODOMETRY_TIMEOUT_S = 60.0  # a start takes 21 s, more when PX4 rebuilds something first
CLIMB_M = 2.0       # PX4's default takeoff altitude is 2.5 m
CLIMB_TIMEOUT_S = 30.0
LAND_TIMEOUT_S = 40.0
LANDED_M = 0.3


def main(args=None):
    rclpy.init(args=args)
    node = rclpy.create_node('flight_check')
    state = {'z': None, 'n': 0}

    def on_odometry(msg):
        state['z'] = float(msg.position[2])  # NED: altitude is -z
        state['n'] += 1

    node.create_subscription(
        VehicleOdometry, TOPIC, on_odometry, qos_profile_sensor_data)

    def spin_until(predicate, timeout_s, on_tick=None):
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.2)
            if on_tick:
                on_tick()
            if predicate():
                return True
        return False

    def fail(message):
        print(f'FAIL: {message}')
        node.destroy_node()
        rclpy.shutdown()
        sys.exit(1)

    def commander(*cmd):
        out = subprocess.run([COMMANDER, *cmd], capture_output=True,
                             text=True, timeout=10)
        print(f'commander {" ".join(cmd)}: {(out.stdout + out.stderr).strip()[:150]}')

    if not spin_until(lambda: state['n'] >= 20, ODOMETRY_TIMEOUT_S):
        fail('no odometry')
    # Without a ground station PX4 refuses to arm ("No connection to the GCS").
    # Disable that data-link-loss check in simulation only.
    out = subprocess.run([PARAM, 'set', 'NAV_DLL_ACT', '0'], capture_output=True,
                         text=True, timeout=10)
    print(f'param NAV_DLL_ACT=0: {(out.stdout + out.stderr).strip()[:100]}')
    ground = state['z']
    alt = lambda: ground - state['z']
    peak = [0.0]
    sent = [0.0]

    def retry_takeoff():
        peak[0] = max(peak[0], alt())
        # Takeoff is refused until the estimator has a position and home point.
        if peak[0] < 0.5 and time.monotonic() - sent[0] > 5:
            sent[0] = time.monotonic()
            commander('takeoff')

    if not spin_until(lambda: alt() >= CLIMB_M, CLIMB_TIMEOUT_S, retry_takeoff):
        fail(f'did not climb {CLIMB_M} m (peak {peak[0]:.2f} m)')
    peak[0] = max(peak[0], alt())
    print(f'climbed: altitude {alt():.2f} m (ground z={ground:.2f})')

    commander('land')
    if not spin_until(lambda: alt() < LANDED_M, LAND_TIMEOUT_S):
        fail(f'did not land (altitude {alt():.2f} m)')
    print(f'landed: altitude {alt():.2f} m, peak {peak[0]:.2f} m')
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
