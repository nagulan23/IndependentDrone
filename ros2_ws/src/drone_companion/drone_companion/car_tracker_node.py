"""Companion node: find the red car and say how to point the gimbal at it.

It reports where the car is relative to the drone, and the gimbal pitch and yaw that
would centre it. It never commands the drone or the gimbal; the backend does that.
"""
from collections import deque
import json
import math

import cv2
from cv_bridge import CvBridge
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.car_detection import (
    detect_car, gimbal_to_centre, ground_offset, ray_to, yaw_of)
from drone_companion.snapshot_server import SnapshotServer

RECENT = 5
STABLE_SAMPLES = 3
STABLE_SPREAD_M = 1.5


class CarTrackerNode(Node):

    def __init__(self):
        super().__init__('car_tracker_node')
        self.mount_height = self.declare_parameter('camera_ground_height', 0.09).value
        # How far ahead of the drone's centre the gimbal sits (see x500_companion/model.sdf).
        self.camera_forward = self.declare_parameter('camera_forward_meters', 0.12).value
        port = self.declare_parameter('http_port', 8092).value
        self.bridge = CvBridge()
        self.pose = VehiclePose(self)
        self.intrinsics = None
        self.recent = deque(maxlen=RECENT)
        self.server = SnapshotServer('car', port)
        self.create_subscription(CameraInfo, '/camera/camera_info', self.on_camera_info, 10)
        self.create_subscription(
            Image, '/camera/image_raw', self.on_image, qos_profile_sensor_data)
        self.result_pub = self.create_publisher(String, '/companion/car', 10)
        self.get_logger().info('Car tracker node started')

    def on_camera_info(self, msg):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])

    def analyse(self, frame):
        """Return (result dict, detection or None)."""
        result = {'detected': False, 'stable': False, 'reason': None,
                  'north_meters': None, 'east_meters': None,
                  'gimbal_pitch_degrees': None, 'gimbal_yaw_degrees': None,
                  'distance_meters': None}
        height = self.pose.height()
        camera_q = self.pose.camera_q()
        if self.intrinsics is None or height is None or camera_q is None:
            result['reason'] = 'camera, altitude or gimbal angles not known yet'
        elif not self.pose.gimbal_settled():
            result['reason'] = 'gimbal still moving'
        if result['reason']:
            self.recent.clear()
            return result, None
        car = detect_car(frame)
        if car is None:
            self.recent.clear()
            result['reason'] = 'no red car in view'
            return result, None
        ray = ray_to(car['center'], self.intrinsics, camera_q)
        offset = ground_offset(ray, height + self.mount_height)
        heading = yaw_of(self.pose.odometry.q)
        pitch, yaw = gimbal_to_centre(ray, heading)
        # The gimbal can centre the car even when its ground position is not defined.
        result.update({'detected': True, 'gimbal_pitch_degrees': round(pitch, 1),
                       'gimbal_yaw_degrees': round(yaw, 1)})
        if offset is None:
            self.recent.clear()
            result['reason'] = 'car is at or above the horizon'
            return result, car
        # The offset is from the camera; the drone's centre is a little behind it.
        offset = (offset[0] + self.camera_forward * math.cos(heading),
                  offset[1] + self.camera_forward * math.sin(heading))
        self.recent.append(offset)
        norths = [o[0] for o in self.recent]
        easts = [o[1] for o in self.recent]
        spread = max(max(norths) - min(norths), max(easts) - min(easts))
        result.update({
            'north_meters': round(sorted(norths)[len(norths) // 2], 2),
            'east_meters': round(sorted(easts)[len(easts) // 2], 2),
            'stable': len(self.recent) >= STABLE_SAMPLES and spread < STABLE_SPREAD_M,
            'distance_meters': round(math.hypot(*offset), 2),
        })
        return result, car

    def on_image(self, msg):
        frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8').copy()
        result, car = self.analyse(frame)
        if car:
            x, y, w, h = car['box']
            cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)
        self.server.update(result, frame)
        self.result_pub.publish(String(data=json.dumps(result)))


def main(args=None):
    rclpy.init(args=args)
    node = CarTrackerNode()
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
