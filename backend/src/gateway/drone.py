"""Ground-station side of the MAVLink link to PX4 (SITL on drone-vm).

We bind a UDP port; PX4 sends to it, and we reply to the address it came from.
"""
import asyncio
import logging
import math
import time

from contracts.gateway import Telemetry
from pymavlink.dialects.v20 import common as mavlink

log = logging.getLogger('mavlink')

# We are a ground station: system 255, component 190 (MAV_COMP_ID_MISSIONPLANNER).
SYSTEM_ID = 255
COMPONENT_ID = 190
TARGET_SYSTEM = 1
TARGET_COMPONENT = 1

PX4_AUTO_SUBMODES = {
    1: 'READY', 2: 'TAKEOFF', 3: 'HOLD', 4: 'MISSION', 5: 'RTL', 6: 'LAND',
    7: 'RTGS', 8: 'FOLLOW_ME', 9: 'PRECLAND',
}
PX4_MAIN_MODES = {1: 'MANUAL', 2: 'ALTCTL', 3: 'POSCTL', 5: 'ACRO', 6: 'OFFBOARD', 7: 'STABILIZED'}


def decode_px4_mode(custom_mode):
    """PX4's heartbeat custom_mode: main mode in bits 16-23, sub mode in 24-31."""
    main = (custom_mode >> 16) & 0xff
    sub = (custom_mode >> 24) & 0xff
    if main == 4:
        return PX4_AUTO_SUBMODES.get(sub, 'AUTO')
    return PX4_MAIN_MODES.get(main, f'MODE_{main}')


def result_name(result):
    """ACCEPTED, DENIED, TEMPORARILY_REJECTED, ... for a MAV_RESULT number."""
    known = mavlink.enums['MAV_RESULT'].get(result)
    return known.name.removeprefix('MAV_RESULT_') if known else str(result)


class DroneController(asyncio.DatagramProtocol):

    def __init__(self, system_address='udp://:14550'):
        host, _, port = system_address.removeprefix('udp://').partition(':')
        self.bind_host = host or '0.0.0.0'
        self.port = int(port or 14550)
        self.transport = None
        self.remote = None  # (address, port) of PX4, learned from its first packet
        # Hands each packed message to our write().
        self.mav = mavlink.MAVLink(self, srcSystem=SYSTEM_ID, srcComponent=COMPONENT_ID)
        self.mav.robust_parsing = True  # a damaged packet is skipped, not an exception
        self.pending_acks = {}
        self.heartbeat_task = None
        self.last_heartbeat_at = None
        self.home_amsl_m = None
        self.amsl_m = None
        self.climb_target_m = None
        self.has_gimbal_control = False
        self.state = Telemetry()

    # --- Link -------------------------------------------------------------------------------
    @property
    def is_connected(self):
        """True while PX4 heartbeats keep arriving."""
        return self.last_heartbeat_at is not None and time.monotonic() - self.last_heartbeat_at < 3

    def telemetry(self):
        return self.state.model_copy(update={'connected': self.is_connected})

    async def connect(self):
        """Bind the UDP port and start the ground-station heartbeat. Does not wait for the vehicle."""
        if self.transport:
            return
        await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=(self.bind_host, self.port))
        self.heartbeat_task = asyncio.create_task(self._heartbeats())
        log.info('Listening for PX4 on UDP %s:%s', self.bind_host, self.port)

    async def wait_for_vehicle(self, timeout=15.0):
        """True once a PX4 heartbeat and a position have arrived, false on timeout."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.is_connected and self.amsl_m is not None:
                return True
            await asyncio.sleep(0.1)
        return False

    def close(self):
        if self.heartbeat_task:
            self.heartbeat_task.cancel()
        if self.transport:
            self.transport.close()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.remote = addr
        for message in self.mav.parse_buffer(data) or []:
            self._on_message(message)

    def error_received(self, exc):
        log.error('socket error: %s', exc)

    def write(self, packet):
        self.transport.sendto(packet, self.remote)

    def _on_message(self, m):
        kind = m.get_type()
        if kind == 'GLOBAL_POSITION_INT':
            s = self.state
            s.latitude = m.lat / 1e7
            s.longitude = m.lon / 1e7
            s.relativeAltitudeMeters = m.relative_alt / 1e3
            s.groundSpeedMetersPerSecond = math.hypot(m.vx, m.vy) / 100
            s.headingDegrees = None if m.hdg == 65535 else m.hdg / 100
            self.amsl_m = m.alt / 1e3
            self.home_amsl_m = self.amsl_m - m.relative_alt / 1e3
        elif kind == 'HEARTBEAT' and m.get_srcSystem() == TARGET_SYSTEM:
            if m.type == mavlink.MAV_TYPE_GCS:
                return
            self.last_heartbeat_at = time.monotonic()
            self.state.isArmed = bool(m.base_mode & mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            self.state.flightMode = decode_px4_mode(m.custom_mode)
        elif kind == 'SYS_STATUS':
            self.state.batteryRemainingPercent = m.battery_remaining if m.battery_remaining >= 0 else None
        elif kind == 'COMMAND_ACK':
            waiter = self.pending_acks.get(m.command)
            if waiter and not waiter.done():
                waiter.set_result(m.result)

    def _send(self, message):
        if not self.transport or not self.remote:
            raise RuntimeError('No PX4 packets received yet; is the simulation linked to this Mac?')
        self.mav.send(message)

    async def _heartbeats(self):
        while True:
            await asyncio.sleep(1)
            if self.remote:
                try:
                    self._send(mavlink.MAVLink_heartbeat_message(
                        mavlink.MAV_TYPE_GCS, mavlink.MAV_AUTOPILOT_INVALID, 0, 0, mavlink.MAV_STATE_ACTIVE, 3))
                except Exception as error:  # keep trying: without heartbeats PX4 flies home
                    log.error('heartbeat not sent: %s', error)

    async def _command(self, command, p1=0, p2=0, p3=0, p4=0, p5=0, p6=0, p7=0, timeout=3.0):
        """Send a COMMAND_LONG and wait for PX4's acknowledgement; answers with the MAV_RESULT name."""
        for _ in range(3):
            ack = self.pending_acks[command] = asyncio.get_running_loop().create_future()
            try:
                self._send(mavlink.MAVLink_command_long_message(
                    TARGET_SYSTEM, TARGET_COMPONENT, command, 0, p1, p2, p3, p4, p5, p6, p7))
                return result_name(await asyncio.wait_for(ack, timeout))
            except TimeoutError:
                continue
            finally:
                # A newer sender of the same command may already be waiting; leave its place alone.
                if self.pending_acks.get(command) is ack:
                    del self.pending_acks[command]
        raise RuntimeError(f'No acknowledgement from PX4 for command {command}')

    def _require_vehicle(self):
        if not self.is_connected or self.amsl_m is None:
            raise RuntimeError('Vehicle not connected')

    def _require_flying(self):
        self._require_vehicle()
        if not self.state.isArmed:
            raise RuntimeError('Vehicle is not flying; take off first')

    # --- Commands ---------------------------------------------------------------------------
    async def arm(self, retry_for=20.0, poll=1.0):
        """PX4 rejects arming "temporarily" for a few seconds after we connect, so retry for a while."""
        self._require_vehicle()
        retry_until = time.monotonic() + retry_for
        while True:
            result = await self._command(mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            if result != 'TEMPORARILY_REJECTED' or time.monotonic() > retry_until:
                break
            await asyncio.sleep(poll)
        if result != 'ACCEPTED':
            raise RuntimeError(f'Arming refused: {result}')
        end = time.monotonic() + 5
        while not self.state.isArmed and time.monotonic() < end:
            await asyncio.sleep(0.1)
        if not self.state.isArmed:
            raise RuntimeError('Vehicle did not report armed')
        return {'status': 'ARMED'}

    async def takeoff(self, altitude=5.0):
        self._require_vehicle()
        log.info('Arming and taking off to %s m...', altitude)
        if not self.state.isArmed:
            await self.arm()
        # NAV_TAKEOFF altitude (param 7) is above mean sea level.
        result = await self._command(mavlink.MAV_CMD_NAV_TAKEOFF, p7=self.home_amsl_m + altitude)
        if result != 'ACCEPTED':
            raise RuntimeError(f'Takeoff refused: {result}')
        self.climb_target_m = altitude
        return {'status': 'TAKEOFF_INITIATED', 'altitude': altitude}

    async def wait_for_climb(self, timeout=60.0):
        """Wait for the last takeoff to get within 0.5 m of its altitude; at once if none is under way."""
        end = time.monotonic() + timeout
        while self.climb_target_m is not None:
            if self.state.relativeAltitudeMeters >= self.climb_target_m - 0.5:
                self.climb_target_m = None
            elif time.monotonic() > end:
                raise RuntimeError(f'Did not reach {self.climb_target_m:g} m in {timeout:g} s')
            else:
                await asyncio.sleep(0.2)

    async def land(self):
        self._require_vehicle()
        self.climb_target_m = None
        log.info('Landing...')
        result = await self._command(mavlink.MAV_CMD_NAV_LAND)
        if result != 'ACCEPTED':
            raise RuntimeError(f'Landing refused: {result}')
        return {'status': 'LANDING_INITIATED'}

    async def hold(self):
        """Stop where we are and keep the height (PX4's Hold mode)."""
        self._require_vehicle()
        self.climb_target_m = None
        result = await self._command(mavlink.MAV_CMD_DO_SET_MODE, 1, 4, 3)  # custom mode: AUTO, LOITER
        if result != 'ACCEPTED':
            raise RuntimeError(f'Hold refused: {result}')
        return {'status': 'HOLDING'}

    async def precision_land(self):
        """Land where PX4 is told the landing target is. The companion streams that position to PX4."""
        self._require_flying()
        self.climb_target_m = None
        log.info('Precision landing...')
        result = await self._command(mavlink.MAV_CMD_DO_SET_MODE, 1, 4, 9)  # custom mode: AUTO, PRECLAND
        if result != 'ACCEPTED':
            raise RuntimeError(f'Precision landing refused: {result}')
        return {'status': 'PAD_LANDING_INITIATED'}

    async def return_to_launch(self):
        self._require_vehicle()
        self.climb_target_m = None
        result = await self._command(mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH)
        if result != 'ACCEPTED':
            raise RuntimeError(f'Return to launch refused: {result}')
        return {'status': 'RTL_INITIATED'}

    async def point_gimbal(self, pitch, yaw, pitch_rate=math.nan, yaw_rate=math.nan):
        """Point the camera gimbal. Pitch is negative below the horizon (-90 looks straight down);
        yaw is degrees relative to the drone's nose. Rates in deg/s (NaN: PX4's default)."""
        self._require_vehicle()
        for _ in range(2):
            had_control = self.has_gimbal_control
            if not had_control:
                # PX4 ignores gimbal commands until a sender is made the primary controller.
                taken = await self._command(
                    mavlink.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE, SYSTEM_ID, COMPONENT_ID,
                    -1, -1)  # leave the secondary controller as it is
                if taken != 'ACCEPTED':
                    raise RuntimeError(f'Could not take gimbal control: {taken}')
                self.has_gimbal_control = True
            # No lock flags: follow the drone. Device 0: the only gimbal.
            result = await self._command(mavlink.MAV_CMD_DO_GIMBAL_MANAGER_PITCHYAW, pitch, yaw, pitch_rate, yaw_rate)
            if result == 'ACCEPTED' or not had_control:
                break
            self.has_gimbal_control = False  # the drone service has taken it since; take it back
        if result != 'ACCEPTED':
            raise RuntimeError(f'Gimbal command refused: {result}')
        return {'status': 'GIMBAL_POINTING', 'pitchDegrees': pitch, 'yawDegrees': yaw}

    async def fly_to(self, latitude, longitude, altitude=5.0):
        """Fly to a GPS position; altitude is metres above the takeoff point."""
        self._require_flying()
        self.climb_target_m = None
        log.info('Flying to %s, %s at %s m...', latitude, longitude, altitude)
        self._send(mavlink.MAVLink_command_int_message(
            TARGET_SYSTEM, TARGET_COMPONENT,
            mavlink.MAV_FRAME_GLOBAL,  # altitude above mean sea level
            mavlink.MAV_CMD_DO_REPOSITION, 0, 0,
            -1,  # default speed
            1,  # switch to hold mode so the reposition is accepted
            0,
            math.nan,  # keep current heading
            round(latitude * 1e7), round(longitude * 1e7), self.home_amsl_m + altitude))
        return {'status': 'FLY_TO_INITIATED', 'latitude': latitude, 'longitude': longitude, 'altitude': altitude}
