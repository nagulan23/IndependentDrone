// Phase 5 step 2 check: sweep a garden for red things and hover over the right one; then a tilted sweep for an upright red sign.
// The drone is given an area and a colour. It must report two red candidates (the RC car and a
// flower pot) and none for the blue toy car, each placed within 1.5 m by Gazebo's true
// positions, with a usable frame for each. The test then plays the operator, confirms the RC
// car, and the drone must hover over it. scripts/phase4_search_check.sh runs this.
import { execFileSync } from 'child_process';
import { writeFileSync } from 'fs';
import { api, runCheck, sleep } from './check_harness.js';

const AREA = { north_min: 15, north_max: 35, east_min: -5, east_max: 25 };
const THINGS = { rc_car: [12, 27], flower_pot: [3, 20], toy_car: [20, 32], sign: [16, 23] }; // east, north
const SIGN_TOLERANCE_M = 2.5; // a tilted view far away places things less exactly
const PLACE_TOLERANCE_M = 1.5;
const HOVER_TOLERANCE_M = 1.0;

const onVm = (command) => execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
  `cd ~/IndependentDrone/simulation && timeout 20 ${command}`], { timeout: 30000, encoding: 'utf8' }).trim();
const truth = () => onVm('./phase4_garden.sh --truth').split(' ').map(Number); // drone e, n, rc e, rc n
const near = (c, [east, north]) => Math.hypot(c.east_meters - east, c.north_meters - north);

async function check() {
  onVm('./phase4_garden.sh');
  await api('POST', '/api/ai/dispatch', { prompt: 'Take off to 6 meters' });
  await sleep(10000);

  const started = Date.now();
  const result = await api('POST', '/api/drone/search', { colour: 'red', area: AREA, altitude: 6 });
  const seconds = ((Date.now() - started) / 1000).toFixed(0);
  const places = result.candidates.map((c) => `#${c.id} (${c.east_meters}, ${c.north_meters}) x${c.sightings}`).join('; ');
  console.log(`[1] ${result.status} in ${seconds} s with ${result.candidates.length} candidate(s): ${places}`);
  if (result.status !== 'SEARCH_FINISHED') throw new Error(`search did not finish: ${JSON.stringify(result)}`);
  // The camera's wide view also sees the sign's face from the side when it is off to one side.
  if (result.candidates.length !== 3) throw new Error('expected three red candidates (RC car, flower pot, sign)');

  const car = result.candidates.find((c) => near(c, THINGS.rc_car) <= PLACE_TOLERANCE_M);
  const pot = result.candidates.find((c) => near(c, THINGS.flower_pot) <= PLACE_TOLERANCE_M);
  if (!result.candidates.some((c) => near(c, THINGS.sign) <= PLACE_TOLERANCE_M)) throw new Error('no candidate within 1.5 m of the sign');
  if (!car) throw new Error('no candidate within 1.5 m of the RC car');
  if (!pot) throw new Error('no candidate within 1.5 m of the flower pot');
  if (result.candidates.some((c) => near(c, THINGS.toy_car) <= 3)) throw new Error('the blue toy car was reported');
  console.log(`[2] RC car found ${near(car, THINGS.rc_car).toFixed(2)} m from its true place, pot ${near(pot, THINGS.flower_pot).toFixed(2)} m`);

  const res = await fetch(`http://127.0.0.1:4100/api/drone/search/candidates/${car.id}/frame`);
  const jpg = Buffer.from(await res.arrayBuffer());
  writeFileSync('/tmp/search_candidate.jpg', jpg);
  if (!res.ok || jpg[0] !== 0xff || jpg[1] !== 0xd8 || jpg.length < 2000) throw new Error('no usable frame for the candidate');
  console.log(`[3] frame for the RC car candidate: ${jpg.length} bytes (/tmp/search_candidate.jpg)`);

  // The operator looks at the frames and confirms the RC car.
  await api('POST', '/api/drone/search/confirm', { id: car.id, altitude: 6 });
  let distance = Infinity;
  for (let i = 0; i < 30 && distance > HOVER_TOLERANCE_M; i++) {
    await sleep(1500);
    const [dx, dy, cx, cy] = truth();
    distance = Math.hypot(cx - dx, cy - dy);
  }
  console.log(`[4] hovering ${distance.toFixed(2)} m from the RC car`);
  if (distance > HOVER_TOLERANCE_M) throw new Error('not over the RC car');

  // Sweep again with the camera tilted forward: it must find the upright red sign (placed
  // less exactly, being seen from far away), and still not the blue toy car.
  const startedTilted = Date.now();
  const tilted = await api('POST', '/api/drone/search', { colour: 'red', area: AREA, altitude: 6, look: 'forward', pitch_deg: 35 });
  const seen = tilted.candidates.map((c) => `#${c.id} (${c.east_meters}, ${c.north_meters}) x${c.sightings}`).join('; ');
  console.log(`[5] tilted sweep in ${((Date.now() - startedTilted) / 1000).toFixed(0)} s: ${tilted.status}, ${tilted.candidates.length} candidate(s): ${seen}`);
  if (tilted.status !== 'SEARCH_FINISHED') throw new Error(`tilted search did not finish: ${JSON.stringify(tilted)}`);
  const sign = tilted.candidates.find((c) => near(c, THINGS.sign) <= SIGN_TOLERANCE_M);
  if (!sign) throw new Error('the tilted sweep did not find the red sign');
  if (tilted.candidates.some((c) => near(c, THINGS.toy_car) <= 3)) throw new Error('the blue toy car was reported');
  console.log(`[6] the red sign found ${near(sign, THINGS.sign).toFixed(2)} m from its true place (the tilted view places things less exactly than the straight-down one)`);

  // The wiper swings the tilted camera left and right while flying; it must find the sign too.
  const swung = await api('POST', '/api/drone/search', { colour: 'red', area: AREA, altitude: 6, look: 'wiper', pitch_deg: 35 });
  const swungSign = swung.candidates.find((c) => near(c, THINGS.sign) <= SIGN_TOLERANCE_M);
  console.log(`[6b] wiper sweep: ${swung.status}, ${swung.candidates.length} candidate(s), sign ${swungSign ? near(swungSign, THINGS.sign).toFixed(2) + ' m off' : 'NOT found'}`);
  if (swung.status !== 'SEARCH_FINISHED' || !swungSign) throw new Error('the wiper sweep did not find the red sign');
  if (swung.candidates.some((c) => near(c, THINGS.toy_car) <= 3)) throw new Error('the blue toy car was reported');

  await api('POST', '/api/drone/land');
  await sleep(15000);
  onVm('./phase4_garden.sh --remove');
  console.log('[7] landing commanded');
}

runCheck(check, { timeoutMs: 510000, env: { OLLAMA_HOST: 'http://127.0.0.1:1' } });
