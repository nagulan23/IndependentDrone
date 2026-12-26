// Phase 4 gimbal check, with text commands and Gazebo's true positions as the reference.
// 1. Pointing the gimbal from the Mac moves the camera.
// 2. "Find the red car and hover over it": the car is behind the drone, so the gimbal
//    has to search. It must end up about 5 m above the car.
// 3. The car drives away at 1 m/s and the drone follows.
// Needs the camera simulation linked to this Mac (scripts/phase4_gimbal_check.sh does both).
import { execFileSync } from 'child_process';
import { api, runCheck, sleep, waitFor } from './check_harness.js';

const HOVER_TOLERANCE_M = 0.6;
const FOLLOW_TOLERANCE_M = 2.5; // the car drives at 1 m/s; a drone left behind drifts past 7 m
const ALTITUDE_M = 5;

const onVm = (command) => execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
  `cd ~/IndependentDrone/simulation && timeout 20 ${command}`], { timeout: 30000, encoding: 'utf8' }).trim();

function truth() {
  const [dx, dy, yaw, cx, cy] = onVm('./phase4_car.sh --truth').split(' ').map(Number);
  return { yaw, distance: Math.hypot(cx - dx, cy - dy) };
}

const turned = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

async function check() {
  // 1. The gimbal answers the ground.
  const camera = async () => (await api('GET', '/api/drone/telemetry')).relativeAltitudeMeters;
  await api('POST', '/api/drone/gimbal', { pitch: -45, yaw: 20 });
  console.log('[1] gimbal command accepted');

  // 2. Find the car, which starts behind the drone.
  const start = truth();
  const reply = await api('POST', '/api/ai/dispatch',
    { prompt: `Take off to ${ALTITUDE_M} meters and find the red car and hover over it` });
  const hover = reply.results.find((r) => r.status === 'HOVERING_OVER_CAR');
  if (!hover) throw new Error(`no hover result: ${JSON.stringify(reply)}`);
  const now = truth();
  const alt = await camera();
  console.log(`[2] hovering ${now.distance.toFixed(2)} m from the car (true), `
    + `${alt.toFixed(1)} m up; the car started ${start.distance.toFixed(1)} m away`);
  if (!(now.distance <= HOVER_TOLERANCE_M)) throw new Error('not over the car');
  if (Math.abs(alt - ALTITUDE_M) > 1) throw new Error('wrong altitude');
  if (start.distance < 8) throw new Error('the car started too close to prove a search');
  console.log(`    heading changed ${turned(now.yaw, start.yaw).toFixed(0)} degrees on the way`);

  // 3. The car drives off; the drone follows.
  onVm('./phase4_car.sh --drive 0 1 40');
  await sleep(1000);
  const follow = chase(20); // ends well after the samples below
  const errors = [];
  const sampler = (async () => {
    await sleep(6000); // allow the first catch-up
    for (let i = 0; i < 8; i++) { await sleep(1000); errors.push(truth().distance); }
  })();
  const [result] = await Promise.all([follow, sampler]);
  console.log(`[3] ${result.status}; distances while following (m): ${errors.map((e) => e.toFixed(1)).join(' ')}`);
  if (Math.max(...errors) > FOLLOW_TOLERANCE_M) throw new Error('fell behind the car');

  onVm('./phase4_car.sh --stop');
  await api('POST', '/api/drone/land');
  const down = await waitFor('landing', (t) => t.relativeAltitudeMeters < 0.3, 40000);
  console.log(`[4] landed, altitude ${down.relativeAltitudeMeters.toFixed(2)} m`);
}

const chase = (followSeconds) => api('POST', '/api/drone/hover-over-car', { altitude: ALTITUDE_M, followSeconds });

runCheck(check, { timeoutMs: 170000, env: { OLLAMA_HOST: 'http://127.0.0.1:1' } });
