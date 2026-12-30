"""The eyes of the drone service: a photo with its depth image and where the camera was, and the lidar's view all round."""
import math
import threading
import time

import numpy as np
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data, QoSProfile
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import CameraInfo, Image, PointCloud2

from drone_companion.altitude import VehiclePose
from drone_companion.car_detection import yaw_of
from drone_companion.height_estimation import quaternion_to_matrix
from drone_companion.photos import depth_png, jpeg, lateness, Pairs, Store, Track
from drone_companion.pictures import PICTURES
from drone_companion.sim_lidar import points_of, scan_rows

TIMEOUT_S = 10.0
LIDAR_UP_M = 0.25      # above the drone's middle (simulation/models/x500_companion)
SCAN_WAIT_S = 2.0      # how long a scan may take
SCAN_FOR_S = 60.0      # the lidar is listened to after one was asked for; each new listener can hold up the others for half a second


class PhotoNode(Node):

    def __init__(self):
        super().__init__('photo_node')
        # Where the gimbal camera sits: ahead of the drone's centre, and above the ground when landed.
        self.camera_forward = self.declare_parameter('camera_forward_meters', 0.12).value
        self.mount_height = self.declare_parameter('camera_ground_height', 0.09).value
        self.pose = VehiclePose(self)
        self.track, self.store = Track(), Store()
        self.focal = None
        self.heard = -1
        self.taking = threading.Lock()
        self.wanted, self.taken = False, threading.Event()
        self.pairs, self.subscriptions_ = Pairs(), []
        self.problem = self.photo = None
        self.lidar, self.last_scan, self.scan_wanted_at = None, None, -math.inf
        self.create_subscription(CameraInfo, '/camera/camera_info', lambda m: setattr(self, 'focal', m.k[0]), 10)
        self.clock = None  # (the simulation's seconds, our own clock then): from the bridge's /clock, when there is one
        self.create_subscription(Clock, '/clock', self.on_clock, qos_profile_sensor_data)
        self.create_timer(0.05, self.step)

    def step(self):
        """Follows the camera, and listens to it only while a photo is wanted (listening costs CPU)."""
        q, up, odometry = self.pose.camera_q(), self.pose.height(), self.pose.odometry
        fresh, self.heard = self.pose.readings != self.heard, self.pose.readings
        if q is not None and up is not None and fresh:  # only a new reading shows where the camera is: the last one repeated looks like standing still
            ahead = quaternion_to_matrix(q)[:, 0]
            nose = yaw_of(odometry.q)
            self.track.add(time.monotonic(),
                           float(odometry.position[0]) + self.camera_forward * math.cos(nose),
                           float(odometry.position[1]) + self.camera_forward * math.sin(nose),
                           up + self.mount_height,
                           self.heading(q, ahead), -math.degrees(math.asin(max(-1.0, min(1.0, ahead[2])))),
                           math.degrees(nose), self.pose.camera_q_at())
        if self.wanted and not self.subscriptions_:
            self.pairs = Pairs()
            self.subscriptions_ = [
                self.create_subscription(Image, topic, lambda m, kind=kind: self.on_image(kind, m), PICTURES)
                for kind, topic in (('picture', '/camera/image_raw'), ('depth', '/camera/depth'))]
        elif not self.wanted and self.subscriptions_:
            for subscription in self.subscriptions_:
                self.destroy_subscription(subscription)
            self.subscriptions_ = []

        listen = time.monotonic() - self.scan_wanted_at < SCAN_FOR_S
        if listen and not self.lidar:
            self.lidar = self.create_subscription(PointCloud2, '/lidar/points', self.on_points, QoSProfile(depth=1))
        elif not listen and self.lidar:
            self.destroy_subscription(self.lidar)
            self.lidar = None

    def on_points(self, cloud):
        up, odometry = self.pose.height(), self.pose.odometry
        if up is not None and cloud.height > 1:
            self.last_scan = time.monotonic(), cloud, {
                'position': {'north': float(odometry.position[0]), 'east': float(odometry.position[1]), 'up': up + LIDAR_UP_M},
                'attitude': [float(v) for v in odometry.q], 'turning': math.degrees(float(odometry.angular_velocity[2]))}

    def scan(self):
        """What GET /scan answers, or a string that says why there is none. Never older than half a second."""
        self.scan_wanted_at = began = time.monotonic()
        while time.monotonic() - began < SCAN_WAIT_S:
            taken, cloud, where = self.last_scan or (-math.inf, None, None)
            if time.monotonic() - taken < .5:
                return {**where, **scan_rows(points_of(cloud), cloud.height, cloud.width)}
            time.sleep(.02)
        return 'the lidar gives nothing'

    @staticmethod
    def heading(q, ahead):
        """The way the picture's right edge points, less 90 degrees: also right when looking straight down."""
        right = quaternion_to_matrix(q)[:, 1]
        return (math.degrees(math.atan2(right[1], right[0])) - 90) % 360

    def on_clock(self, msg):
        self.clock = msg.clock.sec + msg.clock.nanosec * 1e-9, time.monotonic()

    def late_by(self, msg):
        """How long ago the picture was taken: the camera's stamp against the simulation's time now (the last /clock, run on by our own clock)."""
        if self.clock is None:
            return 0.0
        sim, heard = self.clock
        return lateness(sim + time.monotonic() - heard, msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9)

    def on_image(self, kind, msg):
        if not self.wanted:
            return
        pair = self.pairs.add(kind, (msg.header.stamp.sec, msg.header.stamp.nanosec), msg)
        if pair is None or self.focal is None:
            return
        place = self.track.still_at(time.monotonic() - self.late_by(msg))  # where the camera was when the picture was taken, not when it got here
        if place is None:
            self.problem = 'the drone or its camera does not hold still, or its position is not known'
            self.get_logger().info('photo refused: the camera was not still, or its readings were silent')
            return
        self.photo = (*pair, place, time.time())
        self.wanted = False
        self.taken.set()

    def take(self):
        """What POST /look answers, or a string that says why there is no photo."""
        with self.taking:
            self.problem = 'the camera gives no picture with depth'
            self.taken.clear()
            self.wanted = True
            taken = self.taken.wait(TIMEOUT_S)
            self.wanted = False
            if not taken:
                return self.problem
            picture, depth, (north, east, up, heading, tilt), at = self.photo
            self.photo = None
        rgb = np.frombuffer(picture.data, np.uint8).reshape(picture.height, picture.width, 3)
        metres = np.frombuffer(depth.data, np.float32).reshape(depth.height, depth.width)
        return {'photo_id': self.store.add(jpeg(rgb), depth_png(metres)), 'taken_at': at,
                'position': {'north': north, 'east': east, 'up': up}, 'heading': heading, 'tilt': tilt,
                'width': picture.width, 'height': picture.height, 'focal_px': self.focal}
