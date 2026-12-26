import test from 'node:test';
import assert from 'node:assert/strict';
import { confirmCandidate, searchArea } from './search.js';

const area = { north_min: 15, north_max: 35, east_min: -5, east_max: 25 };

function scene({ states = ['searching', 'searching', 'finished'], candidates = [] } = {}) {
  const log = { gimbal: [], started: null, stopped: false, flown: null };
  let polls = 0;
  const drone = {
    waitForClimb: async () => {},
    pointGimbal: async (...a) => { log.gimbal.push(a); },
    flyToLocation: async (...a) => { log.flown = a; },
  };
  const companion = {
    startSearch: async (p) => { log.started = p; },
    stopSearch: async () => { log.stopped = true; },
    searchStatus: async () => ({ state: states[Math.min(polls++, states.length - 1)], reason: 'because' }),
    searchCandidates: async () => candidates,
  };
  return { log, drone, companion };
}

test('points the camera down, starts the sweep and returns the candidates', async () => {
  const c = [{ id: 1, north_meters: 27, east_meters: 12, sightings: 9 }];
  const { log, drone, companion } = scene({ candidates: c });
  const r = await searchArea({ drone, companion, colour: 'red', area, pollMs: 1, log() {} });
  assert.deepEqual(log.gimbal, [[-90, 0]]);
  assert.deepEqual(log.started, { colour: 'red', area, altitude: 6, look: 'down', pitch_deg: 35 });
  assert.equal(r.status, 'SEARCH_FINISHED');
  assert.deepEqual(r.candidates, c);
});

test('a forward look tilts the camera ahead and tells the drone how it looks', async () => {
  const { log, drone, companion } = scene({ candidates: [] });
  const r = await searchArea({ drone, companion, colour: 'red', area, look: 'forward', pitchDeg: 30, pollMs: 1, log() {} });
  assert.deepEqual(log.gimbal, [[-30, 0]]);
  assert.equal(log.started.look, 'forward');
  assert.equal(log.started.pitch_deg, 30);
  assert.equal(r.look, 'forward');
});

test('an unknown look is refused before anything moves', async () => {
  const { log, drone, companion } = scene({});
  await assert.rejects(searchArea({ drone, companion, colour: 'red', area, look: 'sideways', log() {} }), /look must be/);
  assert.deepEqual(log.gimbal, []);
});

test('a stop by the obstacle guard is reported, with what was found so far', async () => {
  const { drone, companion } = scene({ states: ['searching', 'blocked'], candidates: [{ id: 2 }] });
  const r = await searchArea({ drone, companion, colour: 'red', area, pollMs: 1, log() {} });
  assert.equal(r.status, 'SEARCH_BLOCKED');
  assert.equal(r.reason, 'because');
  assert.equal(r.candidates.length, 1);
});

test('a failed sweep is an error', async () => {
  const { drone, companion } = scene({ states: ['failed'] });
  await assert.rejects(searchArea({ drone, companion, colour: 'red', area, pollMs: 1, log() {} }), /Search failed: because/);
});

test('a search that never ends is stopped and reported', async () => {
  const { log, drone, companion } = scene({ states: ['searching'] });
  await assert.rejects(searchArea({ drone, companion, colour: 'red', area, pollMs: 1, timeoutMs: 30, log() {} }), /not finished/);
  assert.equal(log.stopped, true);
});

test('needs a colour', async () => {
  const { drone, companion } = scene();
  await assert.rejects(searchArea({ drone, companion, area }), /colour/);
});

test('confirming a candidate flies to its position', async () => {
  const { log, drone, companion } = scene({ candidates: [{ id: 3, latitude: 47.4, longitude: 8.5, north_meters: 27, east_meters: 12 }] });
  const r = await confirmCandidate({ drone, companion, id: 3, altitude: 5 });
  assert.deepEqual(log.flown, [47.4, 8.5, 5]);
  assert.equal(r.status, 'GOING_TO_CANDIDATE');
  await assert.rejects(confirmCandidate({ drone, companion, id: 9 }), /No candidate 9; there are 3/);
});
