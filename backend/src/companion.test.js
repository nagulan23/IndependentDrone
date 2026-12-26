import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { CompanionClient } from './companion.js';

const good = { stable: true, age_ms: 50, estimated_height_meters: 6.02 };

/** Serve the given replies in order, repeating the last one. */
async function withServer(replies, fn) {
  let i = 0;
  const server = http.createServer((req, res) => {
    const { status = 200, body } = replies[Math.min(i++, replies.length - 1)];
    res.writeHead(status, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(body));
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const client = new CompanionClient(`http://127.0.0.1:${server.address().port}`, { padUrl: `http://127.0.0.1:${server.address().port}`, pollMs: 5 });
  try { await fn(client); } finally { server.closeAllConnections(); server.close(); }
}

test('waits until the measurement is stable', () => withServer(
  [{ body: { stable: false, age_ms: 1 } }, { body: good }],
  async (c) => assert.equal((await c.measure(1000)).estimated_height_meters, 6.02)));

test('reports why the node could not measure', () => withServer(
  [{ body: { stable: false, age_ms: 1, reason: 'no complete tree in view' } }],
  (c) => assert.rejects(c.measure(50), /no complete tree in view/)));

test('rejects a stale result even if it was stable', () => withServer(
  [{ body: { ...good, age_ms: 60000 } }],
  (c) => assert.rejects(c.measure(50), /frames have stopped/)));

test('keeps trying while the camera starts up', () => withServer(
  [{ status: 503, body: { error: 'no camera frames yet' } }, { body: good }],
  async (c) => assert.ok((await c.measure(1000)).stable)));

test('finds the landing pad', () => withServer(
  [{ body: { detected: false, age_ms: 1 } }, { body: { detected: true, age_ms: 1, north_meters: 2 } }],
  async (c) => assert.equal((await c.findPad(1000)).north_meters, 2)));

test('refuses a pad landing when no pad is in view', () => withServer(
  [{ body: { detected: false, age_ms: 1 } }],
  (c) => assert.rejects(c.findPad(50), /no landing pad in view/)));

test('says so when the companion is unreachable', () => assert.rejects(
  new CompanionClient('http://127.0.0.1:1', { pollMs: 5 }).measure(50), /not reachable/));
