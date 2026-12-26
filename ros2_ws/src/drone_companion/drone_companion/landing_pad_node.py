"""Companion node: see the landing pad below and tell PX4 where it is.

The pad's position goes to PX4 as MAVLink LANDING_TARGET, which PX4's precision landing
mode follows. This node never commands the drone; the backend starts the landing.
"""
from collections import deque
import json
import statistics

import cv2
from cv_bridge import CvBridge
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.landing_target import LandingTargetSender
from drone_companion.pad_detection import detect_pad, pad_offset, quad_center
from drone_companion.snapshot_server import SnapshotServer


class LandingPadNode(Node):

    def __init__(self):
        super().__init__('landing_pad_node')
        # Camera height above the ground when landed (x500 body 0.24 m - mount 0.05 m).
        self.mount_height = self.declare_parameter('camera_ground_height', 0.19).value
        px4 = self.declare_parameter('px4_address', '127.0.0.1:14580').value
        port = self.declare_parameter('http_port', 8091).value

        self.bridge = CvBridge()
        self.pose = VehiclePose(self)
        self.intrinsics = None
        self.recent = deque(maxlen=5)
        self.target = LandingTargetSender(px4)
        self.server = SnapshotServer('pad', port)

        self.create_subscription(
            CameraInfo, '/down_camera/camera_info', self.on_camera_info, 10)
        self.create_subscription(
            Image, '/down_camera/image_raw', self.on_image, qos_profile_sensor_data)
        self.result_pub = self.create_publisher(String, '/companion/landing_pad', 10)
        self.get_logger().info('Landing pad node started')

    def on_camera_info(self, msg):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])

    def locate(self, quad):
        """Offset (north, east) to the pad, also sent to PX4; None if it is unknown."""
        height = self.pose.height()
        if quad is None or height is None or self.intrinsics is None:
            return None
        odometry = self.pose.odometry
        offset = pad_offset(
            quad_center(quad), self.intrinsics, odometry.q, height + self.mount_height)
        if offset is None:
            return None
        self.recent.append((odometry.position[0] + offset[0],
                            odometry.position[1] + offset[1]))
        x = statistics.median(p[0] for p in self.recent)
        y = statistics.median(p[1] for p in self.recent)
        self.target.send(x, y, self.pose.ground_z)
        return offset

    def on_image(self, msg):
        frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8').copy()
        quad = detect_pad(frame)
        offset = self.locate(quad)
        if offset is None:
            self.recent.clear()
        else:
            cv2.polylines(frame, [quad.astype(int)], True, (0, 0, 255), 2)
        height = self.pose.height()
        result = {
            'detected': offset is not None,
            'north_meters': round(offset[0], 2) if offset else None,
            'east_meters': round(offset[1], 2) if offset else None,
            'height_meters': round(height, 2) if height is not None else None,
        }
        self.server.update(result, frame)
        self.result_pub.publish(String(data=json.dumps(result)))


def main(args=None):
    rclpy.init(args=args)
    node = LandingPadNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.server.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
