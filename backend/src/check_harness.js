// Shared by the self-checks: runs the backend on a spare port and talks to its API.
import { spawn } from 'child_process';
import { openSync } from 'fs';

export const PORT = process.env.CHECK_PORT || '4100';
const BASE = `http://127.0.0.1:${PORT}`;
const LOG = '/tmp/backend.log';
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function api(method, path, body) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(`${method} ${path} -> ${res.status} ${data.error}`);
  return data;
}

export async function waitFor(label, predicate, timeoutMs) {
  const end = Date.now() + timeoutMs;
  let last;
  while (Date.now() < end) {
    last = await api('GET', '/api/drone/telemetry');
    if (predicate(last)) return last;
    await sleep(500);
  }
  throw new Error(`${label} not reached in ${timeoutMs / 1000}s; last telemetry ${JSON.stringify(last)}`);
}

/** Start the backend, connect to PX4, run the check, then exit 0 (PASS) or 1 (FAIL). */
export function runCheck(check, { timeoutMs, env = {} }) {
  const logFd = openSync(LOG, 'w');
  const backend = spawn('../.venv/bin/gateway', [], {
    env: { ...process.env, ...env, PORT },
    stdio: ['ignore', logFd, logFd],
  });
  const finish = (code, message) => {
    console.log(message);
    backend.kill();
    setTimeout(() => process.exit(code), 200);
  };
  const fail = (message) => finish(1, `FAIL: ${message} (backend log: ${LOG})`);

  const run = async () => {
    for (let i = 0; i < 20; i++) {
      try { await api('GET', '/api/health'); break; } catch { await sleep(250); }
      if (i === 19) throw new Error('backend did not start');
    }
    const link = await api('POST', '/api/drone/connect', { timeoutMs: 15000 });
    if (!link.success) throw new Error(`no PX4 heartbeat: ${link.message}`);
    await check();
  };
  run().then(() => finish(0, 'PASS')).catch((err) => fail(err.message));
  setTimeout(() => fail('overall timeout'), timeoutMs).unref();
}
