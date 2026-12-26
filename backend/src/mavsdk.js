import dgram from 'dgram';
import { PassThrough } from 'stream';
import mavlink from 'node-mavlink';

const {
  MavLinkProtocol, MavLinkProtocolV2, createMavLinkStream, common, minimal,
} = mavlink;

// We are a ground station: system 255, component 190 (MAV_COMP_ID_MISSIONPLANNER).
MavLinkProtocol.SYS_ID = 255;
MavLinkProtocol.COMP_ID = 190;

const PX4_AUTO_SUBMODES = {
  1: 'READY', 2: 'TAKEOFF', 3: 'HOLD', 4: 'MISSION', 5: 'RTL', 6: 'LAND',
  7: 'RTGS', 8: 'FOLLOW_ME', 9: 'PRECLAND',
};
const PX4_MAIN_MODES = {
  1: 'MANUAL', 2: 'ALTCTL', 3: 'POSCTL', 5: 'ACRO', 6: 'OFFBOARD', 7: 'STABILIZED',
};

/** Decode PX4's heartbeat custom_mode (main mode in bits 16-23, sub mode in 24-31). */
export function decodePx4Mode(customMode) {
  const main = (customMode >>> 16) & 0xff;
  const sub = (customMode >>> 24) & 0xff;
  if (main === 4) return PX4_AUTO_SUBMODES[sub] || 'AUTO';
  return PX4_MAIN_MODES[main] || `MODE_${main}`;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * Ground-station side of the MAVLink link to PX4 (SITL on drone-vm).
 * We bind a UDP port; PX4 sends to it, and we reply to the address it came from.
 */
export class DroneController {
  constructor(systemAddress = 'udp://:14550') {
    const [host, port] = systemAddress.replace('udp://', '').split(':');
    this.bindHost = host || '0.0.0.0';
    this.port = parseInt(port || '14550', 10);
    this.socket = null;
    this.remote = null; // { address, port } of PX4, learned from its first packet
    this.targetSystem = 1;
    this.targetComponent = 1;
    this.seq = 0;
    this.protocol = new MavLinkProtocolV2();
    this.pendingAcks = new Map();
    this.lastHeartbeatAt = 0;
    this.homeAmslMeters = null;
    this.amslMeters = null;
    this.climbTargetMeters = null;
    this.hasGimbalControl = false;
    this.telemetryData = {
      latitude: 0,
      longitude: 0,
      relativeAltitudeMeters: 0,
      batteryRemainingPercent: null,
      flightMode: 'UNKNOWN',
      isArmed: false,
      groundSpeedMetersPerSecond: 0,
      headingDegrees: null,
    };
  }

  /** True while PX4 heartbeats keep arriving. */
  get isConnected() {
    return this.lastHeartbeatAt > 0 && Date.now() - this.lastHeartbeatAt < 3000;
  }

  /** Bind the UDP port and start the ground-station heartbeat. Does not wait for the vehicle. */
  async connect() {
    if (this.socket) return true;
    this.socket = dgram.createSocket('udp4');
    const input = new PassThrough();
    const packets = createMavLinkStream(input);
    packets.on('data', (packet) => this._onPacket(packet));
    this.socket.on('message', (msg, rinfo) => {
      this.remote = { address: rinfo.address, port: rinfo.port };
      input.write(msg);
    });
    await new Promise((resolve, reject) => {
      this.socket.once('error', reject);
      this.socket.bind(this.port, this.bindHost, resolve);
    });
    this.socket.on('error', (err) => console.error('[MAVLink] socket error:', err.message));
    this.heartbeatTimer = setInterval(() => this._sendHeartbeat().catch(() => {}), 1000);
    this.heartbeatTimer.unref();
    console.log(`[MAVLink] Listening for PX4 on UDP ${this.bindHost}:${this.port}`);
    return true;
  }

  /** Resolve true once a PX4 heartbeat and a position have arrived, false on timeout. */
  async waitForVehicle(timeoutMs = 15000) {
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      if (this.isConnected && this.amslMeters !== null) return true;
      await sleep(100);
    }
    return false;
  }

  close() {
    clearInterval(this.heartbeatTimer);
    if (this.socket) this.socket.close();
    this.socket = null;
  }

  _onPacket(packet) {
    const { msgid, sysid } = packet.header;
    const read = (clazz) => packet.protocol.data(packet.payload, clazz);
    if (msgid === common.GlobalPositionInt.MSG_ID) {
      const d = read(common.GlobalPositionInt);
      this.telemetryData.latitude = d.lat / 1e7;
      this.telemetryData.longitude = d.lon / 1e7;
      this.telemetryData.relativeAltitudeMeters = d.relativeAlt / 1e3;
      this.telemetryData.groundSpeedMetersPerSecond = Math.hypot(d.vx, d.vy) / 100;
      this.telemetryData.headingDegrees = d.hdg === 65535 ? null : d.hdg / 100;
      this.amslMeters = d.alt / 1e3;
      this.homeAmslMeters = this.amslMeters - d.relativeAlt / 1e3;
    } else if (msgid === minimal.Heartbeat.MSG_ID && sysid === this.targetSystem) {
      const d = read(minimal.Heartbeat);
      if (d.type === minimal.MavType.GCS) return;
      this.lastHeartbeatAt = Date.now();
      this.telemetryData.isArmed = (d.baseMode & 128) !== 0;
      this.telemetryData.flightMode = decodePx4Mode(d.customMode);
    } else if (msgid === common.SysStatus.MSG_ID) {
      const d = read(common.SysStatus);
      this.telemetryData.batteryRemainingPercent = d.batteryRemaining >= 0 ? d.batteryRemaining : null;
    } else if (msgid === common.CommandAck.MSG_ID) {
      const d = read(common.CommandAck);
      const waiter = this.pendingAcks.get(d.command);
      if (waiter) waiter(d.result);
    }
  }

  async _send(msg) {
    if (!this.socket || !this.remote) throw new Error('No PX4 packets received yet; is the simulation linked to this Mac?');
    const buffer = this.protocol.serialize(msg, this.seq++ & 0xff);
    await new Promise((resolve, reject) => {
      this.socket.send(buffer, this.remote.port, this.remote.address, (err) => (err ? reject(err) : resolve()));
    });
  }

  async _sendHeartbeat() {
    if (!this.remote) return;
    const hb = new minimal.Heartbeat();
    hb.type = minimal.MavType.GCS;
    hb.autopilot = minimal.MavAutopilot.INVALID;
    hb.baseMode = 0;
    hb.customMode = 0;
    hb.systemStatus = minimal.MavState.ACTIVE;
    hb.mavlinkVersion = 3;
    await this._send(hb);
  }

  /** Send a COMMAND_LONG and wait for PX4's acknowledgement. Resolves with the MAV_RESULT name. */
  async _command(command, params = {}, timeoutMs = 3000) {
    const resultNames = Object.fromEntries(
      Object.entries(common.MavResult).filter(([, v]) => typeof v === 'number').map(([k, v]) => [v, k]));
    for (let attempt = 0; attempt < 3; attempt++) {
      const ack = new Promise((resolve) => {
        this.pendingAcks.set(command, resolve);
        setTimeout(() => resolve(null), timeoutMs);
      });
      const cmd = new common.CommandLong();
      cmd.targetSystem = this.targetSystem;
      cmd.targetComponent = this.targetComponent;
      cmd.command = command;
      cmd.confirmation = 0;
      for (let i = 1; i <= 7; i++) cmd[`_param${i}`] = params[`param${i}`] ?? 0;
      await this._send(cmd);
      const result = await ack;
      this.pendingAcks.delete(command);
      if (result !== null) return resultNames[result] || String(result);
    }
    throw new Error(`No acknowledgement from PX4 for command ${command}`);
  }

  _requireVehicle() {
    if (!this.isConnected || this.amslMeters === null) throw new Error('Vehicle not connected');
  }

  /** PX4 rejects arming "temporarily" for a few seconds after we connect, so retry for a while. */
  async arm({ retryMs = 20000, pollMs = 1000 } = {}) {
    this._requireVehicle();
    const retryUntil = Date.now() + retryMs;
    let result;
    for (;;) {
      result = await this._command(common.MavCmd.COMPONENT_ARM_DISARM, { param1: 1 });
      if (result !== 'TEMPORARILY_REJECTED' || Date.now() > retryUntil) break;
      await sleep(pollMs);
    }
    if (result !== 'ACCEPTED') throw new Error(`Arming refused: ${result}`);
    const end = Date.now() + 5000;
    while (!this.telemetryData.isArmed && Date.now() < end) await sleep(100);
    if (!this.telemetryData.isArmed) throw new Error('Vehicle did not report armed');
    return { status: 'ARMED' };
  }

  async takeoff(altitudeMeters = 5.0) {
    console.log(`[MAVLink] Arming and taking off to ${altitudeMeters}m...`);
    if (!this.telemetryData.isArmed) await this.arm();
    // NAV_TAKEOFF altitude (param7) is above mean sea level.
    const target = this.homeAmslMeters + altitudeMeters;
    const result = await this._command(common.MavCmd.NAV_TAKEOFF, { param7: target });
    if (result !== 'ACCEPTED') throw new Error(`Takeoff refused: ${result}`);
    this.climbTargetMeters = altitudeMeters;
    return { status: 'TAKEOFF_INITIATED', altitude: altitudeMeters };
  }

  /** Wait for the last takeoff to get within 0.5 m of its altitude. Returns at once if none is under way. */
  async waitForClimb(timeoutMs = 60000) {
    const end = Date.now() + timeoutMs;
    while (this.climbTargetMeters !== null) {
      if (this.telemetryData.relativeAltitudeMeters >= this.climbTargetMeters - 0.5) {
        this.climbTargetMeters = null;
      } else if (Date.now() > end) {
        throw new Error(`Did not reach ${this.climbTargetMeters} m in ${timeoutMs / 1000} s`);
      } else {
        await sleep(200);
      }
    }
  }

  async land() {
    this._requireVehicle();
    this.climbTargetMeters = null;
    console.log('[MAVLink] Landing...');
    const result = await this._command(common.MavCmd.NAV_LAND);
    if (result !== 'ACCEPTED') throw new Error(`Landing refused: ${result}`);
    return { status: 'LANDING_INITIATED' };
  }

  /** Stop where we are and keep the height (PX4's Hold mode). */
  async hold() {
    this._requireVehicle();
    this.climbTargetMeters = null;
    const result = await this._command(common.MavCmd.DO_SET_MODE, {
      param1: 1, param2: 4, param3: 3, // custom mode: AUTO, LOITER
    });
    if (result !== 'ACCEPTED') throw new Error(`Hold refused: ${result}`);
    return { status: 'HOLDING' };
  }

  /** Land where PX4 is told the landing target is. The companion streams that position to PX4. */
  async precisionLand() {
    this._requireVehicle();
    if (!this.telemetryData.isArmed) throw new Error('Vehicle is not flying; take off first');
    this.climbTargetMeters = null;
    console.log('[MAVLink] Precision landing...');
    const result = await this._command(common.MavCmd.DO_SET_MODE, {
      param1: 1, param2: 4, param3: 9, // custom mode: AUTO, PRECLAND
    });
    if (result !== 'ACCEPTED') throw new Error(`Precision landing refused: ${result}`);
    return { status: 'PAD_LANDING_INITIATED' };
  }

  /**
   * Point the camera gimbal. Pitch is negative below the horizon (-90 looks straight
   * down); yaw is degrees relative to the drone's nose. Rates in deg/s (NaN: PX4's default).
   */
  async pointGimbal(pitchDeg, yawDeg, { pitchRate = NaN, yawRate = NaN } = {}) {
    this._requireVehicle();
    if (!this.hasGimbalControl) {
      // PX4 ignores gimbal commands until a sender is made the primary controller.
      const taken = await this._command(common.MavCmd.DO_GIMBAL_MANAGER_CONFIGURE, {
        param1: MavLinkProtocol.SYS_ID, param2: MavLinkProtocol.COMP_ID,
        param3: -1, param4: -1, param7: 0, // leave the secondary controller as it is
      });
      if (taken !== 'ACCEPTED') throw new Error(`Could not take gimbal control: ${taken}`);
      this.hasGimbalControl = true;
    }
    const result = await this._command(common.MavCmd.DO_GIMBAL_MANAGER_PITCHYAW, {
      param1: pitchDeg, param2: yawDeg, param3: pitchRate, param4: yawRate,
      param5: 0, param7: 0, // no lock flags: follow the drone; device 0: the only gimbal
    });
    if (result !== 'ACCEPTED') throw new Error(`Gimbal command refused: ${result}`);
    return { status: 'GIMBAL_POINTING', pitchDegrees: pitchDeg, yawDegrees: yawDeg };
  }

  async returnToLaunch() {
    this._requireVehicle();
    this.climbTargetMeters = null;
    const result = await this._command(common.MavCmd.NAV_RETURN_TO_LAUNCH);
    if (result !== 'ACCEPTED') throw new Error(`Return to launch refused: ${result}`);
    return { status: 'RTL_INITIATED' };
  }

  /** Fly to a GPS position; altitude is metres above the takeoff point. */
  async flyToLocation(latitude, longitude, altitude = 5.0) {
    this._requireVehicle();
    if (!this.telemetryData.isArmed) throw new Error('Vehicle is not flying; take off first');
    this.climbTargetMeters = null;
    console.log(`[MAVLink] Flying to ${latitude}, ${longitude} at ${altitude}m...`);
    const cmd = new common.CommandInt();
    cmd.targetSystem = this.targetSystem;
    cmd.targetComponent = this.targetComponent;
    cmd.frame = common.MavFrame.GLOBAL; // altitude above mean sea level
    cmd.command = common.MavCmd.DO_REPOSITION;
    cmd.current = 0;
    cmd.autocontinue = 0;
    cmd._param1 = -1; // default speed
    cmd._param2 = 1; // switch to hold mode so the reposition is accepted
    cmd._param3 = 0;
    cmd._param4 = NaN; // keep current heading
    // node-mavlink 2.3 names a COMMAND_INT's x, y and z "_param5" to "_param7"; plain x, y and z
    // are silently dropped, which sent the drone to latitude 0, longitude 0.
    cmd._param5 = Math.round(latitude * 1e7);
    cmd._param6 = Math.round(longitude * 1e7);
    cmd._param7 = this.homeAmslMeters + altitude;
    await this._send(cmd);
    return { status: 'FLY_TO_INITIATED', latitude, longitude, altitude };
  }

  getTelemetry() {
    return { ...this.telemetryData, connected: this.isConnected };
  }
}
