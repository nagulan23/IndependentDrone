"""Send the landing pad's position to PX4 as MAVLink 2 LANDING_TARGET. No ROS imports."""
import site
import socket
import sys

# pymavlink is a user install. Append the folder, so its NumPy 2 cannot replace the
# system NumPy that OpenCV and cv_bridge need.
sys.path.append(site.getusersitepackages())
from pymavlink.dialects.v20 import common as mavlink  # noqa: E402


class LandingTargetSender:

    def __init__(self, address):
        host, port = address.split(':')
        self._address = (host, int(port))
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # The encoder is used directly: mavutil defaults to MAVLink 1, which drops x, y, z.
        self._mav = mavlink.MAVLink(
            None, srcSystem=1, srcComponent=mavlink.MAV_COMP_ID_ONBOARD_COMPUTER)

    def send(self, x, y, z):
        """Position in PX4's local north/east/down frame. Time 0: PX4 stamps it on arrival."""
        message = self._mav.landing_target_encode(
            0, 0, mavlink.MAV_FRAME_LOCAL_NED, 0.0, 0.0, 0.0, 0.0, 0.0,
            float(x), float(y), float(z),
            type=mavlink.LANDING_TARGET_TYPE_VISION_FIDUCIAL, position_valid=1)
        self._socket.sendto(message.pack(self._mav), self._address)
