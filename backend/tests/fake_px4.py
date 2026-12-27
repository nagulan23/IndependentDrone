"""A stand-in for PX4 on the MAVLink link: says where it is 20 times a second and obeys commands.

It climbs, flies and lands at once (0.2 s), which is enough to test the gateway without a simulator.
"""
import asyncio

from pymavlink.dialects.v20 import common as mavlink

HOME = (47.3977, 8.5456, 488.0)
AUTO = {'TAKEOFF': 2, 'HOLD': 3, 'RTL': 5, 'LAND': 6, 'PRECLAND': 9}


class FakePx4(asyncio.DatagramProtocol):

    def __init__(self):
        self.commands = []  # (name, params) as they arrived
        self.refuse = {}  # command name: MAV_RESULT to answer with, once
        self.latitude, self.longitude = HOME[:2]
        self.up = 0.0
        self.mode = 'HOLD'
        self.armed = False
        self.ground_station_beats = 0

    async def start(self, port):
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, remote_addr=('127.0.0.1', port))
        self.mav = mavlink.MAVLink(self, srcSystem=1, srcComponent=1)
        self.task = asyncio.create_task(self._report())

        def stop():
            self.task.cancel()
            transport.close()
        return stop

    def connection_made(self, transport):
        self.transport = transport

    def write(self, packet):
        self.transport.sendto(packet)

    def error_received(self, exc):
        pass  # nobody is listening yet

    async def _report(self):
        while True:
            self.mav.heartbeat_send(mavlink.MAV_TYPE_QUADROTOR, mavlink.MAV_AUTOPILOT_PX4, 128 if self.armed else 0,
                                    4 << 16 | AUTO[self.mode] << 24, mavlink.MAV_STATE_ACTIVE)
            self.mav.global_position_int_send(
                0, round(self.latitude * 1e7), round(self.longitude * 1e7), round((HOME[2] + self.up) * 1000),
                round(self.up * 1000), 300, 400, 0, 9120)
            self.mav.sys_status_send(*[0] * 5, -1, 87, *[0] * 6)
            await asyncio.sleep(0.05)

    def datagram_received(self, data, addr):
        for m in self.mav.parse_buffer(data) or []:
            if m.get_type() == 'HEARTBEAT':
                self.ground_station_beats += 1
            elif m.get_type() in ('COMMAND_LONG', 'COMMAND_INT'):
                self._obey(m)

    def _obey(self, m):
        name = mavlink.enums['MAV_CMD'][m.command].name.removeprefix('MAV_CMD_')
        last = (m.x, m.y, m.z) if m.get_type() == 'COMMAND_INT' else (m.param5, m.param6, m.param7)
        self.commands.append((name, (m.param1, m.param2, m.param3, m.param4, *last)))
        result = self.refuse.pop(name, mavlink.MAV_RESULT_ACCEPTED)
        if m.get_type() == 'COMMAND_LONG':
            self.mav.command_ack_send(m.command, result)
        if result != mavlink.MAV_RESULT_ACCEPTED:
            return
        if name == 'COMPONENT_ARM_DISARM':
            self.armed = True
        elif name == 'NAV_TAKEOFF':
            self._soon(mode='TAKEOFF', up=m.param7 - HOME[2])
        elif name == 'DO_REPOSITION':
            self._soon(mode='HOLD', latitude=m.x / 1e7, longitude=m.y / 1e7, up=m.z - HOME[2])
        elif name == 'DO_SET_MODE':
            self.mode = {3: 'HOLD', 9: 'PRECLAND'}[int(m.param3)]
        elif name in ('NAV_LAND', 'NAV_RETURN_TO_LAUNCH'):
            self._soon(mode='LAND' if name == 'NAV_LAND' else 'RTL', up=0.0, armed=False)

    def _soon(self, mode, **changes):
        self.mode = mode
        asyncio.get_running_loop().call_later(0.2, lambda: vars(self).update(changes))
