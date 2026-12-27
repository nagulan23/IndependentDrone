import test from 'node:test';
import assert from 'node:assert/strict';
import { Busy, Interrupted, MissionControl, stoppable } from './mission.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function control({ sweeping = false } = {}) {
  const sent = [];
  const drone = {
    async fly(where) { sent.push(where); },
    async takeoff() { await this.fly('arm'); await sleep(20); await this.fly('climb'); },
  };
  const companion = { async endSweep() { const was = sweeping; sweeping = false; sent.push('endSweep'); return was; } };
  return { sent, missions: new MissionControl({ drone, companion }) };
}
const steps = (...tools) => async () => tools.map((tool) => ({ tool, args: {} }));

test('runs the steps in order and reports each state', async () => {
  const { missions } = control();
  const seen = [];
  missions.on('change', ({ mission }) => seen.push([mission.state, ...mission.steps.map((s) => s.state)].join(' ')));
  const r = await missions.run({ prompt: 'p', plan: steps('a', 'b'), execute: async (s) => ({ status: s.tool }) });
  assert.deepEqual(r.results, [{ status: 'a' }, { status: 'b' }]);
  assert.deepEqual(seen, ['planning', 'running running waiting', 'running done running', 'done done done']);
  assert.equal(missions.busy, false);
});

test('a second mission is refused while one runs', async () => {
  const { missions } = control();
  const first = missions.run({ prompt: 'p', plan: steps('a'), execute: () => sleep(20) });
  await assert.rejects(missions.run({ prompt: 'q', plan: steps('b'), execute: async () => {} }), Busy);
  await first;
  await missions.run({ prompt: 'q', plan: steps('b'), execute: async () => {} });
});

test('after a failed step the rest do not run', async () => {
  const { missions } = control();
  const ran = [];
  await assert.rejects(missions.run({
    prompt: 'p', plan: steps('a', 'b'), execute: async (s) => { ran.push(s.tool); throw new Error('no car'); },
  }), /no car/);
  assert.deepEqual(ran, ['a']);
  assert.equal(missions.current.state, 'failed');
  assert.equal(missions.current.error, 'no car');
  assert.deepEqual(missions.current.steps.map((s) => s.state), ['failed', 'waiting']);
});

test('taking over in the middle of a takeoff stops the climb command from following', async () => {
  const { sent, missions } = control();
  const flight = missions.run({ prompt: 'p', plan: steps('up', 'next'), execute: (s, { drone }) => drone.takeoff() });
  const ended = assert.rejects(flight, Interrupted);
  await sleep(5);
  await missions.takeOver('Landing', async () => { sent.push('land'); });
  await ended;
  assert.deepEqual(sent, ['arm', 'land', 'endSweep']);
  assert.equal(missions.current.state, 'stopped');
  assert.equal(missions.current.error, 'Landing');
});

test('taking over while the plan is being made flies nothing', async () => {
  const { missions } = control();
  let ran = false;
  const flight = missions.run({
    prompt: 'p', plan: async () => { await sleep(15); return [{ tool: 'a', args: {} }]; }, execute: async () => { ran = true; },
  });
  const ended = assert.rejects(flight, Interrupted);
  await missions.takeOver('Stopped', async () => {});
  await ended;
  assert.equal(ran, false);
});

test('the command is repeated once a sweep has been ended, because the sweep may have overridden it', async () => {
  const { sent, missions } = control({ sweeping: true });
  await missions.takeOver('Landing', async () => { sent.push('land'); }, { settleMs: 1 });
  assert.deepEqual(sent, ['land', 'endSweep', 'land']);
});

test('landing works when the companion computer does not answer, and reports its own failure', async () => {
  const { missions } = control();
  missions.companion.endSweep = async () => { throw new Error('unreachable'); };
  assert.equal(await missions.takeOver('Landing', async () => 'landing'), 'landing');
  await assert.rejects(missions.takeOver('Landing', async () => { throw new Error('Vehicle not connected'); }), /not connected/);
});

test('a search keeps its candidates when another mission follows', async () => {
  const { missions } = control();
  const execute = async (s, { onProgress }) => {
    if (s.tool !== 'searchArea') return {};
    onProgress({ phase: 'sweeping', waypoint: 1, waypoints: 4 });
    assert.equal(missions.snapshot().search.state, 'sweeping');
    return { status: 'SEARCH_FINISHED', target: 'white van', candidates: [{ id: 2 }] };
  };
  await missions.run({ prompt: 'find', plan: steps('searchArea'), execute });
  await missions.run({ prompt: 'land', plan: steps('land'), execute });
  const { startedAt, ...search } = missions.snapshot().search;
  assert.ok(startedAt > 0);
  assert.deepEqual(search, { missionId: 1, target: 'white van', state: 'SEARCH_FINISHED', candidates: [{ id: 2 }] });
});

test('stoppable passes values through and writes to the real object', async () => {
  const real = { n: 1, bump() { this.n += 1; return this.n; } };
  const abort = new AbortController();
  const view = stoppable(real, abort.signal);
  assert.equal(view.bump(), 2);
  assert.equal(real.n, 2);
  abort.abort('enough');
  assert.throws(() => view.bump(), /enough/);
  assert.equal(view.n, 2);
});

test('an interrupted mission ends at once, even while a step is waiting for something slow', async () => {
  const { missions } = control();
  const flight = missions.run({ prompt: 'p', plan: steps('a'), execute: () => sleep(400) });
  const ended = assert.rejects(flight, Interrupted);
  await sleep(1);
  const asked = Date.now();
  await missions.takeOver('Stopped', async () => {});
  await ended;
  assert.ok(Date.now() - asked < 200);
  assert.equal(missions.busy, false);
});
