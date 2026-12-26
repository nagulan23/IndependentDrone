"""Drive a Gazebo model in a straight line by setting its pose 10 times a second.
Usage: drive_model.py name x y vx vy seconds"""
import math
import sys
import time

from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node

name, x, y, vx, vy, seconds = sys.argv[1], *map(float, sys.argv[2:7])
yaw = math.atan2(vy, vx) if (vx or vy) else 0.0
node = Node()
start = time.monotonic()
while (elapsed := time.monotonic() - start) < seconds:
    pose = Pose()
    pose.name = name
    pose.position.x, pose.position.y = x + vx * elapsed, y + vy * elapsed
    pose.orientation.z, pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    node.request('/world/default/set_pose', pose, Pose, Boolean, 500)
    time.sleep(max(0.0, 0.1 - ((time.monotonic() - start) - elapsed)))
