import test from 'node:test';
import assert from 'node:assert/strict';
import { area, guardText, place, reading, stepDetail, stepTitle, verdict } from './describe.js';

test('an unknown number is a dash, never a made-up value', () => {
  assert.equal(reading(null, 1, ' m'), '–');
  assert.equal(reading(undefined, 1), '–');
  assert.equal(reading(0, 1, ' m'), '0.0 m');
  assert.equal(reading(-0.02, 1, ' m'), '0.0 m');
  assert.equal(reading(-0.52, 1, ' m'), '-0.5 m');
});

test('steps read as words', () => {
  assert.equal(stepTitle({ tool: 'takeoff', args: { altitude: 8 } }), 'Take off to 8 m');
  assert.equal(stepTitle({ tool: 'searchArea', args: { target: 'white van' } }), 'Search for white van');
  assert.equal(stepTitle({ tool: 'land' }), 'Land here');
});

test('the area is shown as the planner understood it', () => {
  assert.equal(area({ north_min: 15, north_max: 35, east_min: -5, east_max: 25 }), '15 to 35 m north and 5 m west to 25 m east');
  assert.equal(area({ north_min: -30, north_max: -12, east_min: -20, east_max: -4 }), '12 to 30 m south and 4 to 20 m west');
});

test('a measured height is the real result', () => {
  assert.equal(stepDetail({ state: 'done', result: { status: 'TARGET_MEASURED', estimatedHeightMeters: 6.14, distanceMeters: 15 } }),
    '6.1 m tall, 15.0 m away');
});

test('progress of a search', () => {
  assert.equal(stepDetail({ state: 'running', progress: { phase: 'sweeping', waypoint: 2, waypoints: 6, seen: 1 } }), 'Leg 2 of 6, 1 thing seen so far');
  assert.equal(stepDetail({ state: 'running', progress: { phase: 'judging', judged: 3, total: 3 } }), 'Looking at picture 3 of 3');
  assert.equal(stepDetail({ state: 'stopped', progress: { phase: 'sweeping' } }), '');
});

test('the vision model\'s opinion', () => {
  assert.deepEqual(verdict({ vision: { verdict: 'possible', likelihood: 0.42 } }), { label: 'Possible', tone: 'possible', percent: '42%' });
  assert.equal(verdict({ vision: { verdict: 'unlikely', likelihood: 0.0013 } }).percent, 'under 1%');
  assert.equal(verdict({ vision: { verdict: 'possible', likelihood: 0, error: 'x' } }).label, 'Could not be judged');
  assert.equal(verdict({}, 'SEARCH_FINISHED').label, 'Not judged');
});

test('places and the obstacle guard', () => {
  assert.equal(place({ north_meters: 21.2, east_meters: -4 }), '21 m north, 4 m west');
  assert.equal(guardText(null), '–');
  assert.equal(guardText({ state: 'blocked', blocked: { obstacle_meters: 10.04 } }), 'Stopped, 10.0 m ahead');
  assert.equal(guardText({ state: 'blocked', blocked: { obstacle_meters: null, reason: 'height limit' } }), 'Stopped: height limit');
});
