"""How every node listens to a camera."""
from rclpy.qos import QoSProfile

# Reliable, not best effort: a picture is about a megabyte in many packets, and losing one packet
# loses the picture. Measured on the VM: best effort got about 3 of the camera's 10 a second.
# Depth 1: a node that is busy gets the newest picture next, not a queue of old ones.
PICTURES = QoSProfile(depth=1)
