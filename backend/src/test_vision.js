// Phase 5 check: the real vision model answers questions about saved photos through
// POST /api/vision/ask. Nothing flies. scripts/phase5_vision_check.sh runs this.
//
// It must rank the right photos clearly first for every description, never say yes to a wrong
// one, and place a box. A cautious "no" to a right photo (MISS) is printed but does not fail:
// the simulator's things are simple shapes, and ranking, not the yes, is what the search uses.
import { spawn } from 'child_process';
import { openSync, readFileSync } from 'fs';
import { api, PORT, sleep } from './check_harness.js';

// What each photo shows. Every description is asked about every photo of its group.
const THINGS = {
  van_side: 'white van', van_above: 'white van', red_car_side: 'red car', red_car_above: 'red car', person_above: 'person',
};
const DOORS = { house_open_door: true, house_closed_door: false };
const VAN_IN_SWEEP = { x: 285, y: 228, width: 136, height: 113 }; // the marked box in sweep_frame.jpg

const photo = (name) => readFileSync(new URL(`../test_photos/${name}.jpg`, import.meta.url)).toString('base64');
const overlap = (a, b) => {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  const both = Math.max(w, 0) * Math.max(h, 0);
  return both / (a.width * a.height + b.width * b.height - both);
};

const log = openSync('/tmp/backend.log', 'w');
const backend = spawn('../.venv/bin/gateway', [], { env: { ...process.env, PORT }, stdio: ['ignore', log, log] });
try {
  for (let i = 0; ; i++) {
    try { await api('GET', '/api/health'); break; } catch (e) { if (i > 20) throw e; await sleep(250); }
  }
  const ask = async (name, question) => (await api('POST', '/api/vision/ask', { image: photo(name), question, box: false }));
  const problems = [];
  let right = 0;
  let asked = 0;
  const targets = [...new Set(Object.values(THINGS))];
  const scores = Object.fromEntries(targets.map((t) => [t, { its: [], others: [] }]));
  const started = Date.now();
  const note = (name, what, r, want) => {
    asked += 1;
    right += r.answer === want;
    if (want === 'no' && r.answer !== 'no') problems.push(`${name} taken for ${what}`);
    console.log(`${r.answer === want ? 'ok  ' : 'MISS'} ${name}: ${what}? ${r.answer} (likelihood ${r.likelihood})`);
  };
  for (const [name, shows] of Object.entries(THINGS)) {
    for (const target of targets) {
      const r = await ask(name, `Seen from a drone: is the main object in this picture a ${target}?`);
      note(name, target, r, target === shows ? 'yes' : 'no');
      scores[target][target === shows ? 'its' : 'others'].push(r.likelihood);
    }
  }
  scores['open door'] = { its: [], others: [] };
  for (const [name, open] of Object.entries(DOORS)) {
    const r = await ask(name, 'Is there an open door in this picture?');
    note(name, 'open door', r, open ? 'yes' : 'no');
    scores['open door'][open ? 'its' : 'others'].push(r.likelihood);
  }
  for (const [target, { its, others }] of Object.entries(scores)) {
    const [low, high] = [Math.min(...its), Math.max(...others)];
    console.log(`ranking for "${target}": right photos ${low} or more, wrong photos ${high} or less`);
    if (low < 3 * high || low <= 0.05) problems.push(`"${target}" is not clearly ranked first`);
  }
  const found = await api('POST', '/api/vision/ask', { image: photo('sweep_frame'), question: 'Is there a white van in this picture?' });
  const fit = found.box ? overlap(found.box, VAN_IN_SWEEP) : 0;
  console.log(`box for the van in a whole frame: ${JSON.stringify(found.box)}, overlap ${fit.toFixed(2)}`);
  if (fit < 0.5) problems.push('the box does not fit the van');
  console.log(`${right}/${asked} plain yes/no answers right, ${((Date.now() - started) / 1000).toFixed(0)} s in all`);
  if (problems.length) throw new Error(problems.join('; '));
  console.log('PASS');
} catch (error) {
  console.log(`FAIL: ${error.message} (backend log: /tmp/backend.log)`);
  process.exitCode = 1;
} finally {
  backend.kill();
}
