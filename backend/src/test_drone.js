// Phase 3 self-check: start the backend, then drive PX4 through its HTTP and WebSocket API.
// Needs PX4 running on drone-vm and linked to this Mac (scripts/phase3_check.sh does both).
import { WebSocket } from 'ws';
import { PORT, api, runCheck, waitFor } from './check_harness.js';

const TAKEOFF_M = 5;

async function check() {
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

runCheck(check, { timeoutMs: 100000 });
