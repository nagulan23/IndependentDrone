"""Vehicle and gimbal pose from PX4, with height above the ground it took off from."""
import math
import time

from px4_msgs.msg import GimbalDeviceAttitudeStatus, VehicleLandDetected, VehicleOdometry
from rclpy.qos import qos_profile_sensor_data

from drone_companion.odometry_subscriber import TOPIC as ODOMETRY_TOPIC

MAX_AGE_S = 0.5
GIMBAL_MAX_AGE_S = 1.0
GIMBAL_SETTLED_RAD_S = 2.0


class VehiclePose:

    def __init__(self, node):
        self.odometry = None
        self.ground_z = None
        self._at = 0.0
        self.gimbal = None
        self._gimbal_at = 0.0
        self.readings = 0  # odometry messages received so far: a reading that did not change is not a new one
        node.create_subscription(
            VehicleOdometry, ODOMETRY_TOPIC, self._on_odometry, qos_profile_sensor_data)
        node.create_subscription(
            VehicleLandDetected, '/fmu/out/vehicle_land_detected',
            self._on_land_detected, qos_profile_sensor_data)
        node.create_subscription(
            GimbalDeviceAttitudeStatus, '/fmu/out/gimbal_device_attitude_status',
            self._on_gimbal, qos_profile_sensor_data)

    def _on_odometry(self, msg):
        self.odometry = msg
        self._at = time.monotonic()
        self.readings += 1

    def _on_gimbal(self, msg):
        self.gimbal = msg
        self._gimbal_at = time.monotonic()

    def _on_land_detected(self, msg):
        # Ground level is only learned while landed.
        if msg.landed and self.odometry is not None:
            self.ground_z = float(self.odometry.position[2])

    def height(self):
        """Metres above the ground, or None when it is not known."""
        if (self.odometry is None or self.ground_z is None
                or time.monotonic() - self._at > MAX_AGE_S):
            return None
        return self.ground_z - float(self.odometry.position[2])

    def camera_q_at(self):
        """When the newest gimbal reading came (they come about 5 times a second, odometry about 100)."""
        return self._gimbal_at

    def camera_q(self):
        """Where the gimbal camera points: (w, x, y, z) in north/east/down, or None if stale."""
        if self.gimbal is None or time.monotonic() - self._gimbal_at > GIMBAL_MAX_AGE_S:
            return None
        return tuple(float(v) for v in self.gimbal.q)

    def gimbal_settled(self):
        g = self.gimbal
        return g is not None and math.sqrt(
            g.angular_velocity_x ** 2 + g.angular_velocity_y ** 2
            + g.angular_velocity_z ** 2) < GIMBAL_SETTLED_RAD_S
