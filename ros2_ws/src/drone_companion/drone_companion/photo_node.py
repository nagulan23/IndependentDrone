"""The camera of the drone service: takes a photo with its depth image and where the camera was."""
import math
import threading
import time

import numpy as np
from rclpy.node import Node
from sensor_msgs.msg import CameraInfo, Image

from drone_companion.altitude import VehiclePose
from drone_companion.car_detection import yaw_of
from drone_companion.height_estimation import quaternion_to_matrix
from drone_companion.photos import depth_png, jpeg, Pairs, Store, Track
from drone_companion.pictures import PICTURES

TIMEOUT_S = 10.0


class PhotoNode(Node):

    def __init__(self):
        super().__init__('photo_node')
        # Where the gimbal camera sits: ahead of the drone's centre, and above the ground when landed.
        self.camera_forward = self.declare_parameter('camera_forward_meters', 0.12).value
        self.mount_height = self.declare_parameter('camera_ground_height', 0.09).value
        self.pose = VehiclePose(self)
        self.track, self.store = Track(), Store()
        self.focal = None
        self.taking = threading.Lock()
        self.wanted, self.taken = False, threading.Event()
        self.pairs, self.subscriptions_ = Pairs(), []
        self.problem = self.photo = None
        self.create_subscription(CameraInfo, '/camera/camera_info', lambda m: setattr(self, 'focal', m.k[0]), 10)
        self.create_timer(0.05, self.step)

    def step(self):
        """Follows the camera, and listens to it only while a photo is wanted (listening costs CPU)."""
        q, up, odometry = self.pose.camera_q(), self.pose.height(), self.pose.odometry
        if q is not None and up is not None:
            ahead = quaternion_to_matrix(q)[:, 0]
            nose = yaw_of(odometry.q)
            self.track.add(time.monotonic(),
                           float(odometry.position[0]) + self.camera_forward * math.cos(nose),
                           float(odometry.position[1]) + self.camera_forward * math.sin(nose),
                           up + self.mount_height,
                           self.heading(q, ahead), -math.degrees(math.asin(max(-1.0, min(1.0, ahead[2])))))
        if self.wanted and not self.subscriptions_:
            self.pairs = Pairs()
            self.subscriptions_ = [
                self.create_subscription(Image, topic, lambda m, kind=kind: self.on_image(kind, m), PICTURES)
                for kind, topic in (('picture', '/camera/image_raw'), ('depth', '/camera/depth'))]
        elif not self.wanted and self.subscriptions_:
            for subscription in self.subscriptions_:
                self.destroy_subscription(subscription)
            self.subscriptions_ = []

    @staticmethod
    def heading(q, ahead):
        """The way the picture's right edge points, less 90 degrees: also right when looking straight down."""
        right = quaternion_to_matrix(q)[:, 1]
        return (math.degrees(math.atan2(right[1], right[0])) - 90) % 360

    def on_image(self, kind, msg):
        if not self.wanted:
            return
        pair = self.pairs.add(kind, (msg.header.stamp.sec, msg.header.stamp.nanosec), msg)
        if pair is None or self.focal is None:
            return
        place = self.track.still_at(time.monotonic())
        if place is None:
            self.problem = 'the drone or its camera does not hold still, or its position is not known'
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
