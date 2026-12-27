"""Publish /lidar/scan, a level ring at the drone's height, from the lidar's points on /lidar/points.

See sim_lidar.py for why. The points come from Gazebo's CPU lidar, which asks the physics engine
and not the renderer: it sees collision shapes, meshes included, and nothing that has only a visual.
"""
import math

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile
from sensor_msgs.msg import LaserScan, PointCloud2

from drone_companion.altitude import VehiclePose
from drone_companion.sim_lidar import ANGLE_DEG, COUNT, level_scan, RANGE_MAX, RANGE_MIN

MOUNT_UP_M = 0.25  # the lidar above the drone's middle (simulation/models/x500_companion)


def points_of(msg):
    """The x, y and z of a PointCloud2, N x 3."""
    offset = {f.name: f.offset for f in msg.fields}
    kind = np.dtype({'names': ['x', 'y', 'z'], 'formats': ['<f4'] * 3,
                     'offsets': [offset[n] for n in 'xyz'], 'itemsize': msg.point_step})
    cloud = np.frombuffer(msg.data, kind)
    return np.stack([cloud['x'], cloud['y'], cloud['z']], axis=1)


class SimLidarNode(Node):

    def __init__(self):
        super().__init__('sim_lidar_node')
        self.pose = VehiclePose(self)
        self.pub = self.create_publisher(LaserScan, '/lidar/scan', 10)
        self.create_subscription(PointCloud2, '/lidar/points', self.on_points, QoSProfile(depth=1))
        self.get_logger().info('Lidar scan started')

    def on_points(self, cloud):
        height = self.pose.height()
        if height is None:
            return
        points = points_of(cloud) + (0, 0, MOUNT_UP_M)
        msg = LaserScan()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'lidar'
        msg.angle_min, msg.angle_max = -math.radians(ANGLE_DEG), math.radians(ANGLE_DEG)
        msg.angle_increment = 2 * math.radians(ANGLE_DEG) / (COUNT - 1)
        msg.range_min, msg.range_max = RANGE_MIN, RANGE_MAX
        msg.ranges = level_scan(points, self.pose.odometry.q, height)
        self.pub.publish(msg)


def main(args=None):
    rclpy.init(args=args)
    node = SimLidarNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
