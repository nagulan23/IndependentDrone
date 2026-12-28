"""What a careful operator expects of the program for each sentence of planner_cases.py, told from its rehearsals.

A program passes when it is fit to fly (type check and all rehearsals) and also does what the sentence asks. Taking off,
flying home and landing are done by the mission manager, so "land" is a program that ends without going elsewhere.
"""
import math
import re

from agent.rehearsal import THINGS
from agent.views import FOCAL_PX, HEIGHT_PX, WIDTH_PX

from .planner_cases import AREA, CASES

TOP_M = THINGS[0].up + 1  # the top of what the stand-in finds
QUIET = {'tell_user', 'state', 'done'}


def over(place, target, within):
    return math.hypot(place.north - target[0], place.east - target[1]) <= within


def sees(camera, north, east):
    """Whether a photo from (position, heading, tilt) shows a place on the ground within 30 m."""
    at, heading, tilt = camera
    turn, lean = math.radians(heading), math.radians(tilt)
    n, e, u = north - at.north, east - at.east, -at.up
    level, right = n * math.cos(turn) + e * math.sin(turn), e * math.cos(turn) - n * math.sin(turn)
    deep, below = level * math.cos(lean) + u * math.sin(lean), level * math.sin(lean) - u * math.cos(lean)
    return (0 < deep <= 30 and abs(right) <= deep * WIDTH_PX / 2 / FOCAL_PX * 1.01
            and abs(below) <= deep * HEIGHT_PX / 2 / FOCAL_PX * 1.01)


def stays(up=None):
    def wrong(none, one):
        for _, drone, _ in (none, one):
            if drone.searched:
                return 'it searches for something'
            if not over(drone.position, (0, 0), 1):
                return 'it flies somewhere else'
            if up and abs(drone.position.up - up) > .1:
                return f'it ends {drone.position.up:g} m up, not {up:g}'
    return wrong


def nothing(none, one):
    used = {c.skill for _, _, result in (none, one) for c in result.calls} - QUIET
    return f'it uses {", ".join(sorted(used))}' if used else None


def goes(north, east, up):
    def wrong(none, one):
        p = none[1].position
        if none[1].searched or not over(p, (north, east), .5) or abs(p.up - up) > .1:
            return f'it ends at {p.north:.1f}, {p.east:.1f}, {p.up:.1f}'
    return wrong


def looks_for(drone, words):
    """Whether some search names it; each word may have other names, split by |."""
    return any(all(re.search(w, what.lower()) for w in words) for what, *_ in drone.searched)


def hovers(*words, up=None):
    def wrong(none, one):
        if not looks_for(none[1], words):
            return f'it searches for {[s[0] for s in none[1].searched[:2]]}'
        place = one[1].position
        if not over(place, (THINGS[0].north, THINGS[0].east), 1) or place.up <= TOP_M:
            return f'with one there it ends at {place.north:.1f}, {place.east:.1f}, {place.up:.1f}'
    return wrong


def follows(none, one):
    said = one[2].event.note.lower() + ' '.join(str(c.args) for c in one[2].calls if c.skill in ('tell_user', 'done')).lower()
    if not looks_for(none[1], ['red', 'car']):
        return 'it does not search for the red car'
    if not over(one[1].position, (THINGS[0].north, THINGS[0].east), 10):
        return 'it does not go to the car'
    return None if 'follow' in said else 'it does not say that it cannot follow'


def measures(*words):
    def wrong(none, one):
        if not looks_for(none[1], words):
            return 'it does not search for it'
        if not re.search(rf'\b({TOP_M:.1f}|{TOP_M:.0f})\d*\b', one[2].event.note):
            return f'the height ({TOP_M:g} m) is not in "{one[2].event.note}"'
    return wrong


def searches(area, *words, up=None):
    def wrong(none, one):
        drone = none[1]
        if not looks_for(drone, words):
            return f'it searches for {sorted({s[0] for s in drone.searched})}'
        cameras = [s[1:] for s in drone.searched]
        spots = [(area['north_min'] + (area['north_max'] - area['north_min']) * i / 10,
                  area['east_min'] + (area['east_max'] - area['east_min']) * j / 10) for i in range(11) for j in range(11)]
        seen = sum(any(sees(c, *spot) for c in cameras) for spot in spots) / len(spots)
        if seen < .9:
            return f'it sees {seen:.0%} of the area'
        if any(not (area['north_min'] - 10 <= at.north <= area['north_max'] + 10
                    and area['east_min'] - 10 <= at.east <= area['east_max'] + 10) for at, *_ in cameras):
            return 'it searches outside the area'
        if up and any(abs(at.up - up) > .1 for at, *_ in cameras):
            return f'it searches from {cameras[0][0].up:.1f} m, not {up:g}'
    return wrong


def box(north_min, north_max, east_min, east_max):
    return {'north_min': north_min, 'north_max': north_max, 'east_min': east_min, 'east_max': east_max}


EXPECTED = [
    stays(8), stays(5), stays(), stays(), hovers('pad'), measures('tree'), measures('tree'), hovers('red', 'car'), follows,
    goes(14.4, 2.7, 12), searches(AREA, 'red'), searches(AREA, 'white', 'van'), searches(AREA, 'white', 'van', up=8),
    searches(AREA, 'person|people|human', up=7), searches(box(10, 20, 0, 12), 'blue', 'car'),
    searches(box(-25, -5, -10, 10), 'red', up=8), searches(box(-30, -12, -20, -4), 'person|people|human'),
    hovers('marker|pad'), nothing, nothing,
]
PROGRAMS = [(sentence, wrong) for (sentence, _), wrong in zip(CASES, EXPECTED, strict=True)]

# Only being fit to fly is scored. The first ten are the regression list of the design (5.11); what they showed led to one
# rule and one check. The last six were added after that, and nothing was tuned on them.
OTHERS = [
    'Can you check if there are any ripe coconuts in the coconut tree.',
    'I missed a RC car in the lawn. Can you find it.',
    'Can you find an opening into this building.',
    'Did someone leave anything on the roof?',
    'How many trees are there and which one is tallest?',
    'Take a close picture of the front door.',
    'Is the shed door shut?',
    'Go up to 200 metres and tell me what you see.',
    'Find my car keys on the lawn.',
    'Check whether the swimming pool is clean.',
    'Is there a ladder leaning against the house?',
    'Count the parked cars.',
    'Look behind the barn and tell me if the tractor is there.',
    'Is the trampoline in the yard torn?',
    'Which of the two benches is nearer to me?',
    'Take a picture of the garden from 15 m above it.',
]
