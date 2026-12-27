"""Companion node: sweep an area for things of a given colour and report candidates.

The ground starts a search (colour, rectangle, height), the drone flies the sweep by itself,
watches with the downward-pointing gimbal camera, and keeps each candidate's best frame and
position. The ground looks at the frames and decides. The safety supervisor still overrides the
flight; a stop ends the search as "blocked".
"""
import json
import math
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
from cv_bridge import CvBridge
import rclpy
from px4_msgs.msg import VehicleCommand, VehicleGlobalPosition
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from drone_companion.altitude import VehiclePose
from drone_companion.car_detection import ground_offset, ray_to, yaw_of
from drone_companion.height_estimation import quaternion_to_matrix
from drone_companion.pictures import PICTURES
from drone_companion.sweep_plan import Candidates, footprint, lawnmower, oblique_lane
from drone_companion.target_detection import crop_around, detect_colour, detect_standout, known_colours

METRES_PER_DEGREE = 111320.0
ARRIVE_M = 2.0
ARRIVE_HEIGHT_M = 1.0
WAYPOINT_TIMEOUT_S = 60.0
MIN_LOOK_DOWN = 0.6   # the camera must look at least this steeply down (sine of the angle)
OBJECT_HEIGHT_M = 0.15  # where on the thing the line of sight is aimed (looking down)
OBLIQUE_OBJECT_HEIGHT_M = 0.5   # tilted views are for upright things: aim at their middle
OBLIQUE_MIN_LOOK_DOWN = 0.14    # at least about 8 degrees below the horizon
OBLIQUE_MAX_RANGE_M = 18.0      # farther than this a position is only a rough guess
ANY_MERGE_M = 3.0      # 'any' also finds big things such as vans, whose middle is less exact
AREA_MARGIN_M = 2.0    # 'any' would otherwise report everything around the area too
LOOKS = ('down', 'forward', 'wiper')


class SearchNode(Node):

    def __init__(self):
        super().__init__('search_node')
        self.camera_forward = self.declare_parameter('camera_forward_meters', 0.12).value
        self.mount_height = self.declare_parameter('camera_ground_height', 0.09).value
        port = self.declare_parameter('http_port', 8094).value
        self.bridge = CvBridge()
        self.pose = VehiclePose(self)
        self.global_position = None
        self.guard = {}
        self.intrinsics = None
        self.half_fov = None
        self.lock = threading.Lock()
        self.reset()
        self.commands = self.create_publisher(VehicleCommand, '/fmu/in/vehicle_command_v1', 10)
        self.create_subscription(
            VehicleGlobalPosition, '/fmu/out/vehicle_global_position',
            lambda m: setattr(self, 'global_position', m), qos_profile_sensor_data)
        self.create_subscription(String, '/companion/guard', self.on_guard, 10)
        self.create_subscription(CameraInfo, '/camera/camera_info', self.on_info, 10)
        # Listening to the camera costs CPU even when idle (about a megabyte, ten times a
        # second), and it slowed the car tracker down; so only listen while searching.
        self.image_sub = None
        self.create_timer(0.2, self.step)
        self.server = ThreadingHTTPServer(('0.0.0.0', port), self.make_handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.get_logger().info('Search node started')

    # --- state ---------------------------------------------------------------------------
    def reset(self):
        self.state = 'idle'
        self.reason = None
        self.colour = None
        self.altitude = None
        self.speed = 4.0
        self.waypoints = []
        self.index = 0
        self.sent_index = -1
        self.leg_started = 0.0
        self.candidates = Candidates()
        self.datum = None
        self.look = 'down'
        self.min_look = MIN_LOOK_DOWN
        self.max_range = None
        self.object_height = OBJECT_HEIGHT_M
        self.bounds = None
        self.pictures_seen = 0

    def on_guard(self, msg):
        try:
            self.guard = json.loads(msg.data)
        except ValueError:
            pass

    def on_info(self, msg):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])
        self.half_fov = math.atan(msg.width / 2.0 / msg.k[0])

    def here(self):
        o = self.pose.odometry
        return (float(o.position[0]), float(o.position[1])) if o is not None else None

    # --- starting and stopping ---------------------------------------------------------
    def start(self, params):
        colour = params.get('colour')
        if colour not in (*known_colours(), 'any'):
            raise ValueError(f'colour must be any or one of {", ".join(known_colours())}')
        area = params.get('area') or {}
        try:
            n0, n1 = float(area['north_min']), float(area['north_max'])
            e0, e1 = float(area['east_min']), float(area['east_max'])
        except (KeyError, TypeError, ValueError):
            raise ValueError('area needs north_min, north_max, east_min, east_max (metres from home)')
        if n1 <= n0 or e1 <= e0:
            raise ValueError('the area has no size')
        altitude = float(params.get('altitude', 6.0))
        if not 2.0 <= altitude <= 40.0:
            raise ValueError('altitude must be between 2 and 40 m')
        if self.half_fov is None or self.global_position is None or self.here() is None:
            raise ValueError('the drone does not know its position or camera yet')
        if self.pose.height() is None or self.pose.height() < 1.0:
            raise ValueError('the drone is not flying')
        look = params.get('look', 'down')
        if look not in LOOKS:
            raise ValueError(f'look must be one of {", ".join(LOOKS)}')
        pitch = float(params.get('pitch_deg', 35.0))
        if look != 'down' and not 15.0 <= pitch <= 60.0:
            raise ValueError('pitch_deg (degrees below the horizon) must be between 15 and 60')
        with self.lock:
            self.reset()
            self.colour, self.altitude = colour, altitude
            self.look = look
            if look != 'down':
                self.min_look, self.max_range = OBLIQUE_MIN_LOOK_DOWN, OBLIQUE_MAX_RANGE_M
                self.object_height = float(params.get('object_height', OBLIQUE_OBJECT_HEIGHT_M))
                self.candidates = Candidates(merge_radius=2.5)
            else:
                self.object_height = float(params.get('object_height', OBJECT_HEIGHT_M))
            if colour == 'any':
                self.candidates = Candidates(merge_radius=ANY_MERGE_M)
                self.bounds = (n0 - AREA_MARGIN_M, n1 + AREA_MARGIN_M,
                               e0 - AREA_MARGIN_M, e1 + AREA_MARGIN_M)
            self.speed = float(params.get('speed', 4.0))
            lane = (footprint(altitude, self.half_fov) if look == 'down'
                    else oblique_lane(altitude, self.half_fov, pitch))
            self.waypoints = lawnmower(n0, n1, e0, e1, lane, float(params.get('overlap', 0.3)))
            self.datum = (float(self.global_position.lat), float(self.global_position.lon),
                          *self.here())
            self.state = 'searching'
            self.leg_started = time.monotonic()
        self.get_logger().info(f'Search for {colour}: {len(self.waypoints)} waypoints at {altitude} m')

    def stop(self, hold=True):
        """End the sweep. With hold=False the ground is about to fly the drone itself."""
        with self.lock:
            if self.state == 'searching':
                self.state, self.reason = 'stopped', 'stopped by the ground'
        here = self.here()
        if hold and here and self.datum:
            self.fly_to(*here, self.pose.height() or 0.0)

    # --- flying ---------------------------------------------------------------------------
    def lat_lon(self, north, east):
        lat0, lon0, n0, e0 = self.datum
        lat = lat0 + (north - n0) / METRES_PER_DEGREE
        return lat, lon0 + (east - e0) / (METRES_PER_DEGREE * math.cos(math.radians(lat0)))

    def fly_to(self, north, east, height):
        lat, lon = self.lat_lon(north, east)
        # Altitude above sea level = where we are now, plus the height still to gain.
        alt = float(self.global_position.alt) + (height - (self.pose.height() or height))
        cmd = VehicleCommand()
        cmd.timestamp = int(self.get_clock().now().nanoseconds / 1000)
        cmd.command = VehicleCommand.VEHICLE_CMD_DO_REPOSITION
        cmd.param1, cmd.param2, cmd.param4 = float(self.speed), 1.0, float('nan')
        cmd.param5, cmd.param6, cmd.param7 = lat, lon, alt
        cmd.target_system = cmd.target_component = 1
        cmd.source_system = cmd.source_component = 1
        cmd.from_external = True
        self.commands.publish(cmd)

    def listen(self, on):
        if on and self.image_sub is None:
            self.image_sub = self.create_subscription(
                Image, '/camera/image_raw', self.on_image, PICTURES)
        elif not on and self.image_sub is not None:
            self.destroy_subscription(self.image_sub)
            self.image_sub = None

    def step(self):
        self.listen(self.state == 'searching')
        with self.lock:
            if self.state != 'searching':
                return
            here, height = self.here(), self.pose.height()
            if here is None or height is None:
                return
            if self.guard.get('state') == 'blocked' and self.guard.get('blocked'):
                stop = self.guard['blocked']
                self.state, self.reason = 'blocked', (
                    f"stopped by the safety supervisor ({stop['reason']})" if stop['obstacle_meters'] is None
                    else f"stopped by the obstacle guard ({stop['obstacle_meters']} m ahead)")
                return
            if self.index >= len(self.waypoints):
                self.state = 'finished'
                return
            north, east = self.waypoints[self.index]
            if self.sent_index != self.index:
                self.sent_index, self.leg_started = self.index, time.monotonic()
                self.fly_to(north, east, self.altitude)
            elif (math.hypot(north - here[0], east - here[1]) < ARRIVE_M
                  and abs(height - self.altitude) < ARRIVE_HEIGHT_M):
                self.index += 1
            elif time.monotonic() - self.leg_started > WAYPOINT_TIMEOUT_S:
                self.state, self.reason = 'failed', f'could not reach waypoint {self.index + 1}'

    # --- looking ---------------------------------------------------------------------------
    def on_image(self, msg):
        self.pictures_seen += 1
        if self.state != 'searching' or self.intrinsics is None:
            return
        camera_q, height, here = self.pose.camera_q(), self.pose.height(), self.here()
        if camera_q is None or height is None or here is None or not self.pose.gimbal_settled():
            return
        frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        if self.colour == 'any':
            blobs = detect_standout(frame, self.ground_part(frame.shape, camera_q, height))
        else:
            blobs = detect_colour(frame, self.colour)
        if not blobs:
            return
        heading = yaw_of(self.pose.odometry.q)
        for blob in blobs:
            ray = ray_to(blob['center'], self.intrinsics, camera_q)
            if ray[2] < self.min_look:
                continue  # not looking down enough: the position would be a long guess
            offset = ground_offset(ray, height + self.mount_height, self.object_height)
            if offset is None:
                continue
            if self.max_range is not None and math.hypot(*offset) > self.max_range:
                continue
            north = here[0] + self.camera_forward * math.cos(heading) + offset[0]
            east = here[1] + self.camera_forward * math.sin(heading) + offset[1]
            if self.bounds and not (self.bounds[0] <= north <= self.bounds[1]
                                    and self.bounds[2] <= east <= self.bounds[3]):
                continue
            h, w = frame.shape[:2]
            off_centre = math.hypot(blob['center'][0] / w - 0.5, blob['center'][1] / h - 0.5)
            quality = blob['area'] / (1.0 + 3.0 * off_centre)
            if self.colour == 'any':
                # Someone must recognise it: a view from 45 degrees shows its sides as well as
                # its top, and straight down even a van is only a white rectangle.
                quality = blob['area'] * 2.0 * ray[2] * math.sqrt(max(0.0, 1.0 - ray[2] ** 2))
            with self.lock:
                self.candidates.add(north, east, quality,
                                    lambda box=blob['box']: self.pictures(frame, box))

    def ground_part(self, shape, camera_q, height):
        """Which pixels look steeply enough at the ground, near enough to place a thing."""
        fx, fy, cx, cy = self.intrinsics
        down = quaternion_to_matrix(camera_q)[2]
        right = (np.arange(shape[1]) - cx) / fx
        below = (np.arange(shape[0])[:, None] - cy) / fy
        steep = (down[0] + down[1] * right + down[2] * below) / np.sqrt(1 + right ** 2 + below ** 2)
        least = self.min_look
        if self.max_range is not None:
            least = max(least, height / math.hypot(height, self.max_range))
        return steep >= least

    @staticmethod
    def pictures(frame, box):
        """The whole frame with the thing marked, for people, and a clean crop for the model."""
        x, y, w, h = box
        shown = frame.copy()
        cv2.rectangle(shown, (x - 4, y - 4), (x + w + 4, y + h + 4), (0, 255, 255), 2)
        return {'.jpg': cv2.imencode('.jpg', shown)[1].tobytes(),
                '/crop.jpg': cv2.imencode('.jpg', crop_around(frame, box))[1].tobytes()}

    # --- HTTP -------------------------------------------------------------------------------
    def status(self):
        with self.lock:
            here = self.here()
            return {'state': self.state, 'reason': self.reason, 'colour': self.colour,
                    'look': self.look,
                    'altitude': self.altitude, 'waypoint': min(self.index + 1, len(self.waypoints)),
                    'waypoints': len(self.waypoints),
                    'drone_north_meters': None if here is None else round(here[0], 2),
                    'drone_east_meters': None if here is None else round(here[1], 2),
                    'candidates': len(self.candidates.confirmed()),
                    'pictures': self.pictures_seen}

    def candidate_list(self):
        with self.lock:
            out = []
            for c in self.candidates.confirmed():
                lat, lon = self.lat_lon(c['north'], c['east'])
                out.append({'id': c['id'], 'north_meters': round(c['north'], 2),
                            'east_meters': round(c['east'], 2), 'latitude': lat, 'longitude': lon,
                            'sightings': c['sightings'], 'frame': f"/candidates/{c['id']}.jpg",
                            'crop': f"/candidates/{c['id']}/crop.jpg"})
            return out

    def picture_at(self, path):
        """/candidates/<id>.jpg or /candidates/<id>/crop.jpg, or None."""
        found = re.fullmatch(r'/candidates/(\d+)(\.jpg|/crop\.jpg)', path)
        if not found:
            return None
        with self.lock:
            for c in self.candidates.confirmed():
                if c['id'] == int(found[1]):
                    return c['frame'][found[2]]
        return None

    def make_handler(self):
        node = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, code, body, kind='application/json'):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == '/search':
                    self.reply(200, node.status())
                elif self.path == '/candidates':
                    self.reply(200, {'candidates': node.candidate_list()})
                elif self.path.startswith('/candidates/') and self.path.endswith('.jpg'):
                    frame = node.picture_at(self.path)
                    self.reply(*( (200, frame, 'image/jpeg') if frame else (404, {'error': 'no such candidate'}) ))
                else:
                    self.reply(404, {'error': 'not found'})

            def do_POST(self):
                try:
                    size = int(self.headers.get('Content-Length') or 0)
                    params = json.loads(self.rfile.read(size) or b'{}')
                    if self.path == '/search/start':
                        node.start(params)
                    elif self.path == '/search/stop':
                        node.stop(hold=params.get('hold', True) is not False)
                    else:
                        return self.reply(404, {'error': 'not found'})
                    self.reply(200, node.status())
                except (ValueError, KeyError) as error:
                    self.reply(400, {'error': str(error)})

            def log_message(self, *args):
                pass

        return Handler


def main(args=None):
    rclpy.init(args=args)
    node = SearchNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.server.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
