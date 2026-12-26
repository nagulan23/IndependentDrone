import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { askVision, imageSize, modelSize, readAnswer, readBox } from './vision.js';
import { checkPlan, parseNaturalLanguageCommand } from './llm.js';

const photo = readFileSync(new URL('../test_photos/sweep_frame.jpg', import.meta.url));
const logprobs = (words) => [{ top_logprobs: Object.entries(words).map(([token, p]) => ({ token, logprob: Math.log(p) })) }];

/** A stand-in for Ollama: `reply(request)` gives the message, or throws for an HTTP 404. */
async function fakeOllama(t, reply) {
  const seen = [];
  const server = http.createServer(async (req, res) => {
    let body = '';
    for await (const part of req) body += part;
    seen.push(JSON.parse(body));
    try {
      res.end(JSON.stringify(reply(seen.at(-1))));
    } catch (error) {
      res.writeHead(404).end(JSON.stringify({ error: error.message }));
    }
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const before = process.env.OLLAMA_HOST;
  process.env.OLLAMA_HOST = `http://127.0.0.1:${server.address().port}`;
  t.after(() => {
    server.close();
    if (before === undefined) delete process.env.OLLAMA_HOST;
    else process.env.OLLAMA_HOST = before;
  });
  return seen;
}
const says = (actions) => ({ message: { content: JSON.stringify({ actions }) } });

test('reads the size of a photo and refuses other files', () => {
  assert.deepEqual(imageSize(photo), { width: 640, height: 480 });
  assert.equal(imageSize(Buffer.from('not a picture at all')), null);
  assert.equal(imageSize(photo.subarray(0, 3)), null);
});

test('confidence compares yes with no, whatever their case', () => {
  assert.deepEqual(readAnswer('Yes', logprobs({ Yes: 0.6, ' yes': 0.2, No: 0.2 })), { answer: 'yes', confidence: 0.8, likelihood: 0.8 });
  assert.deepEqual(readAnswer('No', logprobs({ No: 0.9, Yes: 0.1 })), { answer: 'no', confidence: 0.9, likelihood: 0.1 });
  assert.equal(readAnswer('Maybe', logprobs({ Maybe: 0.9, Yes: 0.1 })).answer, 'unsure');
  assert.equal(readAnswer('Yes', undefined).answer, 'unsure');
});

test('a box is kept inside the photo, and nonsense is no box', () => {
  const size = { width: 640, height: 480 };
  assert.deepEqual(modelSize(size), { width: 1036, height: 784 });
  assert.deepEqual(readBox('{"bbox_2d":[518,392,2000,588]}', size), { x: 320, y: 240, width: 320, height: 120 });
  assert.deepEqual(readBox('{"bbox_2d":[447,479,646,700]}', { width: 640, height: 480 }, true), { x: 286, y: 230, width: 127, height: 106 });
  for (const bad of ['', '{}', '{"bbox_2d":[5,5,5,5]}', '{"bbox_2d":[9,9,1,1]}', '{"bbox_2d":["a",1,2,3]}']) {
    assert.equal(readBox(bad, size), null, bad);
  }
});

test('asks for a box only after a yes', async (t) => {
  process.env.VISION_MODEL = 'qwen2.5vl:7b'; // this model's boxes are in pixels, the default's are on a 0 to 1000 grid
  t.after(() => { delete process.env.VISION_MODEL; });
  let word = 'No';
  const seen = await fakeOllama(t, (r) => (r.format
    ? { message: { content: '{"bbox_2d":[0,0,518,392]}' } }
    : { message: { content: word }, logprobs: logprobs({ [word]: 0.9 }) }));
  assert.deepEqual((await askVision({ image: photo, question: 'A van?' })).box, null);
  assert.equal(seen.length, 1);
  word = 'Yes';
  assert.deepEqual((await askVision({ image: photo, question: 'A van?' })).box, { x: 0, y: 0, width: 320, height: 240 });
  assert.equal(seen.length, 3);
});

test('a plan with an unknown step or missing numbers is refused whole', () => {
  const area = { north_min: 1, north_max: 2, east_min: 1, east_max: 2 };
  assert.throws(() => checkPlan([{ tool: 'takeoff', args: {} }, { tool: 'explode', args: {} }]), /unknown step/);
  assert.throws(() => checkPlan([{ tool: 'toString', args: {} }]), /unknown step/);
  assert.throws(() => checkPlan([{ tool: 'searchArea', args: { target: 'van' } }]), /usable area/);
  assert.throws(() => checkPlan([{ tool: 'flyTo', args: { latitude: '47' } }]), /usable latitude/);
  assert.equal(checkPlan([{ tool: 'searchArea', args: { target: 'van', area } }]).length, 1);
});

test('a second model, when one is set, plans if the first is not installed', async (t) => {
  process.env.OLLAMA_FALLBACK_MODEL = 'another';
  t.after(() => { delete process.env.OLLAMA_FALLBACK_MODEL; });
  const seen = await fakeOllama(t, () => {
    if (seen.length === 1) throw new Error('model not found');
    return says([{ tool: 'land', args: {} }]);
  });
  assert.deepEqual(await parseNaturalLanguageCommand('come down'), [{ tool: 'land', args: {} }]);
  assert.notEqual(seen[0].model, seen[1].model);
});

test('no model at all falls back to the rules', async (t) => {
  await fakeOllama(t, () => { throw new Error('model not found'); });
  assert.deepEqual(await parseNaturalLanguageCommand('Take off to 7 meters'), [{ tool: 'takeoff', args: { altitude: 7 } }]);
});

test('an unusable plan is an error, not a guess by the rules', async (t) => {
  await fakeOllama(t, () => says([{ tool: 'takeoff', args: {} }, { tool: 'searchArea', args: { target: 'van' } }]));
  await assert.rejects(parseNaturalLanguageCommand('Take off and find the van'), /safe plan/);
});

test('an area given from its far end is put in order', async (t) => {
  await fakeOllama(t, () => says([{ tool: 'searchArea', args: { target: 'van', area: { north_min: -12, north_max: -30, east_min: -4, east_max: 9 } } }]));
  assert.deepEqual((await parseNaturalLanguageCommand('Look for a van'))[0].args.area, { north_min: -30, north_max: -12, east_min: -4, east_max: 9 });
});
