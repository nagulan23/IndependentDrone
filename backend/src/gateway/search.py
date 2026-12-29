"""Search an area for a thing described in words or by colour, and hover over one the operator confirms.

The drone flies the sweep and finds the candidates by itself; this module starts it, waits, has the
vision model rank the candidates when there is a description, and hands them (with their best
frames) to whoever decides.
"""
import asyncio
import contextlib
import logging
import time
from typing import get_args

from contracts.gateway import Look

from .verify import verify

log = logging.getLogger('search')

DRONE_COLOURS = ('red', 'orange', 'yellow', 'green', 'blue')


async def search_area(drone, companion, ask=None, *, target=None, colour=None, area=None, altitude=None, look=None,
                      pitch_deg=None, timeout=240.0, poll=1.0, settle=2.5, on_progress=lambda progress: None, service=None):
    """With `service`, the drone service, the best candidates are looked at again from several sides."""
    altitude = 6 if altitude is None else altitude
    look = 'down' if look is None else look
    pitch_deg = 35 if pitch_deg is None else pitch_deg
    if look not in get_args(Look):
        raise ValueError('look must be down, forward or wiper')
    if not colour and not target:
        raise ValueError('Say what to look for: a target in words, a colour, or both')
    # With a description the drone reports everything that stands out and the vision model
    # decides. A colour narrows that down only when the drone's detector knows it.
    if target and colour not in DRONE_COLOURS:
        colour = 'any'
    on_progress({'phase': 'preparing'})
    await drone.wait_for_climb()
    # Looking down finds small things on open ground and gives exact positions. A forward tilt
    # sees the sides of upright things far away; the wiper swings it left and right as well.
    await drone.point_gimbal(-90 if look == 'down' else -pitch_deg, 0)
    await asyncio.sleep(settle)
    await companion.start_search({'colour': colour, 'area': area, 'altitude': altitude, 'look': look, 'pitch_deg': pitch_deg})
    end = time.monotonic() + timeout
    status = None
    swing = 0
    next_swing = 0.0
    while time.monotonic() < end:
        await asyncio.sleep(poll)
        status = await companion.search_status()
        if status['state'] != 'searching':
            break
        on_progress({'phase': 'sweeping', 'waypoint': status.get('waypoint'), 'waypoints': status.get('waypoints'),
                     'seen': status.get('candidates')})
        if look == 'wiper' and time.monotonic() >= next_swing:
            swing += 1
            next_swing = time.monotonic() + 4
            with contextlib.suppress(Exception):
                await drone.point_gimbal(-pitch_deg, 35 if swing % 2 else -35, yaw_rate=25)
    if status is None or status['state'] == 'searching':
        with contextlib.suppress(Exception):
            await companion.stop_search()
        raise RuntimeError(f'Search not finished in {timeout:g} s')
    candidates = await companion.search_candidates()
    log.info('%s: %d candidate(s) for %s', status['state'], len(candidates), target or colour)
    if status['state'] == 'failed':
        raise RuntimeError(f"Search failed: {status.get('reason')}")
    if target:
        candidates = await rank_candidates(companion, ask, target, candidates, on_progress)
    if service and target and candidates and status['state'] == 'finished':
        candidates = await look_again(drone, service, ask, target, candidates, on_progress)
    ended = {'blocked': 'SEARCH_BLOCKED', 'stopped': 'SEARCH_STOPPED'}.get(status['state'], 'SEARCH_FINISHED')
    return {'status': ended, 'reason': status.get('reason'), **({'target': target} if target else {}),
            'colour': colour, 'look': look, 'candidates': candidates}


# The model is cautious about odd-looking things: on the simulator's pictures right descriptions
# got a likelihood of 0.16 to 0.83 and wrong ones at most 0.005, so its plain "no" is not enough
# to write a candidate off. Set the limits again when real photos are available.
LIKELY = 0.5
POSSIBLE = 0.05


def verdict(answer, likelihood):
    if answer == 'unsure' or POSSIBLE <= likelihood < LIKELY:
        return 'possible'
    return 'likely' if likelihood >= LIKELY else 'unlikely'


async def judge(ask, target, picture):
    """What the vision model says about one picture."""
    r = await ask(picture, f'Seen from a drone: is the main object in this picture a {target}?', want_box=False)
    return {'verdict': verdict(r['answer'], r['likelihood']), 'answer': r['answer'],
            'confidence': r['confidence'], 'likelihood': r['likelihood']}


def unjudged(error):
    return {'verdict': 'possible', 'answer': 'unsure', 'confidence': 0, 'likelihood': 0, 'error': str(error) or type(error).__name__}


def likeliest_first(candidates):
    """One that could not be judged goes before the clear noes, so nobody overlooks it."""
    return sorted(candidates, reverse=True, key=lambda c: POSSIBLE if c['vision']['answer'] == 'unsure' else c['vision']['likelihood'])


async def rank_candidates(companion, ask, target, candidates, on_progress=lambda progress: None):
    """Ask the vision model about each candidate's picture and put the likeliest first."""
    judged = []

    def report():
        on_progress({'phase': 'judging', 'judged': len(judged), 'total': len(candidates),
                     'candidates': [*judged, *candidates[len(judged):]]})

    report()
    for candidate in candidates:  # one at a time: the Mac holds one model
        try:
            vision = await judge(ask, target, await companion.candidate_crop(candidate['id']))
        except Exception as error:
            vision = unjudged(error)
        log.info('candidate %s: %s? %s (%s) %s', candidate['id'], target, vision['verdict'], vision['likelihood'],
                 vision.get('error', ''))
        judged.append({**candidate, 'vision': vision})
        report()
    return likeliest_first(judged)


async def look_again(drone, service, ask, target, candidates, on_progress):
    """The best candidates from several sides: placed by all of what stands there, and judged by a close picture."""
    async def judged(picture):
        try:
            return await judge(ask, target, picture)
        except Exception as error:
            return unjudged(error)

    def report(now):
        on_progress({'phase': 'verifying', 'verified': sum('views' in c for c in now), 'candidates': now})
    report(candidates)
    candidates = await verify(service, drone.hold, judged, candidates, on_change=report)
    return likeliest_first(candidates)


async def confirm_candidate(drone, companion, id, altitude=6, known=()):
    """Fly to a candidate and hover above it. `known` are those of the last search, whose places were looked at again."""
    candidates = list(known) or await companion.search_candidates()
    found = next((c for c in candidates if c['id'] == id), None)
    if not found:
        raise RuntimeError(f"No candidate {id}; there are {', '.join(str(c['id']) for c in candidates) or 'none'}")
    await drone.fly_to(found['latitude'], found['longitude'], altitude)
    return {'status': 'GOING_TO_CANDIDATE', 'id': found['id'],
            'northMeters': found['north_meters'], 'eastMeters': found['east_meters']}
