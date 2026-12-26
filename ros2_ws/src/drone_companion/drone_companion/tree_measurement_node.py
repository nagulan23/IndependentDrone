"""Companion vision node: measure the tree in view, publish the result, and serve it."""
import json

import cv2
from cv_bridge import CvBridge
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.height_estimation import HeightFilter, detect_tree, estimate_height
from drone_companion.snapshot_server import SnapshotServer


class TreeMeasurementNode(Node):

    def __init__(self):
        super().__init__('tree_measurement_node')
        # Gimbal camera height above the ground when landed, in the simulation model.
        self.mount_height = self.declare_parameter('camera_ground_height', 0.09).value
        self.min_camera_height = self.declare_parameter('min_camera_height', 2.0).value
        port = self.declare_parameter('http_port', 8090).value

        self.bridge = CvBridge()
        self.filter = HeightFilter()
        self.intrinsics = None
        self.pose = VehiclePose(self)
        self.server = SnapshotServer('measurement', port)

        self.create_subscription(CameraInfo, '/camera/camera_info', self.on_camera_info, 10)
        self.create_subscription(
            Image, '/camera/image_raw', self.on_image, qos_profile_sensor_data)
        self.result_pub = self.create_publisher(String, '/companion/tree_measurement', 10)
        self.image_pub = self.create_publisher(Image, '/companion/image_annotated', 10)
        self.get_logger().info('Tree measurement node started')

    def on_camera_info(self, msg):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])

    def measure(self, frame):
        """Return the result dict and the detection (None if there is no usable tree)."""
        height, width = frame.shape[:2]
        result = {
            'detected': False, 'stable': False, 'target_type': 'tree',
            'estimated_height_meters': None, 'distance_meters': None,
            'confidence': 0.0, 'samples': 0, 'reason': None,
            'frame_size': {'width': width, 'height': height},
        }
        height_above_ground = self.pose.height()
        if self.intrinsics is None:
            result['reason'] = 'no camera calibration'
        elif height_above_ground is None:
            result['reason'] = 'altitude above ground unknown'
        elif self.pose.camera_q() is None or not self.pose.gimbal_settled():
            result['reason'] = 'gimbal angles unknown or still moving'
        elif height_above_ground + self.mount_height < self.min_camera_height:
            result['reason'] = 'too low to measure; take off first'
        if result['reason']:
            self.filter.reset()
            return result, None

        tree = detect_tree(frame)
        estimate = tree and estimate_height(
            tree['top'], tree['base'], self.intrinsics, self.pose.camera_q(),
            height_above_ground + self.mount_height)
        if not estimate:
            self.filter.reset()
            result['reason'] = 'no complete tree in view'
            return result, None
        summary = self.filter.add(estimate[0])
        x, y, w, h = tree['box']
        result.update({
            'detected': True,
            'stable': summary['stable'],
            'estimated_height_meters': round(summary['height'], 2),
            'distance_meters': round(estimate[1], 2),
            'confidence': round(summary['confidence'], 2),
            'samples': summary['samples'],
            'bounding_box': {'x': x, 'y': y, 'width': w, 'height': h},
        })
        return result, tree

    def on_image(self, msg):
        frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8').copy()
        result, tree = self.measure(frame)
        if tree:
            x, y, w, h = tree['box']
            cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 0, 255), 2)
            label = f"{result['estimated_height_meters']:.2f} m"
            cv2.putText(frame, label, (x, max(y - 8, 16)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        self.server.update(result, frame)
        self.result_pub.publish(String(data=json.dumps(result)))
        annotated = self.bridge.cv2_to_imgmsg(frame, encoding='bgr8')
        annotated.header = msg.header
        self.image_pub.publish(annotated)


def main(args=None):
    rclpy.init(args=args)
    node = TreeMeasurementNode()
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
