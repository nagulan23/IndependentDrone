// Phase 3 self-check: start the backend, then drive PX4 through its HTTP and WebSocket API.
// Needs PX4 running on drone-vm and linked to this Mac (scripts/phase3_check.sh does both).
import { spawn } from 'child_process';
import { openSync } from 'fs';
import { WebSocket } from 'ws';

const PORT = process.env.CHECK_PORT || '4100';
const BASE = `http://127.0.0.1:${PORT}`;
const LOG = '/tmp/backend.log';
const TAKEOFF_M = 5;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const logFd = openSync(LOG, 'w');
const backend = spawn('node', ['src/index.js'], {
  env: { ...process.env, PORT },
  stdio: ['ignore', logFd, logFd],
});

function finish(code, message) {
  console.log(message);
  backend.kill();
  setTimeout(() => process.exit(code), 200);
}
const fail = (message) => finish(1, `FAIL: ${message} (backend log: ${LOG})`);

async function api(method, path, body) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(`${method} ${path} -> ${res.status} ${data.error}`);
  return data;
}

async function waitFor(label, predicate, timeoutMs) {
  const end = Date.now() + timeoutMs;
  let last;
  while (Date.now() < end) {
    last = await api('GET', '/api/drone/telemetry');
    if (predicate(last)) return last;
    await sleep(500);
  }
  throw new Error(`${label} not reached in ${timeoutMs / 1000}s; last telemetry ${JSON.stringify(last)}`);
}

async function run() {
  for (let i = 0; i < 20; i++) {
    try { await api('GET', '/api/health'); break; } catch { await sleep(250); }
    if (i === 19) throw new Error('backend did not start');
  }
  const link = await api('POST', '/api/drone/connect', { timeoutMs: 15000 });
  if (!link.success) throw new Error(`no PX4 heartbeat: ${link.message}`);
  const start = await api('GET', '/api/drone/telemetry');
  console.log('[1] connected, telemetry:', JSON.stringify(start));
  if (!start.latitude || !start.longitude) throw new Error('no GPS position in telemetry');

  const ws = await new Promise((resolve, reject) => {
    const sock = new WebSocket(`ws://127.0.0.1:${PORT}`);
    const timer = setTimeout(() => reject(new Error('no WebSocket telemetry')), 5000);
    sock.on('message', (raw) => {
      const msg = JSON.parse(raw);
      if (msg.type === 'TELEMETRY_UPDATE') { clearTimeout(timer); resolve(msg); sock.close(); }
    });
    sock.on('error', reject);
  });
  console.log('[2] WebSocket telemetry ok, altitude', ws.data.relativeAltitudeMeters);

  console.log('[3]', JSON.stringify(await api('POST', '/api/drone/takeoff', { altitude: TAKEOFF_M })));
  const up = await waitFor('climb', (t) => t.relativeAltitudeMeters >= TAKEOFF_M - 0.5, 30000);
  console.log(`[4] altitude ${up.relativeAltitudeMeters.toFixed(2)} m, armed ${up.isArmed}, mode ${up.flightMode}`);

  console.log('[5]', JSON.stringify(await api('POST', '/api/drone/land')));
  const down = await waitFor('landing', (t) => t.relativeAltitudeMeters < 0.3, 40000);
  console.log(`[6] landed, altitude ${down.relativeAltitudeMeters.toFixed(2)} m`);
}

run().then(() => finish(0, 'PASS')).catch((err) => fail(err.message));
setTimeout(() => fail('overall timeout'), 100000).unref();
