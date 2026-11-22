import { System, Telemetry, Action } from 'mavsdk';

/**
 * MAVSDK Controller Class
 * Connects to PX4 SITL via MAVLink UDP (default udp://:14540)
 */
export class DroneController {
  constructor(systemAddress = 'udp://:14540') {
    this.systemAddress = systemAddress;
    this.system = new System();
    this.isConnected = false;
    this.telemetryData = {
      latitude: 0,
      longitude: 0,
      relativeAltitudeMeters: 0,
      batteryRemainingPercent: 100,
      flightMode: 'UNKNOWN',
      isArmed: false,
    };
  }

  /**
   * Connect to PX4 SITL MAVLink system
   */
  async connect() {
    try {
      console.log(`[MAVSDK] Connecting to drone at ${this.systemAddress}...`);
      await this.system.connect(this.systemAddress);

      // Wait for system discovery
      this.system.initEvent.on('discovered', () => {
        console.log('[MAVSDK] Drone system discovered successfully!');
        this.isConnected = true;
        this._subscribeTelemetry();
      });

      return true;
    } catch (error) {
      console.error('[MAVSDK] Connection failed:', error.message);
      return false;
    }
  }

  /**
   * Subscribe to live vehicle telemetry
   */
  _subscribeTelemetry() {
    if (!this.system) return;

    // Position telemetry
    this.system.telemetry.position().subscribe((pos) => {
      this.telemetryData.latitude = pos.latitudeDeg;
      this.telemetryData.longitude = pos.longitudeDeg;
      this.telemetryData.relativeAltitudeMeters = pos.relativeAltitudeM;
    });

    // Flight mode telemetry
    this.system.telemetry.flightMode().subscribe((mode) => {
      this.telemetryData.flightMode = mode;
    });

    // Armed status telemetry
    this.system.telemetry.armed().subscribe((armed) => {
      this.telemetryData.isArmed = armed;
    });

    // Battery telemetry
    this.system.telemetry.battery().subscribe((bat) => {
      this.telemetryData.batteryRemainingPercent = Math.round(bat.remainingPercent * 100);
    });
  }

  /**
   * Arm motors and Takeoff to designated altitude
   */
  async takeoff(altitudeMeters = 5.0) {
    if (!this.isConnected) throw new Error('Drone system not connected');

    console.log(`[MAVSDK] Arming vehicle...`);
    await this.system.action.arm();

    console.log(`[MAVSDK] Setting takeoff altitude to ${altitudeMeters}m...`);
    await this.system.action.setTakeoffAltitude(altitudeMeters);

    console.log(`[MAVSDK] Executing takeoff...`);
    await this.system.action.takeoff();

    return { status: 'TAKEOFF_INITIATED', altitude: altitudeMeters };
  }

  /**
   * Fly to specific GPS coordinates
   */
  async flyToLocation(latitude, longitude, altitude, yawDeg = 0) {
    if (!this.isConnected) throw new Error('Drone system not connected');

    console.log(`[MAVSDK] Navigating to Lat: ${latitude}, Lon: ${longitude}, Alt: ${altitude}m`);
    await this.system.action.gotoLocation(latitude, longitude, altitude, yawDeg);

    return { status: 'NAVIGATING', destination: { latitude, longitude, altitude } };
  }

  /**
   * Land vehicle at current location
   */
  async land() {
    if (!this.isConnected) throw new Error('Drone system not connected');

    console.log('[MAVSDK] Executing landing sequence...');
    await this.system.action.land();

    return { status: 'LANDING_INITIATED' };
  }

  /**
   * Return to launch position (RTL)
   */
  async returnToLaunch() {
    if (!this.isConnected) throw new Error('Drone system not connected');

    console.log('[MAVSDK] Returning to Launch (RTL)...');
    await this.system.action.returnToLaunch();

    return { status: 'RTL_INITIATED' };
  }

  /**
   * Get snapshot of current telemetry data
   */
  getTelemetry() {
    return this.telemetryData;
  }
}
