"""Exit 0 once PX4 odometry is live and valid, or 1 after 80 seconds."""
import sys
import time

import rclpy
from px4_msgs.msg import VehicleOdometry
from rclpy.qos import qos_profile_sensor_data

from drone_companion.odometry_subscriber import TOPIC
from drone_companion.odometry_validation import OdometryValidator

TIMEOUT_S = 80.0


def main(args=None):
    rclpy.init(args=args)
    node = rclpy.create_node('odometry_check')
    validator = OdometryValidator()
    state = {'received': 0, 'live': False, 'position': None}

    def on_odometry(msg):
        position = [float(v) for v in msg.position]
        state['received'] += 1
        state['position'] = position
        state['live'] = state['live'] or validator.add(msg.timestamp, position)

    node.create_subscription(
        VehicleOdometry, TOPIC, on_odometry, qos_profile_sensor_data)
    deadline = time.monotonic() + TIMEOUT_S
    while not state['live'] and time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.5)

    print(f"{TOPIC}: received={state['received']} "
          f"consecutive_valid={validator.count} last_position={state['position']}")
    if not state['live']:
        print('Visible /fmu topics:',
              [n for n, _ in node.get_topic_names_and_types() if n.startswith('/fmu')])
    node.destroy_node()
    rclpy.shutdown()
    sys.exit(0 if state['live'] else 1)


if __name__ == '__main__':
    main()
