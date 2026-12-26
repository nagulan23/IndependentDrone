import test from 'node:test';
import assert from 'node:assert/strict';
import { estimateVelocity, hoverOverCar, offsetPosition } from './chase.js';

const FAST = { pollMs: 1, settleMs: 1, lostMs: 30, timeoutMs: 2000 };

/** A drone that records commands, and a car that gets closer each time the drone is sent to it. */
function scene({ visibleFromYaw = 90, startOffset = 12, vanishAfter = Infinity } = {}) {
  const state = { yaw: null, offset: startOffset, moves: 0, gimbal: [], polls: 0 };
  const drone = {
    waitForClimb: async () => {},
    getTelemetry: () => ({ latitude: 47, longitude: 8 }),
    pointGimbal: async (pitch, yaw) => { state.gimbal.push([pitch, yaw]); state.yaw = yaw; },
    flyToLocation: async () => { state.moves++; state.offset = Math.max(0.1, state.offset * 0.4); },
  };
  const companion = {
    car: async () => {
      state.polls++;
      const looking = state.yaw === visibleFromYaw || state.moves > 0;
      if (!looking || state.polls > vanishAfter) return { detected: false, age_ms: 10 };
      return { detected: true, stable: true, age_ms: 10, north_meters: state.offset, east_meters: 0,
        gimbal_pitch_degrees: -25, gimbal_yaw_degrees: 90 };
    },
  };
  return { state, drone, companion };
}

test('sweeps the gimbal until the car shows up, then flies over it', async () => {
  const { state, drone, companion } = scene();
  const result = await hoverOverCar({ drone, companion, log() {}, ...FAST });
  assert.equal(result.status, 'HOVERING_OVER_CAR');
  assert.ok(result.offsetMeters < 0.4);
  assert.deepEqual(state.gimbal.slice(0, 4).map((g) => g[1]), [0, 45, -45, 90]);
  assert.ok(state.moves >= 2);
});

test('looks straight down once it is close', async () => {
  const { state, drone, companion } = scene();
  await hoverOverCar({ drone, companion, log() {}, ...FAST });
  assert.deepEqual(state.gimbal.at(-1), [-90, 0]);
});

test('gives up with a clear message when there is no red car', async () => {
  const { drone, companion } = scene({ visibleFromYaw: 999 });
  await assert.rejects(hoverOverCar({ drone, companion, log() {}, ...FAST }), /No red car found/);
});

test('reports a lost car', async () => {
  const { drone, companion } = scene({ vanishAfter: 5, startOffset: 50 });
  await assert.rejects(hoverOverCar({ drone, companion, log() {}, ...FAST }), /Lost the red car/);
});

test('keeps following for the requested time before reporting done', async () => {
  const { state, drone, companion } = scene({ startOffset: 2 });
  const started = Date.now();
  await hoverOverCar({ drone, companion, followSeconds: 0.2, log() {}, ...FAST });
  assert.ok(Date.now() - started >= 200);
  assert.ok(state.polls > 8);
});

test('converts metres to latitude and longitude', () => {
  const p = offsetPosition(60, 10, 111.32, 111.32 * 0.5);
  assert.ok(Math.abs(p.latitude - 60.001) < 1e-6);
  assert.ok(Math.abs(p.longitude - 10.001) < 1e-6); // cos(60) is 0.5
});

test('estimates a steady velocity and ignores too little data', () => {
  const at = (s, north, east) => ({ t: s * 1000, north, east });
  assert.deepEqual(estimateVelocity([at(0, 0, 0), at(1, 1, 0)]), { north: 0, east: 0 });
  const v = estimateVelocity([at(0, 0, 5), at(1, 1, 5.5), at(2, 2, 6), at(3, 3, 6.5)]);
  assert.ok(Math.abs(v.north - 1) < 1e-9 && Math.abs(v.east - 0.5) < 1e-9);
  const fast = estimateVelocity([at(0, 0, 0), at(1, 20, 0), at(2, 40, 0)]);
  assert.equal(fast.north, 5);
});
