"""Turns a sentence into a plan: a list of tool calls. Falls back to simple rules only when no
model can be reached. The vision model is not the fallback: in eval_planner it got 14 of 18
plans right against 18 for the coder, and turned "15 m north" into 15 m south.
"""
import json
import logging
import math
import os
import re

from .ollama import chat

log = logging.getLogger('planner')


def planners():
    return [m for m in (os.environ.get('OLLAMA_MODEL') or 'qwen2.5-coder:7b', os.environ.get('OLLAMA_FALLBACK_MODEL')) if m]


SYSTEM_PROMPT = """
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
"""


class BadPlan(Exception):
    pass


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def optional(check):
    return lambda value: value is None or check(value)


def usable_area(area):
    return isinstance(area, dict) and all(number(area.get(k)) for k in ('north_min', 'north_max', 'east_min', 'east_max'))


# Each tool, and the arguments that must be usable before anything flies.
TOOLS = {
    'takeoff': {'altitude': optional(lambda v: number(v) and v > 0)},
    'land': {},
    'flyTo': {'latitude': number, 'longitude': number, 'altitude': optional(number)},
    'measureTarget': {},
    'hoverOverCar': {'followSeconds': optional(number)},
    'searchArea': {'area': usable_area, 'altitude': optional(number)},
    'landOnPad': {},
    'returnToLaunch': {},
}
FORMAT = {
    'type': 'object',
    'required': ['actions'],
    'properties': {
        'actions': {
            'type': 'array',
            'items': {
                'type': 'object',
                'required': ['tool', 'args'],
                'properties': {'tool': {'type': 'string', 'enum': list(TOOLS)}, 'args': {'type': 'object'}},
            },
        },
    },
}


def check_plan(actions):
    """Refuse a plan with an unknown tool or a missing number, rather than fly part of it."""
    if not isinstance(actions, list) or not all(isinstance(a, dict) for a in actions):
        raise BadPlan('the plan is not a list of steps')
    for action in actions:
        tool, args = action.get('tool'), action.get('args') or {}
        if tool not in TOOLS:
            raise BadPlan(f'unknown step "{tool}"')
        if not isinstance(args, dict):
            raise BadPlan(f'{tool} has unusable arguments')
        for name, valid in TOOLS[tool].items():
            if not valid(args.get(name)):
                raise BadPlan(f'{tool} needs a usable {name}')
    return actions


def in_order(area):
    """"12 to 30 m south" comes back as -12 to -30: the right area with its ends swapped."""
    north = sorted((area['north_min'], area['north_max']))
    east = sorted((area['east_min'], area['east_max']))
    return {**area, 'north_min': north[0], 'north_max': north[1], 'east_min': east[0], 'east_max': east[1]}


async def plan_with(model, prompt):
    """Ask one model for a plan. Raises BadPlan when it answers with something unusable."""
    text, _ = await chat(model, prompt, system=SYSTEM_PROMPT, format=FORMAT)
    try:
        parsed = json.loads(text)
    except ValueError:
        raise BadPlan('the answer is not JSON') from None
    actions = check_plan(parsed.get('actions') if isinstance(parsed, dict) else None)
    for action in actions:
        if action['tool'] == 'searchArea':
            action['args']['area'] = in_order(action['args']['area'])
    return actions


async def parse_command(prompt):
    bad_plan = None
    for model in planners():
        try:
            actions = await plan_with(model, prompt)
            log.info('%s planned: %s', model, json.dumps(actions))
            return actions
        except Exception as error:
            log.warning('%s: %s', model, error)
            if isinstance(error, BadPlan):
                bad_plan = error
    # A model understood the words but not well enough to fly: say so instead of guessing.
    if bad_plan:
        raise RuntimeError(f'Could not make a safe plan: {bad_plan}')
    log.warning('No model reachable, using the rule-based parser')
    return plan_with_rules(prompt)


FLY_TO = re.compile(r'(?:fly|go|navigate) to[^\d-]*(-?\d+\.\d+)[^\d-]+(-?\d+\.\d+)(?:[^\d-]+(\d+(?:\.\d+)?))?', re.A)


def plan_with_rules(prompt):
    """The commands the drone must understand with no language model at all."""
    lower = prompt.lower()
    actions = []

    def has(*words):
        return any(w in lower for w in words)

    def matches(pattern):
        return re.search(pattern, lower, re.A)

    def add(tool, **args):
        actions.append({'tool': tool, 'args': args})

    if has('take off', 'takeoff', 'fly up'):
        height = matches(r'\b(\d+)\s*(m|meter|meters|feet)?\b')
        add('takeoff', altitude=int(height[1]) if height else 5)

    if matches(r'\bcar\b') and has('find', 'hover', 'follow', 'over'):
        add('hoverOverCar', followSeconds=20 if has('follow') else 0)
    elif has('return to launch', 'return home') or matches(r'\brtl\b'):
        add('returnToLaunch')
    elif matches(r'\bland\b.*\b(pad|marker)\b'):
        add('landOnPad')
    elif matches(r'\bland\b|come down'):
        add('land')

    if fly := FLY_TO.search(lower):
        add('flyTo', latitude=float(fly[1]), longitude=float(fly[2]), altitude=float(fly[3] or 5))

    if has('measure', 'tree', 'height'):
        add('measureTarget', target_object='tree')

    return actions
