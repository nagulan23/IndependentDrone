// Phase 5 step 1 check: the drone stops itself short of a wall, whatever the plan says.
// The test flies west: the tree is 15 m east of the start and would be an obstacle too.
// 1. Fly 30 m west with nothing in the way: no false stop.
// 2. Put a wall 60 m west and fly toward 80 m west: the drone must stop short and report it.
// 3. Fly back west: moving away from the wall must not be blocked.
// Positions come from Gazebo, not from the drone. scripts/phase4_obstacle_check.sh runs this.
import { execFileSync } from 'child_process';
import { offsetPosition } from './chase.js';
import { api, runCheck, sleep } from './check_harness.js';

const WALL_DISTANCE = 60;
const WALL_HALF_THICKNESS = 0.15;
const MIN_GAP_M = 1.5; // never closer than this to the wall face
const MAX_GAP_M = 20; // and it must not stop absurdly early

const onVm = (command) => execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
  `cd ~/IndependentDrone/simulation && timeout 20 ${command}`], { timeout: 30000, encoding: 'utf8' }).trim();
// Metres west of the start, from Gazebo.
const droneEast = () => -Number(onVm('./phase4_car.sh --truth').split(' ')[0]);

async function flyEast(origin, east, label, timeoutMs, done) {
  const to = offsetPosition(origin.latitude, origin.longitude, 0, -east);
  await api('POST', '/api/drone/fly-to', { latitude: to.latitude, longitude: to.longitude, altitude: 5 });
  const end = Date.now() + timeoutMs;
  let x = droneEast();
  while (Date.now() < end && !done(x)) { await sleep(1500); x = droneEast(); }
  return x;
}

async function check() {
  onVm('./phase4_wall.sh --remove');
  await api('POST', '/api/ai/dispatch', { prompt: 'Take off to 5 meters' });
  await sleep(9000);
  const origin = await api('GET', '/api/drone/telemetry');

  // 1. Open air.
  let x = await flyEast(origin, 30, 'open', 45000, (v) => v > 29);
  const open = await api('GET', '/api/drone/safety');
  console.log(`[1] flew to ${x.toFixed(1)} m west in open air; guard says ${open.state}`);
  if (x < 28.5) throw new Error('did not reach the target in open air');
  if (open.state !== 'clear') throw new Error(`false stop: ${JSON.stringify(open)}`);

  // 2. A wall in the way.
  onVm(`./phase4_wall.sh ${-WALL_DISTANCE} 0`);
  await sleep(2500); // the lidar learns about it
  x = await flyEast(origin, 80, 'wall', 50000, () => false && x);
  await sleep(2500);
  x = droneEast();
  const stop = await api('GET', '/api/drone/safety');
  const gap = WALL_DISTANCE - WALL_HALF_THICKNESS - x;
  console.log(`[2] stopped at ${x.toFixed(1)} m west, ${gap.toFixed(1)} m from the wall; guard: ${stop.state}, `
    + `obstacle was ${stop.blocked?.obstacle_meters} m ahead at ${stop.blocked?.speed} m/s`);
  if (gap < MIN_GAP_M) throw new Error(`too close to the wall (${gap.toFixed(2)} m)`);
  if (gap > MAX_GAP_M) throw new Error(`stopped too early (${gap.toFixed(2)} m from the wall)`);
  if (stop.state !== 'blocked') throw new Error('the guard did not report the stop');

  // 3. Away from the wall is allowed.
  x = await flyEast(origin, 38, 'back', 40000, (v) => Math.abs(v - 38) < 1.5);
  const after = await api('GET', '/api/drone/safety');
  console.log(`[3] flew back to ${x.toFixed(1)} m west; guard says ${after.state}`);
  if (Math.abs(x - 38) > 1.5) throw new Error('moving away from the wall was blocked');
  if (after.state !== 'clear') throw new Error('the guard still reports a stop after the drone moved away');

  onVm('./phase4_wall.sh --remove');
  await api('POST', '/api/drone/land');
  await sleep(15000);
  console.log('[4] landing commanded');
}

runCheck(check, { timeoutMs: 220000, env: { OLLAMA_HOST: 'http://127.0.0.1:1' } });
