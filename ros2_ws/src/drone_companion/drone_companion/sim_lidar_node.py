"""Simulation only: publish /lidar/scan computed from the shapes in the Gazebo world.

See sim_lidar.py for why. The drone's own pose comes from PX4, the obstacles from Gazebo's
scene description, refreshed twice a second (it is a slow request).
"""
import math
import threading
import time

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan

from drone_companion.altitude import VehiclePose
from drone_companion.sim_lidar import scan

ANGLE = math.radians(135)
COUNT = 541  # half the resolution of the PX4 model; plenty at these distances
RANGE_MIN, RANGE_MAX = 0.1, 30.0
SKIP_MODELS = ('x500',)


def _multiply(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def _rotate(q, v):
    w, x, y, z = q
    t = (2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0]))
    return (v[0] + w * t[0] + y * t[2] - z * t[1], v[1] + w * t[1] + z * t[0] - x * t[2],
            v[2] + w * t[2] + x * t[1] - y * t[0])


def _compose(parent, child):
    """Pose = ((x, y, z), (w, x, y, z)); the result of placing child inside parent."""
    pos = _rotate(parent[1], child[0])
    return ((parent[0][0] + pos[0], parent[0][1] + pos[1], parent[0][2] + pos[2]),
            _multiply(parent[1], child[1]))


def _pose(msg):
    return ((msg.position.x, msg.position.y, msg.position.z),
            (msg.orientation.w, msg.orientation.x, msg.orientation.y, msg.orientation.z))


def boxes_from_scene(scene):
    """Every box, ellipsoid and cylinder in the scene as (cx, cy, hx, hy, yaw, z_low, z_high)."""
    boxes = []
    for model in scene.model:
        if model.name.startswith(SKIP_MODELS):
            continue
        for link in model.link:
            link_pose = _compose(_pose(model.pose), _pose(link.pose))
            for visual in link.visual:
                g = visual.geometry
                if g.HasField('box'):
                    half = (g.box.size.x / 2, g.box.size.y / 2, g.box.size.z / 2)
                elif g.HasField('ellipsoid'):
                    half = (g.ellipsoid.radii.x, g.ellipsoid.radii.y, g.ellipsoid.radii.z)
                elif g.HasField('cylinder'):
                    half = (g.cylinder.radius, g.cylinder.radius, g.cylinder.length / 2)
                else:
                    continue
                (x, y, z), q = _compose(link_pose, _pose(visual.pose))
                yaw = math.atan2(2 * (q[0] * q[3] + q[1] * q[2]), 1 - 2 * (q[2] ** 2 + q[3] ** 2))
                boxes.append((x, y, half[0], half[1], yaw, z - half[2], z + half[2]))
    return boxes


class SimLidarNode(Node):

    def __init__(self):
        super().__init__('sim_lidar_node')
        from gz.transport13 import Node as GzNode
        self.gz = GzNode()
        self.pose = VehiclePose(self)
        self.boxes = []
        self.pub = self.create_publisher(LaserScan, '/lidar/scan', 10)
        self.create_timer(0.1, self.publish)
        threading.Thread(target=self.refresh, daemon=True).start()
        self.get_logger().info('Simulated lidar started')

    def refresh(self):
        from gz.msgs10.empty_pb2 import Empty
        from gz.msgs10.scene_pb2 import Scene
        while rclpy.ok():
            ok, scene = self.gz.request('/world/default/scene/info', Empty(), Empty, Scene, 2000)
            if ok:
                self.boxes = boxes_from_scene(scene)
            time.sleep(0.5)

    def publish(self):
        odometry = self.pose.odometry
        height = self.pose.height()
        if odometry is None or height is None:
            return
        north, east = float(odometry.position[0]), float(odometry.position[1])
        q = odometry.q
        yaw_ned = math.atan2(2 * (q[0] * q[3] + q[1] * q[2]), 1 - 2 * (q[2] ** 2 + q[3] ** 2))
        # Gazebo is east-north-up; PX4 is north-east-down.
        ranges = scan(east, north, height, math.pi / 2 - yaw_ned, self.boxes,
                      -ANGLE, ANGLE, COUNT, RANGE_MIN, RANGE_MAX)
        msg = LaserScan()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'lidar'
        msg.angle_min, msg.angle_max = -ANGLE, ANGLE
        msg.angle_increment = 2 * ANGLE / (COUNT - 1)
        msg.range_min, msg.range_max = RANGE_MIN, RANGE_MAX
        msg.ranges = ranges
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
