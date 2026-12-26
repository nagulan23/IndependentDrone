"""Companion node: live camera video to a browser over WebRTC.

The browser's offer arrives through the Mac backend (POST /video/offer); the video then goes
straight from here to the browser. A camera is listened to only while somebody watches it,
because an extra listener costs CPU that the vision nodes need. Needs aiortc, which
simulation/phase6_build.sh installs in a folder of its own.
"""
import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from av import VideoFrame
from cv_bridge import CvBridge
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile
from sensor_msgs.msg import Image

CAMERAS = {'gimbal': '/camera/image_raw', 'down': '/down_camera/image_raw'}
CLOCK = 90000        # RTP video clock
MAX_VIEWERS = 2      # each viewer costs an encoder
ANSWER_TIMEOUT_S = 10
# Reliable, not best effort: a picture is about a megabyte in many packets, and losing one packet
# loses the picture. Measured on the VM: 9.5 pictures a second against 3.0.
PICTURES = QoSProfile(depth=1)
CONNECT_TIMEOUT_S = 20
# Browser and drone share a network. Without this aiortc would ask Google's server for our address.
LOCAL_ONLY = RTCConfiguration(iceServers=[])


class Full(Exception):
    """Too many people are watching already."""


class CameraTrack(VideoStreamTrack):
    """The newest frame each time one is wanted; frames nobody had time for are dropped."""

    def __init__(self):
        super().__init__()
        self.newest = None
        self.arrived = asyncio.Event()
        self.started = time.monotonic()
        self.sent = 0

    def offer(self, picture):
        self.newest = picture
        self.arrived.set()

    async def recv(self):
        await self.arrived.wait()
        self.arrived.clear()
        frame = VideoFrame.from_ndarray(self.newest, format='bgr24')
        frame.pts = int((time.monotonic() - self.started) * CLOCK)
        frame.time_base = Fraction(1, CLOCK)
        self.sent += 1
        return frame


def without_addresses(sdp):
    """An offer without the browser's own addresses, so the drone waits for the browser to call.

    The browser hides its addresses behind made-up names. One that resolves gives the Mac's Wi-Fi
    address, the reply comes from the VM network's address instead, and the connection fails.
    Leaving out the end mark as well tells aiortc that addresses may still turn up.
    """
    return ''.join(line for line in sdp.splitlines(keepends=True)
                   if not line.startswith(('a=candidate:', 'a=end-of-candidates')))


class Viewers:
    """The WebRTC connections. Everything here runs on one asyncio loop in its own thread."""

    def __init__(self, on_change=lambda cameras: None):
        self.on_change = on_change  # called with the set of cameras being watched
        self.viewers = []  # [(connection, track, camera)]
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def answer(self, sdp, camera):
        """Accept a browser's offer; returns the answer's SDP. Called from any thread."""
        task = asyncio.run_coroutine_threadsafe(self._answer(sdp, camera), self.loop)
        return task.result(ANSWER_TIMEOUT_S)

    def show(self, camera, picture):
        """A new picture from a camera. Called from the ROS thread."""
        self.loop.call_soon_threadsafe(self._show, camera, picture)

    def status(self):
        return [{'camera': camera, 'state': pc.connectionState, 'frames': track.sent}
                for pc, track, camera in list(self.viewers)]

    def _show(self, camera, picture):
        for _, track, watched in self.viewers:
            if watched == camera:
                track.offer(picture)

    async def _answer(self, sdp, camera):
        if len(self.viewers) >= MAX_VIEWERS:
            raise Full(f'{MAX_VIEWERS} viewers are already watching')
        pc, track = RTCPeerConnection(LOCAL_ONLY), CameraTrack()
        self.viewers.append((pc, track, camera))

        @pc.on('connectionstatechange')
        async def changed():
            if pc.connectionState in ('failed', 'closed', 'disconnected'):
                await self._drop(pc)

        try:
            await pc.setRemoteDescription(RTCSessionDescription(without_addresses(sdp), 'offer'))
            pc.addTrack(track)
            await pc.setLocalDescription(await pc.createAnswer())
        except Exception as error:
            await self._drop(pc)
            raise ValueError(f'unusable offer: {error}')
        self.loop.call_later(CONNECT_TIMEOUT_S, lambda: self.loop.create_task(self._give_up(pc)))
        self._changed()
        return pc.localDescription.sdp

    async def _give_up(self, pc):
        if pc.connectionState != 'connected':
            await self._drop(pc)

    async def _drop(self, pc):
        kept = [v for v in self.viewers if v[0] is not pc]
        if len(kept) == len(self.viewers):
            return
        self.viewers = kept
        self._changed()
        await pc.close()

    def _changed(self):
        self.on_change({camera for _, _, camera in self.viewers})


class VideoNode(Node):

    def __init__(self):
        super().__init__('video_node')
        port = self.declare_parameter('http_port', 8095).value
        self.bridge = CvBridge()
        self.watched = set()
        self.listening = {}
        self.viewers = Viewers(on_change=lambda cameras: setattr(self, 'watched', cameras))
        self.create_timer(0.2, self.listen)  # subscriptions change only on the ROS thread
        self.server = ThreadingHTTPServer(('0.0.0.0', port), make_handler(self.viewers))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.get_logger().info('Video node started')

    def listen(self):
        for camera in self.watched - set(self.listening):
            self.listening[camera] = self.create_subscription(
                Image, CAMERAS[camera], lambda msg, c=camera: self.on_image(c, msg), PICTURES)
        for camera in set(self.listening) - self.watched:
            self.destroy_subscription(self.listening.pop(camera))

    def on_image(self, camera, msg):
        self.viewers.show(camera, self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8'))


def make_handler(viewers):

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/video':
                self.reply(200, {'cameras': sorted(CAMERAS), 'viewers': viewers.status()})
            else:
                self.reply(404, {'error': 'not found'})

        def do_POST(self):
            if self.path != '/video/offer':
                return self.reply(404, {'error': 'not found'})
            try:
                offer = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                camera = offer.get('camera') or 'gimbal'
                if camera not in CAMERAS:
                    raise ValueError(f'camera must be one of {", ".join(sorted(CAMERAS))}')
                self.reply(200, {'type': 'answer', 'sdp': viewers.answer(offer['sdp'], camera)})
            except (ValueError, KeyError, AttributeError) as error:
                self.reply(400, {'error': str(error)})
            except Full as error:
                self.reply(503, {'error': str(error)})
            except FutureTimeout:
                self.reply(504, {'error': 'the video connection was not ready in time'})

        def log_message(self, *args):
            pass

    return Handler


def main(args=None):
    rclpy.init(args=args)
    node = VideoNode()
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
