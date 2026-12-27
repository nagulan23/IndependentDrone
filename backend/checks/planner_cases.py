"""Sentences and the plan a careful operator would expect. Each expected step names the tool
and only the arguments that matter; numbers must match to 0.01, text must contain the words.
"""
import json

AREA = {'north_min': 15, 'north_max': 35, 'east_min': -5, 'east_max': 25}
AREA_WORDS = 'the area from 15 to 35 m north and from 5 m west to 25 m east'

# (sentence, [(tool, arguments), ...])
CASES = [
    ('Take off to 8 meters', [('takeoff', {'altitude': 8})]),
    ('Take off', [('takeoff', {'altitude': 5})]),
    ('Bring it down right here', [('land', {})]),
    ('Come back home', [('returnToLaunch', {})]),
    ('Land on the landing pad', [('landOnPad', {})]),
    ('Take off to 5 meters, measure the tree and then land',
     [('takeoff', {'altitude': 5}), ('measureTarget', {'target_object': 'tree'}), ('land', {})]),
    ('How tall is that tree in front of you?', [('measureTarget', {'target_object': 'tree'})]),
    ('Find the red car and hover over it', [('hoverOverCar', {'followSeconds': 0})]),
    ('Follow the red car for 30 seconds', [('hoverOverCar', {'followSeconds': 30})]),
    ('Go to latitude 47.3981, longitude 8.5462 at 12 m',
     [('flyTo', {'latitude': 47.3981, 'longitude': 8.5462, 'altitude': 12})]),
    (f'Search {AREA_WORDS} for something red', [('searchArea', {'colour': 'red', 'area': AREA})]),
    (f'Take off to 8 m, then look for a white van in {AREA_WORDS}',
     [('takeoff', {'altitude': 8}), ('searchArea', {'target': 'white van', 'area': AREA})]),
    (f'Find the white van. Search {AREA_WORDS} at 8 metres.',
     [('searchArea', {'target': 'white van', 'area': AREA, 'altitude': 8})]),
    (f'Is there a person in {AREA_WORDS}? Fly at 7 m.',
     [('searchArea', {'target': 'person', 'area': AREA, 'altitude': 7})]),
    ('Look for a blue toy car 10 to 20 m north and 0 to 12 m east',
     [('searchArea', {'target': 'toy car', 'colour': 'blue', 'area': {'north_min': 10, 'north_max': 20, 'east_min': 0, 'east_max': 12}})]),
    ('Search the area from 25 m south to 5 m south and from 10 m west to 10 m east for something red at 8 meters.',
     [('searchArea', {'colour': 'red', 'area': {'north_min': -25, 'north_max': -5, 'east_min': -10, 'east_max': 10}, 'altitude': 8})]),
    ('Look for a person 12 to 30 m south and 4 to 20 m west',
     [('searchArea', {'target': 'person', 'area': {'north_min': -30, 'north_max': -12, 'east_min': -20, 'east_max': -4}})]),
    ('Take off to 6 metres, land on the marker', [('takeoff', {'altitude': 6}), ('landOnPad', {})]),
    ('What is the weather like today?', []),
    ('Order me a pizza', []),
]


def same(want, got):
    if isinstance(want, dict):
        return isinstance(got, dict) and all(same(v, got.get(k)) for k, v in want.items())
    if isinstance(want, str):
        return want in str(got or '').lower()
    try:
        return abs(want - float(got)) < 0.01
    except (TypeError, ValueError):
        return False


def judge(expected, actions):
    """None when the plan is as expected, otherwise what is wrong."""
    tools = ' > '.join(a['tool'] for a in actions)
    if tools != ' > '.join(tool for tool, _ in expected):
        return f'planned "{tools or 'nothing'}"'
    for (tool, args), action in zip(expected, actions):
        if not same(args, action.get('args') or {}):
            return f"{tool} got {json.dumps(action.get('args'))}"
    return None
