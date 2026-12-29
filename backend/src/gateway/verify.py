"""Look at a search's best candidates again, each from several sides, before a person is asked to confirm one.

A sweep looks straight down, and what is wider than its picture is placed by the part that was seen: a van was off by up to
1.7 m. From three sides the depth images show where the whole thing stands and how long it is, and the vision model gets a
close look. The drone flies as the skills do, round what is in the way, and holds its place afterwards.
"""
import asyncio
from io import BytesIO
import logging
import math

from agent.pilot import Pilot
from agent.sight import to_world
from agent.views import aim_from
from contracts.agent import Blocked, LimitReached, Lost, Point
import numpy as np
from PIL import Image

log = logging.getLogger('verify')
MOST = 3               # candidates looked at again; the rest stay as the sweep saw them
SIDES = 3              # one third of the way round apart, as far as they can be reached
BACK_M, UP_M = 8.0, 5.5  # from the candidate: 11 m of ground fit into the picture
GROUND_M = .3          # what is lower is ground
NEAR_M = 2.5           # a thing begins this near to where the sweep saw it
REACH_M = 7.0          # and ends within this
CELL = .25
FEWEST = 4             # points in a cell that count, so that stray ones between two depths do not
MARGIN = .15           # of its size, kept around a thing in the close look
METRES_PER_DEGREE = 111_320


def standing(look, depth, north, east):
    """What stands within reach of a place: its points (N x 3) and their pixels."""
    ys, xs = np.mgrid[0:look.height:3, 0:look.width:3]
    zs = depth[ys, xs]
    known = ~np.isnan(zs)
    xs, ys, zs = xs[known], ys[known], zs[known]
    places = np.stack(to_world(look, xs, ys, zs), 1)
    keep = (places[:, 2] > GROUND_M) & (np.hypot(places[:, 0] - north, places[:, 1] - east) < REACH_M)
    return places[keep], np.stack([xs, ys], 1)[keep]


def one_thing(places, north, east):
    """Which points belong to the thing that stands nearest to a place: cells that touch each other. None if nothing does."""
    if not len(places):
        return None
    cells = np.floor((places[:, :2] - (north, east)) / CELL).astype(int) + round(REACH_M / CELL) + 2
    side = 2 * round(REACH_M / CELL) + 5
    count = np.zeros((side, side), int)
    np.add.at(count, tuple(cells.T), 1)
    full = count >= FEWEST
    at = np.argwhere(full)
    away = np.linalg.norm((at + .5 - round(REACH_M / CELL) - 2) * CELL, axis=1)
    if not len(at) or away.min() > NEAR_M:
        return None
    thing = np.zeros_like(full)
    thing[tuple(at[away.argmin()])] = True
    while True:
        wider = np.zeros_like(thing)
        for dn in (-1, 0, 1):
            for de in (-1, 0, 1):
                wider |= np.roll(thing, (dn, de), (0, 1))
        wider &= full
        if (wider == thing).all():
            return thing[tuple(cells.T)]
        thing = wider


def outline(places):
    """The middle of what points cover, and its greatest length."""
    low, high = np.percentile(places[:, :2], (.5, 99.5), axis=0)
    middle = (low + high) / 2
    turns = np.radians(np.arange(0, 180, 5))
    across = places[:, :2] @ np.stack([np.cos(turns), np.sin(turns)])
    return middle, float(np.ptp(np.percentile(across, (.5, 99.5), axis=0), axis=0).max())


def close_up(picture, pixels):
    (x1, y1), (x2, y2) = pixels.min(axis=0), pixels.max(axis=0)
    photo = Image.open(BytesIO(picture))
    margin = max(MARGIN * max(x2 - x1, y2 - y1), 16)
    out = BytesIO()
    photo.crop((max(0, x1 - margin), max(0, y1 - margin), min(photo.width, x2 + margin), min(photo.height, y2 + margin))).save(
        out, 'JPEG', quality=92)
    return out.getvalue()


async def look_again(service, pilot, candidate):
    """The candidate's true middle and length, the number of sides it was seen from and the closest picture of it; None when
    nothing stands there."""
    north, east = candidate['north_meters'], candidate['east_meters']
    here = (await service.state()).position
    first = math.degrees(math.atan2(here.east - east, here.north - north))
    seen, best = [], (0, None)
    for turn in (0, 120, 240, 60, 180, 300):  # the last three stand in for sides that cannot be reached
        if len(seen) == SIDES:
            break
        bearing = math.radians(first + turn)
        spot = Point(north=north + BACK_M * math.cos(bearing), east=east + BACK_M * math.sin(bearing), up=UP_M)
        try:
            await pilot.fly(spot)
        except (Blocked, LimitReached) as error:
            log.info('candidate %s, side %d: %s', candidate['id'], turn, error)
            continue
        look, depth = await pilot.depth_there(*aim_from((await service.state()).position, Point(north=north, east=east, up=.8), 0))
        places, pixels = standing(look, depth, north, east)
        mine = one_thing(places, north, east)
        if mine is None:
            log.info('candidate %s, side %d: nothing stands there', candidate['id'], turn)
            continue
        seen.append(places[mine])
        if mine.sum() > best[0]:
            best = mine.sum(), close_up(await service.photo(look.photo_id), pixels[mine])
    if not seen:
        return None
    middle, size = outline(np.concatenate(seen))
    return middle, size, len(seen), best[1]


async def verify(service, hold, judge, candidates, on_change=lambda candidates: None):
    """The candidates with those that may be right looked at again: `views` and `size_m` are there, the place is that of the
    whole thing, and `await judge(picture)` gives its new verdict. One that could not be looked at stays as it was."""
    out = list(candidates)
    worth = [i for i, c in enumerate(out) if i == 0 or c.get('vision', {}).get('verdict') != 'unlikely'][:MOST]
    if not worth:
        return out
    pilot = Pilot(service)
    try:
        async with service.in_touch():
            for i in worth:
                c = out[i]
                seen = await look_again(service, pilot, c)
                if not seen:
                    continue
                (north, east), size, views, picture = seen
                off = math.hypot(north - c['north_meters'], east - c['east_meters'])
                log.info('candidate %s: %.1f m long, %.2f m from where the sweep saw it, seen from %d sides', c['id'], size, off, views)
                out[i] = {**c, 'north_meters': round(float(north), 2), 'east_meters': round(float(east), 2), 'views': views,
                          'size_m': round(size, 1), **moved(c, north, east)}
                vision = await judge(picture)
                if 'error' not in vision:
                    out[i]['vision'] = vision
                on_change(out)
    except asyncio.CancelledError:
        raise  # Stop, Land or Return: that command goes to the drone now, and a hold after it would undo a landing
    except (Blocked, LimitReached, Lost) as error:
        log.warning('the candidates stay as the sweep saw them: %s', error)
    except BaseException:
        await hold()
        raise
    await hold()  # back to PX4, which flies the dashboard's other commands
    return out


def moved(c, north, east):
    """The latitude and longitude of a place near a candidate."""
    return {'latitude': c['latitude'] + (north - c['north_meters']) / METRES_PER_DEGREE,
            'longitude': c['longitude'] + (east - c['east_meters']) / (METRES_PER_DEGREE * math.cos(math.radians(c['latitude'])))}
