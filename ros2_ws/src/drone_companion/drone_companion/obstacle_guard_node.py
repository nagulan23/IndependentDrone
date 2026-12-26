"""Companion node: stop the drone when it is flying toward something.

It reads a LaserScan and the drone's velocity. When an obstacle is closer than the drone
can stop in, it takes over with PX4's Offboard mode and a zero-velocity command, then
switches back to Hold once the drone is still. It never plans a way round; the backend
reads the result and decides.
"""
import json
import math
import time

import rclpy
from px4_msgs.msg import OffboardControlMode, TrajectorySetpoint, VehicleCommand
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.obstacle_guard import (
    must_stop, nearest_ahead, stop_distance, travel_direction)
from drone_companion.snapshot_server import SnapshotServer

SCAN_MAX_AGE_S = 0.5
CLEAR_DISTANCE_M = 8.0
STOPPED_M_S = 0.3
OFFBOARD_MODE, AUTO_MODE, LOITER_SUBMODE = 6, 4, 3  # PX4 custom modes


class ObstacleGuardNode(Node):

    def __init__(self):
        super().__init__('obstacle_guard_node')
        self.clearance = self.declare_parameter('clearance_meters', 3.0).value
        self.reaction_s = self.declare_parameter('reaction_seconds', 1.0).value
        self.decel = self.declare_parameter('deceleration', 2.0).value
        self.half_cone = math.radians(self.declare_parameter('cone_degrees', 35.0).value)
        port = self.declare_parameter('http_port', 8093).value
        self.pose = VehiclePose(self)
        self.scan = None
        self.scan_at = 0.0
        self.stopping = False
        self.blocked = None  # details of the last stop, kept until the drone is well away
        self.server = SnapshotServer('guard', port)
        # PX4 listens on the versioned topic name; the plain one has no subscriber.
        self.commands = self.create_publisher(VehicleCommand, '/fmu/in/vehicle_command_v1', 10)
        self.offboard_mode = self.create_publisher(
            OffboardControlMode, '/fmu/in/offboard_control_mode', 10)
        self.setpoints = self.create_publisher(
            TrajectorySetpoint, '/fmu/in/trajectory_setpoint', 10)
        self.create_subscription(LaserScan, '/lidar/scan', self.on_scan, qos_profile_sensor_data)
        self.result_pub = self.create_publisher(String, '/companion/guard', 10)
        self.create_timer(0.1, self.check)
        self.get_logger().info('Obstacle guard started')

    def on_scan(self, msg):
        self.scan, self.scan_at = msg, time.monotonic()

    def now_us(self):
        return int(self.get_clock().now().nanoseconds / 1000)

    def set_mode(self, main_mode, sub_mode=0):
        cmd = VehicleCommand()
        cmd.timestamp = self.now_us()
        cmd.command = VehicleCommand.VEHICLE_CMD_DO_SET_MODE
        cmd.param1, cmd.param2, cmd.param3 = 1.0, float(main_mode), float(sub_mode)
        cmd.target_system = cmd.target_component = 1
        cmd.source_system = cmd.source_component = 1
        cmd.from_external = True
        self.commands.publish(cmd)

    def stream_zero_velocity(self):
        """Always offered, so PX4 accepts Offboard the moment a stop is needed. It does
        nothing in any other mode."""
        mode = OffboardControlMode()
        mode.timestamp = self.now_us()
        mode.position = mode.acceleration = mode.attitude = mode.body_rate = False
        mode.velocity = True
        self.offboard_mode.publish(mode)
        nan = float('nan')
        setpoint = TrajectorySetpoint()
        setpoint.timestamp = self.now_us()
        setpoint.position = [nan, nan, nan]
        setpoint.velocity = [0.0, 0.0, 0.0]
        setpoint.yaw = setpoint.yawspeed = nan
        self.setpoints.publish(setpoint)

    def check(self):
        self.stream_zero_velocity()
        odometry = self.pose.odometry
        scan = self.scan
        nearest, speed = None, 0.0
        if odometry is None or scan is None or time.monotonic() - self.scan_at > SCAN_MAX_AGE_S:
            state = 'waiting for the lidar'
        else:
            vn, ve = float(odometry.velocity[0]), float(odometry.velocity[1])
            speed = math.hypot(vn, ve)
            q = odometry.q
            heading = math.atan2(2 * (q[0] * q[3] + q[1] * q[2]), 1 - 2 * (q[2] ** 2 + q[3] ** 2))
            if speed >= 0.4:
                nearest = nearest_ahead(scan.ranges, scan.angle_min, scan.angle_increment,
                                        travel_direction(vn, ve, heading), self.half_cone,
                                        scan.range_max)
            if must_stop(speed, nearest, self.clearance, self.reaction_s, self.decel):
                if not self.stopping:
                    self.get_logger().warn(
                        f'Obstacle {nearest:.1f} m ahead at {speed:.1f} m/s: stopping')
                self.stopping = True
                self.blocked = {'obstacle_meters': round(nearest, 2), 'speed': round(speed, 2),
                                'north': float(odometry.position[0]),
                                'east': float(odometry.position[1])}
            if self.stopping:
                if speed > STOPPED_M_S:
                    self.set_mode(OFFBOARD_MODE)  # brake to zero velocity
                else:
                    self.set_mode(AUTO_MODE, LOITER_SUBMODE)  # then hold the spot
                    self.stopping = False
                    self.get_logger().info('Stopped; holding')
            state = 'blocked' if self.blocked else 'clear'
        # A stop stays on record until the drone is well away from where it stopped.
        if self.blocked and odometry is not None and math.hypot(
                float(odometry.position[0]) - self.blocked['north'],
                float(odometry.position[1]) - self.blocked['east']) > CLEAR_DISTANCE_M:
            self.blocked = None
            state = 'clear'
        self.last = {'state': state, 'stopping': self.stopping,
                     'nearest_meters': None if nearest is None else round(nearest, 2),
                     'speed': round(speed, 2), 'blocked': self.blocked,
                     'stop_distance_meters': round(stop_distance(
                         speed, self.clearance, self.reaction_s, self.decel), 1)}
        self.server.update(self.last, None)
        self.result_pub.publish(String(data=json.dumps(self.last)))


def main(args=None):
    rclpy.init(args=args)
    node = ObstacleGuardNode()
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
