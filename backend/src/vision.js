// Ask the vision model on the Mac a yes/no question about one picture.
import { chat } from './ollama.js';

export const visionModel = () => process.env.VISION_MODEL || 'qwen3-vl:8b-instruct';

/** Width and height from a JPEG or PNG header, or null when it is neither. */
export function imageSize(bytes) {
  if (bytes.length > 24 && bytes.readUInt32BE(0) === 0x89504e47) {
    return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
  }
  if (bytes.length < 4 || bytes.readUInt16BE(0) !== 0xffd8) return null;
  let at = 2;
  while (at + 9 < bytes.length && bytes[at] === 0xff) {
    const marker = bytes[at + 1];
    if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
      return { width: bytes.readUInt16BE(at + 7), height: bytes.readUInt16BE(at + 5) };
    }
    at += 2 + bytes.readUInt16BE(at + 2);
  }
  return null;
}

/**
 * How likely the model's first word was yes against no: { answer, confidence, likelihood }.
 * likelihood is always the chance of yes, so it can rank pictures; confidence is the chance of
 * the answer given. The model is cautious: a right description of an odd-looking thing may
 * get 0.2, and a wrong one 0.00.
 */
export function readAnswer(text, logprobs) {
  let yes = 0;
  let no = 0;
  for (const { token, logprob } of logprobs?.[0]?.top_logprobs || []) {
    const word = token.trim().toLowerCase();
    if (word === 'yes') yes += Math.exp(logprob);
    if (word === 'no') no += Math.exp(logprob);
  }
  if (yes + no < 0.5) return { answer: 'unsure', confidence: 0, likelihood: 0 };
  const likelihood = Number((yes / (yes + no)).toFixed(4));
  const answer = yes >= no ? 'yes' : 'no';
  return { answer, confidence: Number(Math.max(likelihood, 1 - likelihood).toFixed(4)), likelihood };
}

const BOX_FORMAT = {
  type: 'object',
  required: ['bbox_2d'],
  properties: { bbox_2d: { type: 'array', items: { type: 'number' }, minItems: 4, maxItems: 4 } },
};

// Ollama resizes a picture before Qwen2.5-VL sees it: sides become multiples of 28 pixels, with
// at least 1024 and at most 4096 tiles of 28 x 28 in all. The lower limit was confirmed with a
// known box in a 640 x 480 photo; the upper one is the runner's default and is untested.
const TILE = 28;
const [MIN_AREA, MAX_AREA] = [1024 * TILE * TILE, 4096 * TILE * TILE];

/** The size of the picture as the model sees it. */
export function modelSize({ width, height }) {
  let w = Math.round(width / TILE) * TILE;
  let h = Math.round(height / TILE) * TILE;
  const change = (area, round) => {
    const scale = Math.sqrt(area / (width * height));
    w = round((width * scale) / TILE) * TILE;
    h = round((height * scale) / TILE) * TILE;
  };
  if (w * h < MIN_AREA) change(MIN_AREA, Math.ceil);
  else if (w * h > MAX_AREA) change(MAX_AREA, Math.floor);
  return { width: w, height: h };
}

/**
 * Qwen2.5-VL answers in pixels of the resized picture and Qwen3-VL on a 0 to 1000 grid over the
 * whole picture; scale back either way. Empty or nonsense is no box.
 */
export function readBox(text, { width, height }, grid = false) {
  let corners;
  try {
    const seen = grid ? { width: 1000, height: 1000 } : modelSize({ width, height });
    corners = JSON.parse(text).bbox_2d.map((v, i) => Number(v) * (i % 2 ? height / seen.height : width / seen.width));
  } catch {
    return null;
  }
  const clamp = (v, max) => Math.round(Math.min(Math.max(v, 0), max));
  const [x1, x2] = [clamp(corners[0], width), clamp(corners[2], width)];
  const [y1, y2] = [clamp(corners[1], height), clamp(corners[3], height)];
  if (!(x2 - x1 >= 2 && y2 - y1 >= 2)) return null;
  return { x: x1, y: y1, width: x2 - x1, height: y2 - y1 };
}

/**
 * @param {Buffer} image JPEG or PNG
 * @param {string} question a question that yes or no answers
 * @returns {{answer: 'yes'|'no'|'unsure', confidence: number, likelihood: number, box: object|null, model: string}}
 */
export async function askVision({ image, question, wantBox = true }) {
  const size = imageSize(image);
  if (!size) throw new BadQuestion('image must be a JPEG or PNG');
  if (!question?.trim()) throw new BadQuestion('question is required');
  const model = visionModel();
  const images = [image.toString('base64')];
  const { text, logprobs } = await chat({
    model, images, logprobs: true, maxTokens: 4,
    prompt: `${question.trim()}\nAnswer with one word, yes or no.`,
  });
  const verdict = readAnswer(text, logprobs);
  let box = null;
  if (wantBox && verdict.answer === 'yes') {
    const found = await chat({
      model, images, format: BOX_FORMAT, maxTokens: 60,
      prompt: `The answer to "${question.trim()}" is yes. Locate the object that shows it and give its bounding box as JSON: {"bbox_2d": [x1, y1, x2, y2]}`,
    });
    box = readBox(found.text, size, /qwen3-vl/i.test(model));
  }
  return { ...verdict, box, model };
}

/** The caller sent something unusable, as opposed to the model failing. */
export class BadQuestion extends Error {}
