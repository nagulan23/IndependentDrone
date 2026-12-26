import socket

import pytest

from drone_companion.landing_target import LandingTargetSender, mavlink


def test_px4_receives_the_position():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as px4:
        px4.bind(('127.0.0.1', 0))
        px4.settimeout(2)
        LandingTargetSender(f'127.0.0.1:{px4.getsockname()[1]}').send(2.0, 1.5, -0.1)
        message = mavlink.MAVLink(None).parse_buffer(px4.recv(512))[0]
    assert message.get_type() == 'LANDING_TARGET'
    assert message.position_valid == 1
    assert message.frame == mavlink.MAV_FRAME_LOCAL_NED
    assert (message.x, message.y, message.z) == pytest.approx((2.0, 1.5, -0.1))
