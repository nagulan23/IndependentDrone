"""Companion process: hold the safety limits, whatever is commanded. supervisor.py decides; this
node reads the sensors, tells PX4, and answers over HTTP.

Port 8101: GET /supervisor for everyone; GET /flight, POST /fly, /take_off, /land, /tilt and /contact only
for the drone service on this computer. Port 8093: GET /guard, as the obstacle guard before it.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import threading
import time

import rclpy
from px4_msgs.msg import (
    BatteryStatus, OffboardControlMode, TrajectorySetpoint, VehicleCommand, VehicleGlobalPosition, VehicleLandDetected, VehicleStatus)
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.car_detection import yaw_of
from drone_companion.limits import Limits
from drone_companion.snapshot_server import SnapshotServer
from drone_companion.supervisor import LOITER, OFFBOARD, Refused, RETURN, Scan, SCAN_MAX_AGE_S, Seen, Supervisor, TAKEOFF

RATE_HZ = 20
MODES = {'offboard': (OFFBOARD, 6, 0), 'hold': (LOITER, 4, 3), 'return': (RETURN, 4, 5)}  # nav_state, PX4 mode
GIMBAL_CONFIGURE, GIMBAL_PITCHYAW = 1001, 1000
TAKE_OFF_AGAIN_S = 1.0  # PX4 may refuse to arm at first


class SupervisorNode(Node):

    def __init__(self):
        super().__init__('supervisor_node')
        path = self.declare_parameter('limits_file', os.environ.get('LIMITS_FILE', '')).value
        self.limits = Limits.load(path)  # no limits, no supervisor: fails here
        self.supervisor = Supervisor(self.limits)
        self.lock = threading.Lock()
        self.pose = VehiclePose(self)
        self.status = self.battery = self.scan = self.sea = None
        self.landed = True
        self.scan_at = self.stepped_at = self.lifted_at = 0.0
        self.commands = self.create_publisher(VehicleCommand, '/fmu/in/vehicle_command_v1', 10)
        self.offboard_mode = self.create_publisher(OffboardControlMode, '/fmu/in/offboard_control_mode', 10)
        self.setpoints = self.create_publisher(TrajectorySetpoint, '/fmu/in/trajectory_setpoint', 10)
        self.result_pub = self.create_publisher(String, '/companion/guard', 10)

        def listen(kind, topic, heard):
            self.create_subscription(kind, topic, heard, qos_profile_sensor_data)
        listen(VehicleStatus, '/fmu/out/vehicle_status_v5', lambda m: setattr(self, 'status', m))
        listen(BatteryStatus, '/fmu/out/battery_status_v1', lambda m: setattr(self, 'battery', m))
        listen(VehicleLandDetected, '/fmu/out/vehicle_land_detected', lambda m: setattr(self, 'landed', m.landed))
        listen(VehicleGlobalPosition, '/fmu/out/vehicle_global_position', lambda m: setattr(self, 'sea', m.alt))
        listen(LaserScan, '/lidar/scan', self.on_scan)
        self.guard_server = SnapshotServer('guard', 8093)
        self.server = ThreadingHTTPServer(('0.0.0.0', 8101), make_handler(self))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.ticks = 0
        self.told = (None, None)
        self.create_timer(1.0 / RATE_HZ, self.tick)
        self.get_logger().info(f'Supervisor started with {path}: {self.limits}')

    def on_scan(self, msg):
        self.scan, self.scan_at = Scan(list(msg.ranges), msg.angle_min, msg.angle_increment, msg.range_max), time.monotonic()

    def look(self):
        """What the drone knows now, or None while PX4 or its height is unknown."""
        odometry, height, now = self.pose.odometry, self.pose.height(), time.monotonic()
        if height is None or self.status is None:
            return None
        battery = self.battery.remaining if self.battery else -1
        return Seen(
            now=now, at=(float(odometry.position[0]), float(odometry.position[1]), height),
            velocity=(float(odometry.velocity[0]), float(odometry.velocity[1]), -float(odometry.velocity[2])),
            heading=yaw_of(odometry.q), nav_state=self.status.nav_state,
            flying=self.status.arming_state == VehicleStatus.ARMING_STATE_ARMED and not self.landed,
            battery=None if battery < 0 else 100.0 * float(battery),
            scan=self.scan if now - self.scan_at < SCAN_MAX_AGE_S else None)

    def tick(self):
        seen = self.look()
        if seen is None:
            return  # no setpoints either: PX4 then leaves Offboard into its own failsafe
        with self.lock:
            command = self.supervisor.step(seen)
            blocked = self.supervisor.blocked
            now = (blocked and blocked['reason'], self.supervisor.returning)
            guard = self.supervisor.guard()
        self.stepped_at = seen.now
        if now != self.told:  # once for each reason, not at every repeat of a command
            self.told = now
            self.get_logger().warn(f'last stop: {blocked}; going home: {now[1]}')
        # Offboard is always offered, so PX4 accepts it the moment it is needed. The setpoints are not:
        # PX4's own modes use the same topic, and a zero among theirs keeps it from landing or taking off.
        self.offer()
        if command.mode == 'offboard':
            self.steer(command)
        if command.mode == 'take_off':
            self.lift(seen, command.up)
        elif command.mode == 'land':
            self.send(VehicleCommand.VEHICLE_CMD_NAV_LAND)
        elif command.mode:
            nav_state, main, sub = MODES[command.mode]
            if seen.nav_state != nav_state:
                self.send(VehicleCommand.VEHICLE_CMD_DO_SET_MODE, 1.0, float(main), float(sub))
        self.ticks += 1
        if self.ticks % 2 == 0:
            self.guard_server.update(guard, None)
            self.result_pub.publish(String(data=json.dumps(guard)))

    # --- To PX4 ----------------------------------------------------------------------------------
    def now_us(self):
        return int(self.get_clock().now().nanoseconds / 1000)

    def send(self, command, *params):
        cmd = VehicleCommand()
        cmd.timestamp = self.now_us()
        cmd.command = command
        for i, value in enumerate(params, 1):
            setattr(cmd, f'param{i}', value)
        cmd.target_system = cmd.target_component = 1
        cmd.source_system = cmd.source_component = 1
        cmd.from_external = True
        self.commands.publish(cmd)

    def offer(self):
        mode = OffboardControlMode()
        mode.timestamp = self.now_us()
        mode.velocity = True
        self.offboard_mode.publish(mode)

    def steer(self, command):
        nan = float('nan')
        setpoint = TrajectorySetpoint()
        setpoint.timestamp = self.now_us()
        setpoint.position = [nan, nan, nan]
        north, east, up = command.velocity
        setpoint.velocity = [float(north), float(east), float(-up)]
        setpoint.yaw = nan if command.yaw is None else float(command.yaw)
        setpoint.yawspeed = nan
        self.setpoints.publish(setpoint)

    def lift(self, seen, up):
        """Arm, then PX4's own takeoff, which wants the height above the sea."""
        if self.sea is None or seen.now - self.lifted_at < TAKE_OFF_AGAIN_S:
            return
        self.lifted_at = seen.now
        if self.status.arming_state != VehicleStatus.ARMING_STATE_ARMED:
            self.send(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, 1.0)
        elif seen.nav_state != TAKEOFF:
            nan = float('nan')
            self.send(VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF, 0.0, 0.0, 0.0, nan, nan, nan, float(self.sea - seen.at[2] + up))

    def tilt(self, degrees):
        nan = float('nan')
        self.send(GIMBAL_CONFIGURE, 1.0, 1.0, -1.0, -1.0)  # PX4 obeys only the one in control
        self.send(GIMBAL_PITCHYAW, float(degrees), 0.0, nan, nan)

    # --- Answers -----------------------------------------------------------------------------------
    def report(self):
        with self.lock:
            s = self.supervisor
            return {'state': s.state(), 'nearest_m': None if s.nearest is None else round(s.nearest, 2),
                    'limits': self.limits.as_dict(), 'age_ms': int((time.monotonic() - self.stepped_at) * 1000)}

    def flight(self):
        """For the drone service: where the drone is and how its last target went."""
        with self.lock:
            s, seen = self.supervisor, self.supervisor.seen
            q = self.pose.camera_q()
            return {
                'position': None if seen is None else dict(zip(('north', 'east', 'up'), seen.at)),
                'heading': None if seen is None else math.degrees(seen.heading) % 360,
                'tilt': None if q is None else math.degrees(
                    math.asin(max(-1.0, min(1.0, 2 * (q[0] * q[2] - q[3] * q[1]))))),
                'flying': seen is not None and seen.flying,
                'battery_percent': None if seen is None else seen.battery, 'minutes_left': s.minutes_left(),
                'limits': self.limits.as_dict(), 'stopping': s.stopping,
                'target': s.target and {k: getattr(s.target, k) for k in ('id', 'state', 'error', 'reason')}}

    def fly(self, body):
        point, face = body['point'], body.get('face')
        with self.lock:
            target = self.supervisor.fly(
                tuple(float(point[k]) for k in ('north', 'east', 'up')), None if face is None else math.radians(face))
            return {'id': target.id}

    def take_off(self, body):
        with self.lock:
            return {'id': self.supervisor.take_off(float(body['up'])).id}

    def land(self, body):
        with self.lock:
            return {'id': self.supervisor.land().id}


def make_handler(node):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/supervisor':
                if not node.stepped_at:
                    return self.reply(503, {'error': 'PX4 gives no position yet'})
                return self.reply(200, node.report())
            if self.path == '/flight' and self.is_here():
                return self.reply(200, node.flight())
            return self.reply(404, {'error': 'not found'})

        def do_POST(self):
            if not self.is_here():
                return self.reply(403, {'error': 'only the drone service may command the supervisor'})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                flights = {'/fly': node.fly, '/take_off': node.take_off, '/land': node.land}
                if self.path in flights:
                    return self.reply(200, flights[self.path](body))
                if self.path == '/tilt':
                    node.tilt(float(body['tilt']))
                elif self.path == '/contact':
                    with node.lock:
                        node.supervisor.contact()
                else:
                    return self.reply(404, {'error': 'not found'})
                return self.reply(200, {})
            except Refused as refused:
                return self.reply(409, {'error': refused.error, 'reason': refused.reason})
            except (KeyError, TypeError, ValueError) as error:
                return self.reply(400, {'error': f'bad request: {error}'})

        def is_here(self):
            return self.client_address[0].startswith('127.')

        def log_message(self, *args):
            pass

    return Handler


def main(args=None):
    rclpy.init(args=args)
    node = SupervisorNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.server.shutdown()
        node.guard_server.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
