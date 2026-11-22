import dgram from 'dgram';
import { MavLinkPacketRegistry, MavLinkParser, common, minimal } from 'node-mavlink';

/**
 * MAVLink UDP Drone Controller using node-mavlink v2.3.0
 */
export class DroneController {
  constructor(systemAddress = 'udp://:14540') {
    const cleaned = systemAddress.replace('udp://', '');
    const parts = cleaned.split(':');
    this.host = parts[0] || '127.0.0.1';
    this.port = parseInt(parts[1] || '14540', 10);
    
    this.socket = null;
    this.isConnected = false;
    
    // Registry now combines minimal (for Heartbeat) and common (for most msgs)
    this.registry = new MavLinkPacketRegistry({
      ...minimal.REGISTRY,
      ...common.REGISTRY
    });
    this.parser = new MavLinkParser(this.registry);
    
    this.telemetryData = {
      latitude: 0,
      longitude: 0,
      relativeAltitudeMeters: 0,
      batteryRemainingPercent: 100,
      flightMode: 'HOLD',
      isArmed: false,
    };
  }

  async connect() {
    return new Promise((resolve) => {
      console.log(`[MAVLink] Binding UDP socket to listen on port ${this.port}...`);
      this.socket = dgram.createSocket('udp4');

      this.socket.on('message', (msg, rinfo) => {
        if (!this.isConnected) {
          console.log(`[MAVLink] Received packet from PX4 SITL at ${rinfo.address}:${rinfo.port}`);
          this.isConnected = true;
        }
        this.parser.parse(msg);
      });

      this.parser.on('packet', (packet) => {
        // Global Position Int (ID: 33)
        if (packet.header.msgid === common.GlobalPositionInt.MSG_ID) {
          const data = packet.protocol.data(packet.payload, common.GlobalPositionInt);
          this.telemetryData.latitude = data.lat / 1e7;
          this.telemetryData.longitude = data.lon / 1e7;
          this.telemetryData.relativeAltitudeMeters = data.relativeAlt / 1e3;
        }
        // Heartbeat (ID: 0)
        else if (packet.header.msgid === minimal.Heartbeat.MSG_ID) {
          const data = packet.protocol.data(packet.payload, minimal.Heartbeat);
          this.telemetryData.isArmed = (data.baseMode & 128) !== 0;
        }
      });

      this.socket.bind(this.port, () => {
        console.log(`[MAVLink] UDP socket bound successfully on port ${this.port}`);
        resolve(true);
      });
    });
  }

  async _sendCommand(cmd) {
    if (!this.socket) throw new Error('Socket not initialized');
    // MAVLink v2 serialization
    const buffer = Buffer.from(cmd.pack(1, 255));
    return new Promise((resolve, reject) => {
      this.socket.send(buffer, 0, buffer.length, this.port, this.host, (err) => {
        if (err) reject(err);
        else resolve(true);
      });
    });
  }

  async takeoff(altitudeMeters = 5.0) {
    console.log(`[MAVLink] Triggering takeoff to ${altitudeMeters}m...`);
    const cmd = new common.CommandLong();
    cmd.targetSystem = 1;
    cmd.targetComponent = 1;
    cmd.command = common.MavCmd.NAV_TAKEOFF;
    cmd.param7 = altitudeMeters;
    await this._sendCommand(cmd);
    return { status: 'TAKEOFF_INITIATED', altitude: altitudeMeters };
  }

  async land() {
    console.log('[MAVLink] Triggering landing sequence...');
    const cmd = new common.CommandLong();
    cmd.targetSystem = 1;
    cmd.targetComponent = 1;
    cmd.command = common.MavCmd.NAV_LAND;
    await this._sendCommand(cmd);
    return { status: 'LANDING_INITIATED' };
  }

  getTelemetry() {
    return this.telemetryData;
  }
}
