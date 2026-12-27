// Phase 10 self-check, pictures: while the drone flies a sweep, so that every vision node is at
// work, count the share of the camera's pictures that reaches each of them.
// Needs the camera simulation linked to this Mac (scripts/phase10_check.sh does both).
import { execFile } from 'child_process';
import { promisify } from 'util';
import { api, runCheck, sleep, waitFor } from './check_harness.js';

const PAD = 'http://192.168.64.3:8091/pad';
const AREA = { north_min: 5, north_max: 45, east_min: -10, east_max: 10 };

async function check() {
  // The vision nodes learn the ground's level only while the drone stands on it.
  const heightKnown = async () => (await (await fetch(PAD)).json().catch(() => ({}))).height_meters != null;
  for (let i = 0; !(await heightKnown()); i++) {
    if (i === 30) throw new Error('the vision nodes do not know their height');
    await sleep(1000);
  }
  await api('POST', '/api/ai/dispatch', { prompt: 'Take off to 6 meters' });
  await waitFor('climb', (t) => t.relativeAltitudeMeters >= 5.5, 30000);
  // The sweep answers when it ends; it takes longer than the count, and Land ends it.
  let ended = null;
  api('POST', '/api/drone/search', { colour: 'red', area: AREA, altitude: 6 })
    .then((r) => { ended = r.status; }, (e) => { ended = e.message; });
  await sleep(4000);
  if (ended) throw new Error(`the sweep ended early: ${ended}`);
  try {
    const { stdout } = await promisify(execFile)('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
      'source ~/IndependentDrone/simulation/phase1_env.sh; source_ros; timeout 40 ros2 run drone_companion picture_check --search'],
    { timeout: 50000, encoding: 'utf8' });
    console.log(stdout.trim());
  } catch (error) {
    throw new Error(`pictures: ${(error.stdout || error.message).trim()}`);
  } finally {
    await api('POST', '/api/drone/land');
  }
  await waitFor('landing', (t) => !t.isArmed, 40000);
  console.log('landed');
}

runCheck(check, { timeoutMs: 150000, env: { OLLAMA_HOST: 'http://127.0.0.1:1' } });
