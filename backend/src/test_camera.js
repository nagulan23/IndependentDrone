// Phase 4 self-check, with text commands and Gazebo's true positions as the reference.
// 1. Take off and measure a tree, then a taller one, so a fixed answer cannot pass.
// 2. Land on the pad, then move the pad and do it again from the new spot.
// Needs the camera simulation linked to this Mac (scripts/phase4_check.sh does both).
import { execFileSync } from 'child_process';
import { api, runCheck, sleep, waitFor } from './check_harness.js';

const TOLERANCE = 0.1; // of the true height
const TREES_M = [6, 8];
const PAD_TOLERANCE_M = 0.3;
const PROMPT = 'Take off to 5 meters and measure the tree height';

function onVm(command) {
  return execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
    `cd ~/IndependentDrone/simulation && timeout 20 ${command}`], { timeout: 30000, encoding: 'utf8' }).trim();
}

async function landOnPad(step, prompt) {
  const reply = await api('POST', '/api/ai/dispatch', { prompt });
  const landing = reply.results.find((r) => r.status === 'PAD_LANDING_INITIATED');
  if (!landing) throw new Error(`no pad landing: ${JSON.stringify(reply)}`);
  await waitFor('landing', (t) => !t.isArmed, 60000);
  const error = Number(onVm('./phase4_pad.sh --error'));
  const start = Math.hypot(landing.padNorthMeters, landing.padEastMeters);
  console.log(`[${step}] "${prompt}": pad was ${start.toFixed(2)} m away, landed ${error.toFixed(2)} m from its centre`);
  if (!(error <= PAD_TOLERANCE_M)) throw new Error('missed the pad');
  if (start < 1) throw new Error('the pad was already below the drone, so this proves nothing');
}

function verify(step, trueHeight, m) {
  if (m?.status !== 'TARGET_MEASURED') throw new Error(`no measurement: ${JSON.stringify(m)}`);
  const error = Math.abs(m.estimatedHeightMeters - trueHeight);
  console.log(`[${step}] true ${trueHeight} m, measured ${m.estimatedHeightMeters} m `
    + `at ${m.distanceMeters} m, confidence ${m.confidence}`);
  if (error > TOLERANCE * trueHeight) throw new Error(`off by ${error.toFixed(2)} m`);
}

async function check() {
  const reply = await api('POST', '/api/ai/dispatch', { prompt: PROMPT });
  console.log(`[1] "${PROMPT}" -> ${reply.actions.map((a) => a.tool).join(', ')}`);
  verify(2, TREES_M[0], reply.results.find((r) => r.target));

  onVm(`./phase4_tree.sh ${TREES_M[1]}`);
  await sleep(2000); // let frames of the old tree leave the filter
  verify(3, TREES_M[1], await api('POST', '/api/drone/measure'));

  await landOnPad(4, 'Land on the pad');
  onVm('./phase4_pad.sh -0.5 0.5');
  await landOnPad(5, 'Take off to 4 meters and land on the pad');
}

// The rule-based parser gives the same actions every run and spares the Mac's memory;
// the language model itself is not what this check tests.
runCheck(check, { timeoutMs: 190000, env: { OLLAMA_HOST: 'http://127.0.0.1:1' } });
