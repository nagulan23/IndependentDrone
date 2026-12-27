import asyncio
import math
import time

from gateway.drone import decode_px4_mode, DroneController, result_name
from pymavlink.dialects.v20 import common as mavlink
import pytest


def controller(*replies):
    """A connected controller whose arm command gets the given replies in order."""
    drone = DroneController()
    drone.last_heartbeat_at = time.monotonic()
    drone.amsl_m = drone.home_amsl_m = 488
    drone.calls = 0

    async def command(*args):
        reply = replies[min(drone.calls, len(replies) - 1)]
        drone.calls += 1
        if reply == 'ACCEPTED':
            drone.state.isArmed = True
        return reply
    drone._command = command
    return drone


async def test_arming_retries_while_px4_is_still_finishing_its_checks():
    drone = controller('TEMPORARILY_REJECTED', 'TEMPORARILY_REJECTED', 'ACCEPTED')
    assert await drone.arm(retry_for=1, poll=0.001) == {'status': 'ARMED'}
    assert drone.calls == 3


async def test_arming_gives_up_when_px4_keeps_refusing():
    with pytest.raises(RuntimeError, match='Arming refused: TEMPORARILY_REJECTED'):
        await controller('TEMPORARILY_REJECTED').arm(retry_for=0.02, poll=0.001)


async def test_a_final_refusal_is_not_retried():
    drone = controller('DENIED', 'ACCEPTED')
    with pytest.raises(RuntimeError, match='Arming refused: DENIED'):
        await drone.arm(retry_for=1, poll=0.001)
    assert drone.calls == 1


async def test_gimbal_control_is_taken_back_when_the_drone_service_had_it():
    drone = controller('DENIED', 'ACCEPTED', 'ACCEPTED')  # pitch and yaw, configure, pitch and yaw
    drone.has_gimbal_control = True
    assert (await drone.point_gimbal(-30, 0))['status'] == 'GIMBAL_POINTING'
    assert drone.calls == 3


async def test_a_gimbal_that_keeps_refusing_is_reported():
    with pytest.raises(RuntimeError, match='Gimbal command refused: DENIED'):
        await controller('ACCEPTED', 'DENIED').point_gimbal(-30, 0)


async def test_fly_to_puts_the_target_latitude_longitude_and_altitude_on_the_wire():
    drone = controller('ACCEPTED')
    drone.state.isArmed = True
    drone.remote = ('127.0.0.1', 1)
    packets = []
    drone.transport = type('Wire', (), {'sendto': lambda self, data, to: packets.append(data)})()
    await drone.fly_to(47.3980608, 8.5460305, 5)
    # Decode as PX4 would receive it, so a misnamed or misplaced field cannot pass.
    [received] = mavlink.MAVLink(None).parse_buffer(packets[0])
    assert packets[0][0] == 0xfd  # MAVLink 2
    assert (received.get_srcSystem(), received.get_srcComponent()) == (255, 190)
    assert received.command == mavlink.MAV_CMD_DO_REPOSITION
    assert (received.frame, received.target_system, received.target_component) == (mavlink.MAV_FRAME_GLOBAL, 1, 1)
    assert (received.x, received.y, received.z) == (473980608, 85460305, 493)
    assert (received.param1, received.param2, received.param3) == (-1, 1, 0)
    assert math.isnan(received.param4)


def test_names_modes_and_results_as_px4_does():
    assert decode_px4_mode(4 << 16 | 3 << 24) == 'HOLD'
    assert decode_px4_mode(4 << 16 | 77 << 24) == 'AUTO'
    assert decode_px4_mode(6 << 16) == 'OFFBOARD'
    assert decode_px4_mode(9 << 16) == 'MODE_9'
    assert result_name(0) == 'ACCEPTED'
    assert result_name(1) == 'TEMPORARILY_REJECTED'
    assert result_name(200) == '200'


async def test_a_damaged_packet_is_skipped():
    drone = DroneController()
    good = mavlink.MAVLink_sys_status_message(*[0] * 5, -1, 77, *[0] * 6).pack(mavlink.MAVLink(None))
    drone.datagram_received(b'\xfd\x09nonsense', ('127.0.0.1', 1))
    drone.datagram_received(bytes(30), ('127.0.0.1', 1))
    for _ in range(3):
        drone.datagram_received(good, ('127.0.0.1', 1))
    assert drone.telemetry().batteryRemainingPercent == 77


async def test_the_heartbeat_survives_a_failed_send(monkeypatch):
    """PX4 flies home when the ground station goes silent."""
    drone = DroneController('udp://127.0.0.1:0')
    drone.remote = ('127.0.0.1', 1)
    sent = []

    def send(message):
        sent.append(message)
        raise OSError('network is down')
    drone._send = send
    monkeypatch.setattr('gateway.drone.asyncio.sleep', lambda s, sleep=asyncio.sleep: sleep(0.001))
    await drone.connect()
    await asyncio.wait_for(until(lambda: len(sent) > 2), 1)
    drone.close()


async def until(true):
    while not true():
        await asyncio.sleep(0)
