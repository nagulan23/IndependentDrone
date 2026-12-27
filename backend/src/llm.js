// Turns a sentence into a plan: a list of tool calls. Falls back to simple rules only when no
// model can be reached. The vision model is not the fallback: in eval_planner.js it got 14 of 18
// plans right against 18 for the coder, and turned "15 m north" into 15 m south.
import { chat } from './ollama.js';

const PLANNERS = () => [
  process.env.OLLAMA_MODEL || 'qwen2.5-coder:7b',
  process.env.OLLAMA_FALLBACK_MODEL,
].filter(Boolean);

const SYSTEM_PROMPT = `
You are an AI Drone Dispatch Orchestrator. Your job is to translate human natural language flight requests into structured JSON tool calls.

Available Tools:
1. takeoff(altitude: number) -> Use only when the user asks to take off or climb (default altitude = 5).
2. land() -> Use when user asks to land the vehicle where it is.
3. flyTo(latitude: number, longitude: number, altitude: number) -> Use when specific GPS coordinates are provided.
4. measureTarget(target_object: string) -> Use when asked to measure, or for the height of, a tree, building, or object.
5. hoverOverCar(followSeconds: number) -> Use only when asked to find, hover over or follow the red car with no area given. followSeconds is 0 unless asked to follow.
6. searchArea(target: string, colour: string, area: {north_min, north_max, east_min, east_max}, altitude: number, look: string) -> Use when asked to search an area for something, or whether something is in an area. target is the thing in the user's words, such as "white van". colour is one of red, orange, yellow, green, blue; leave it out for any other colour or when no colour is named. The area is in metres north and east of the start, and south and west are negative. altitude is 6 unless the user says a height for the search. look is down unless the user asks for a forward or a wiper view. It returns candidates a person must confirm.
7. landOnPad() -> Use when asked to land on the pad, marker or landing pad. Use land() for any other landing.
8. returnToLaunch() -> Use when asked to return home or return to launch.

Rules:
- Include only the steps the user asked for, in their order. Do not add a takeoff or a landing.
- When the request is not about flying the drone, return an empty list of actions.

OUTPUT FORMAT:
Return ONLY a valid JSON object matching this schema without any markdown formatting or commentary:
{
  "actions": [
    { "tool": "takeoff", "args": { "altitude": 5 } },
    { "tool": "measureTarget", "args": { "target_object": "tree" } }
  ]
}
`;

const number = (v) => typeof v === 'number' && Number.isFinite(v);
const optional = (check) => (v) => v === undefined || v === null || check(v);
const TOOLS = {
  takeoff: { altitude: optional((v) => number(v) && v > 0) },
  land: {},
  flyTo: { latitude: number, longitude: number, altitude: optional(number) },
  measureTarget: {},
  hoverOverCar: { followSeconds: optional(number) },
  searchArea: {
    area: (a) => !!a && ['north_min', 'north_max', 'east_min', 'east_max'].every((k) => number(a[k])),
    altitude: optional(number),
  },
  landOnPad: {},
  returnToLaunch: {},
};
const FORMAT = {
  type: 'object',
  required: ['actions'],
  properties: {
    actions: {
      type: 'array',
      items: {
        type: 'object',
        required: ['tool', 'args'],
        properties: { tool: { type: 'string', enum: Object.keys(TOOLS) }, args: { type: 'object' } },
      },
    },
  },
};

class BadPlan extends Error {}

/** Refuse a plan with an unknown tool or a missing number, rather than fly part of it. */
export function checkPlan(actions) {
  if (!Array.isArray(actions)) throw new BadPlan('the plan is not a list of steps');
  for (const { tool, args } of actions) {
    if (!Object.hasOwn(TOOLS, tool)) throw new BadPlan(`unknown step "${tool}"`);
    for (const [name, valid] of Object.entries(TOOLS[tool])) {
      if (!valid(args?.[name])) throw new BadPlan(`${tool} needs a usable ${name}`);
    }
  }
  return actions;
}

/** Ask one model for a plan. Throws BadPlan when it answers with something unusable. */
export async function planWith(model, prompt) {
  const { text } = await chat({ model, system: SYSTEM_PROMPT, prompt, format: FORMAT });
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new BadPlan('the answer is not JSON');
  }
  const actions = checkPlan(parsed.actions);
  for (const { tool, args } of actions) if (tool === 'searchArea') args.area = inOrder(args.area);
  return actions;
}

/** "12 to 30 m south" comes back as -12 to -30: the right area with its ends swapped. */
const inOrder = (a) => ({
  ...a,
  north_min: Math.min(a.north_min, a.north_max), north_max: Math.max(a.north_min, a.north_max),
  east_min: Math.min(a.east_min, a.east_max), east_max: Math.max(a.east_min, a.east_max),
});

export async function parseNaturalLanguageCommand(userPrompt) {
  let badPlan = null;
  for (const model of PLANNERS()) {
    try {
      const actions = await planWith(model, userPrompt);
      console.log(`[LLM Orchestrator] ${model} planned:`, JSON.stringify(actions));
      return actions;
    } catch (error) {
      console.warn(`[LLM Orchestrator] ${model}: ${error.message}`);
      if (error instanceof BadPlan) badPlan = error;
    }
  }
  // A model understood the words but not well enough to fly: say so instead of guessing.
  if (badPlan) throw new Error(`Could not make a safe plan: ${badPlan.message}`);
  console.warn('[LLM Fallback] No model reachable, using the rule-based parser');
  return planWithRules(userPrompt);
}

/** The commands the drone must understand with no language model at all. */
export function planWithRules(userPrompt) {
  const lower = userPrompt.toLowerCase();
  const actions = [];

  if (lower.includes('take off') || lower.includes('takeoff') || lower.includes('fly up')) {
    const match = lower.match(/\b(\d+)\s*(m|meter|meters|feet)?\b/);
    const alt = match ? parseFloat(match[1]) : 5.0;
    actions.push({ tool: 'takeoff', args: { altitude: alt } });
  }

  if (/\bcar\b/.test(lower) && /(find|hover|follow|over)/.test(lower)) {
    actions.push({ tool: 'hoverOverCar', args: { followSeconds: /follow/.test(lower) ? 20 : 0 } });
  } else if (lower.includes('return to launch') || lower.includes('return home') || /\brtl\b/.test(lower)) {
    actions.push({ tool: 'returnToLaunch', args: {} });
  } else if (/\bland\b.*\b(pad|marker)\b/.test(lower)) {
    actions.push({ tool: 'landOnPad', args: {} });
  } else if (/\bland\b|come down/.test(lower)) {
    actions.push({ tool: 'land', args: {} });
  }

  const fly = lower.match(/(?:fly|go|navigate) to[^\d-]*(-?\d+\.\d+)[^\d-]+(-?\d+\.\d+)(?:[^\d-]+(\d+(?:\.\d+)?))?/);
  if (fly) {
    actions.push({ tool: 'flyTo', args: { latitude: parseFloat(fly[1]), longitude: parseFloat(fly[2]), altitude: fly[3] ? parseFloat(fly[3]) : 5.0 } });
  }

  if (lower.includes('measure') || lower.includes('tree') || lower.includes('height')) {
    actions.push({ tool: 'measureTarget', args: { target_object: 'tree' } });
  }

  return actions;
}
