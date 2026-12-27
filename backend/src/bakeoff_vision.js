// Score vision models on the saved photos: how well the right photos outrank the wrong ones
// (what the search relies on), the plain yes/no answers, and the time per question. Nothing flies.
// Usage: OLLAMA_THINK=false node src/bakeoff_vision.js model [model...]
import { readFileSync } from 'fs';
import { askVision } from './vision.js';

const THINGS = {
  van_side: 'white van', van_above: 'white van', red_car_side: 'red car', red_car_above: 'red car', person_above: 'person',
};
const DOORS = { house_open_door: true, house_closed_door: false };
const photo = (name) => readFileSync(new URL(`../test_photos/${name}.jpg`, import.meta.url));

for (const model of process.argv.slice(2)) {
  process.env.VISION_MODEL = model;
  const targets = [...new Set(Object.values(THINGS))];
  const scores = Object.fromEntries([...targets, 'open door'].map((t) => [t, { its: [], others: [] }]));
  let right = 0;
  let asked = 0;
  let unsure = 0;
  const started = Date.now();
  const ask = async (name, question, target, want) => {
    const r = await askVision({ image: photo(name), question, wantBox: false });
    asked += 1;
    right += r.answer === want;
    unsure += r.answer === 'unsure';
    scores[target][want === 'yes' ? 'its' : 'others'].push(r.likelihood);
  };
  try {
    for (const [name, shows] of Object.entries(THINGS)) {
      for (const t of targets) await ask(name, `Seen from a drone: is the main object in this picture a ${t}?`, t, t === shows ? 'yes' : 'no');
    }
    for (const [name, open] of Object.entries(DOORS)) await ask(name, 'Is there an open door in this picture?', 'open door', open ? 'yes' : 'no');
  } catch (error) {
    console.log(`${model}: FAILED ${error.message}`);
    continue;
  }
  const rows = Object.entries(scores).map(([t, { its, others }]) => {
    const [low, high] = [Math.min(...its), Math.max(...others)];
    return { t, low, high, ok: low >= 3 * high && low > 0.05 };
  });
  for (const r of rows) console.log(`  [${model}] "${r.t}": right photos >= ${r.low}, wrong photos <= ${r.high} ${r.ok ? 'ranked' : 'NOT RANKED'}`);
  console.log(`${model}: ranked ${rows.filter((r) => r.ok).length}/${rows.length}, plain answers ${right}/${asked} right (${unsure} unsure), ${((Date.now() - started) / asked / 1000).toFixed(1)} s each`);
}
