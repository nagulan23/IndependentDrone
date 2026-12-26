// Score language models as planners on planner_cases.js. Runs on the Mac against the real Ollama;
// nothing flies. Usage: node src/eval_planner.js [--min 0.9] model [model...]
// Exits 1 if the first model scores below --min.
import { CASES, judge } from './planner_cases.js';
import { planWith } from './llm.js';

const args = process.argv.slice(2);
const at = args.indexOf('--min');
const min = at >= 0 ? Number(args.splice(at, 2)[1]) : 0;
const scores = [];
for (const model of args) {
  let good = 0;
  const started = Date.now();
  for (const { say, expect } of CASES) {
    const wrong = await planWith(model, say).then((a) => judge(expect, a), (e) => e.message);
    if (wrong) console.log(`  [${model}] "${say}": ${wrong}`);
    else good += 1;
  }
  scores.push(good / CASES.length);
  console.log(`${model}: ${good}/${CASES.length} right, ${((Date.now() - started) / 1000 / CASES.length).toFixed(1)} s each`);
}
process.exit(scores.length && scores[0] >= min ? 0 : 1);
