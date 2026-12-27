"""Picture check: how many of the camera's pictures does each vision node work on?

Every node publishes one result for each picture it gets, and the camera sends one small
calibration message with each picture, so counting both gives the share that arrives. The
search node listens only during a sweep; its own count is read over HTTP then.
"""
import json
import sys
import time
from urllib.request import urlopen

import rclpy
from rclpy.qos import QoSProfile
from sensor_msgs.msg import CameraInfo
from std_msgs.msg import String

SECONDS = 15.0
NEEDED = 0.9
SEARCH_URL = 'http://127.0.0.1:8094/search'
CAMERAS = {'gimbal': '/camera/camera_info', 'down': '/down_camera/camera_info'}
NODES = {'tree_measurement': ('/companion/tree_measurement', 'gimbal'),
         'car_tracker': ('/companion/car', 'gimbal'),
         'landing_pad': ('/companion/landing_pad', 'down')}


def searching():
    """The pictures the search node has seen in this sweep, or None when it is not sweeping."""
    with urlopen(SEARCH_URL, timeout=2) as reply:
        status = json.load(reply)
    return status['pictures'] if status['state'] == 'searching' else None


def main(args=None):
    rclpy.init(args=args)
    node = rclpy.create_node('picture_check')
    counts = {}

    def count(name, kind, topic):
        counts[name] = 0
        node.create_subscription(
            kind, topic, lambda _: counts.__setitem__(name, counts[name] + 1), QoSProfile(depth=50))

    for name, topic in CAMERAS.items():
        count(name, CameraInfo, topic)
    for name, (topic, _) in NODES.items():
        count(name, String, topic)

    def spin(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.05)

    spin(2.0)  # let every connection form
    for name in counts:
        counts[name] = 0
    swept_from = searching()
    spin(SECONDS)
    swept_to = searching()

    shares = {name: (counts[name], counts[camera]) for name, (_, camera) in NODES.items()}
    if swept_from is not None and swept_to is not None:
        shares['search'] = (swept_to - swept_from, counts['gimbal'])
    elif '--search' in sys.argv:
        print('FAIL: the sweep was not running for the whole measurement')
        sys.exit(1)
    failed = False
    for name, (got, sent) in shares.items():
        share = got / sent if sent else 0.0
        failed |= share < NEEDED
        print(f'{name}: {got} of {sent} pictures ({got / SECONDS:.1f} of {sent / SECONDS:.1f} a second, {share:.0%})')
    node.destroy_node()
    rclpy.shutdown()
    if failed:
        print(f'FAIL: a node got fewer than {NEEDED:.0%} of the pictures')
        sys.exit(1)


if __name__ == '__main__':
    main()
