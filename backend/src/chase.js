// Find the red car with the gimbal camera and hover over it.
//
// The companion computer reports where the car is and which gimbal angles would centre it.
// This module commands the gimbal and the drone from that.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const SWEEP_YAWS = [0, 45, -45, 90, -90, 135, -135, 180]; // degrees from the nose
const SEARCH_PITCHES = [-20, -45]; // degrees; negative looks down
const NEAR_M = 3; // look straight down from here
const DONE_M = 0.4;
const METRES_PER_DEGREE = 111320;
const VELOCITY_WINDOW_MS = 4000;
const MIN_SPAN_MS = 1500;
const MAX_CAR_SPEED = 5; // m/s; faster than this is noise
const LEAD_SECONDS = 2; // aim this far ahead of a moving car

/** Velocity (north, east) in m/s from {t, north, east} samples, by least squares; zero if too little data. */
export function estimateVelocity(samples) {
  if (samples.length < 3 || samples.at(-1).t - samples[0].t < MIN_SPAN_MS) return { north: 0, east: 0 };
  const n = samples.length;
  const t0 = samples[0].t;
  const ts = samples.map((s) => (s.t - t0) / 1000);
  const meanT = ts.reduce((a, b) => a + b, 0) / n;
  const denom = ts.reduce((a, t) => a + (t - meanT) ** 2, 0);
  const slope = (key) => {
    const mean = samples.reduce((a, s) => a + s[key], 0) / n;
    return ts.reduce((a, t, i) => a + (t - meanT) * (samples[i][key] - mean), 0) / denom;
  };
  let north = slope('north');
  let east = slope('east');
  const speed = Math.hypot(north, east);
  if (speed > MAX_CAR_SPEED) { north *= MAX_CAR_SPEED / speed; east *= MAX_CAR_SPEED / speed; }
  return { north, east };
}

/** Latitude and longitude of a point `north` and `east` metres from a position. */
export function offsetPosition(latitude, longitude, north, east) {
  return {
    latitude: latitude + north / METRES_PER_DEGREE,
    longitude: longitude + east / (METRES_PER_DEGREE * Math.cos((latitude * Math.PI) / 180)),
  };
}

export async function hoverOverCar({
  drone, companion, altitude = 5, followSeconds = 0, timeoutMs = 120000,
  pollMs = 400, settleMs = 2000, lostMs = 6000, sweepYaws = SWEEP_YAWS,
  log = console.log,
}) {
  const deadline = Date.now() + timeoutMs;
  const read = async () => {
    try {
      const car = await companion.car();
      return car.detected && car.age_ms < 2000 ? car : null;
    } catch {
      return null;
    }
  };

  await drone.waitForClimb();

  // Search: look around with the gimbal only; the drone keeps its heading.
  let car = null;
  for (const pitch of SEARCH_PITCHES) {
    for (const yaw of sweepYaws) {
      if (Date.now() > deadline) throw new Error('Timed out looking for the red car');
      await drone.pointGimbal(pitch, yaw);
      await sleep(settleMs);
      car = await read();
      if (car) break;
    }
    if (car) break;
  }
  if (!car) throw new Error('No red car found');
  log(`[chase] car seen, gimbal ${car.gimbal_pitch_degrees} deg pitch`);

  // Track: keep it centred and fly to it.
  let overhead = false;
  let lastSeen = Date.now();
  let settled = 0;
  let overheadSince = null;
  let offset = null;
  const track = []; // where the car has been, in metres from where the chase began
  const origin = drone.getTelemetry();
  const metresNorth = (lat) => (lat - origin.latitude) * METRES_PER_DEGREE;
  const metresEast = (lon) => (lon - origin.longitude) * METRES_PER_DEGREE * Math.cos((origin.latitude * Math.PI) / 180);
  while (Date.now() < deadline) {
    car = await read();
    if (!car) {
      if (Date.now() - lastSeen > lostMs) throw new Error('Lost the red car');
      await sleep(pollMs);
      continue;
    }
    lastSeen = Date.now();
    if (overhead) await drone.pointGimbal(-90, 0);
    else await drone.pointGimbal(car.gimbal_pitch_degrees, car.gimbal_yaw_degrees);

    if (car.stable && car.north_meters !== null) {
      offset = Math.hypot(car.north_meters, car.east_meters);
      if (!overhead && offset < NEAR_M) {
        overhead = true;
        overheadSince = Date.now();
        await drone.pointGimbal(-90, 0);
        log('[chase] close; looking straight down');
      }
      const here = drone.getTelemetry();
      const now = Date.now();
      track.push({ t: now, north: metresNorth(here.latitude) + car.north_meters, east: metresEast(here.longitude) + car.east_meters });
      while (track.length && now - track[0].t > VELOCITY_WINDOW_MS) track.shift();
      const v = estimateVelocity(track);
      if (offset > DONE_M / 2 || Math.hypot(v.north, v.east) > 0.3) {
        // Aim ahead of a moving car, so the drone does not trail it.
        const to = offsetPosition(here.latitude, here.longitude,
          car.north_meters + v.north * LEAD_SECONDS, car.east_meters + v.east * LEAD_SECONDS);
        await drone.flyToLocation(to.latitude, to.longitude, altitude);
      }
      settled = overhead && offset < DONE_M ? settled + 1 : 0;
      const following = overheadSince !== null && (Date.now() - overheadSince) / 1000 < followSeconds;
      if (settled >= 4 && !following) {
        return { status: 'HOVERING_OVER_CAR', offsetMeters: Number(offset.toFixed(2)), altitude };
      }
    }
    await sleep(pollMs);
  }
  throw new Error(`Did not get over the car in ${timeoutMs / 1000} s (last offset ${offset?.toFixed(1)} m)`);
}
