// Phase 5 check, with the real language and vision models: one typed command makes the drone
// take off, sweep for a white van, and return the van ahead of a red car and a person.
// scripts/phase5_search_check.sh runs this.
import { execFileSync } from 'child_process';
import { writeFileSync } from 'fs';
import { api, PORT, runCheck, sleep } from './check_harness.js';

const COMMAND = 'Take off to 8 meters, then find the white van. Search the area from 15 to 35 m north and from 5 m west to 25 m east at 8 meters.';
const PLACE_TOLERANCE_M = 2.0;
const truth = () => execFileSync('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
  'timeout 20 ~/IndependentDrone/simulation/phase5_objects.sh --truth'], { timeout: 30000, encoding: 'utf8' }).trim().split(/\s+/).map(Number);

runCheck(async () => {
  const [ve, vn, , , ce, cn] = truth();
  const off = (c, e, n) => Math.hypot(c.east_meters - e, c.north_meters - n);
  const started = Date.now();
  const plan = await api('POST', '/api/ai/dispatch', { prompt: COMMAND });
  console.log(`[1] ${plan.message} in ${((Date.now() - started) / 1000).toFixed(0)} s: ${JSON.stringify(plan.actions)}`);
  const search = plan.results.at(-1);
  if (search?.status !== 'SEARCH_FINISHED') throw new Error(`no finished search: ${JSON.stringify(search)}`);
  for (const c of search.candidates) console.log(`    #${c.id} at ${c.east_meters} E ${c.north_meters} N: ${c.vision.verdict} (likelihood ${c.vision.likelihood})`);
  const van = search.candidates.findIndex((c) => off(c, ve, vn) <= PLACE_TOLERANCE_M);
  const car = search.candidates.findIndex((c) => off(c, ce, cn) <= PLACE_TOLERANCE_M);
  if (van < 0 || car < 0) throw new Error('the van and the red car must both be candidates');
  if (van !== 0) throw new Error(`the van is ranked ${van + 1}, not first`);
  if (search.candidates[0].vision.verdict === 'unlikely') throw new Error('the van is first, but judged unlikely to be one');
  if (search.candidates[car].vision.verdict !== 'unlikely') throw new Error('the red car is not ruled out');
  console.log(`[2] the van is first, ${off(search.candidates[0], ve, vn).toFixed(2)} m from its true place; the red car is number ${car + 1}`);
  const picture = await fetch(`http://127.0.0.1:${PORT}/api/drone/search/candidates/${search.candidates[0].id}/frame`);
  if (!picture.ok) throw new Error('no frame for the van');
  writeFileSync('/tmp/ranked_van.jpg', Buffer.from(await picture.arrayBuffer()));
  await api('POST', '/api/drone/land');
  await sleep(8000);
  console.log('[3] landing commanded; the frame is in /tmp/ranked_van.jpg');
}, { timeoutMs: 420000 });
