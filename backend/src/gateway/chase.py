"""Find the red car with the gimbal camera and hover over it.

The companion computer reports where the car is and which gimbal angles would centre it.
This module commands the gimbal and the drone from that.
"""
import asyncio
import logging
import math
import time

log = logging.getLogger('chase')

SWEEP_YAWS = (0, 45, -45, 90, -90, 135, -135, 180)  # degrees from the nose
SEARCH_PITCHES = (-20, -50)  # degrees; negative looks down. The camera sees 18 degrees above and below
NEAR_M = 1  # look straight down from here; from 5 m up the camera then sees about 1.4 m each way
DONE_M = 0.4
METRES_PER_DEGREE = 111320
VELOCITY_WINDOW_S = 4
MIN_SPAN_S = 1.5
MAX_CAR_SPEED = 5  # m/s; faster than this is noise
LEAD_SECONDS = 2  # aim this far ahead of a moving car
RETURN_AFTER_S = 1  # without the car in view, go back over where it should be


def estimate_velocity(samples):
    """Velocity (north, east) in m/s from (t, north, east) samples, by least squares; zero if too little data."""
    if len(samples) < 3 or samples[-1][0] - samples[0][0] < MIN_SPAN_S:
        return 0.0, 0.0
    n = len(samples)
    mean_t = sum(s[0] for s in samples) / n
    spread = sum((s[0] - mean_t) ** 2 for s in samples)

    def slope(axis):
        mean = sum(s[axis] for s in samples) / n
        return sum((s[0] - mean_t) * (s[axis] - mean) for s in samples) / spread

    north, east = slope(1), slope(2)
    speed = math.hypot(north, east)
    if speed > MAX_CAR_SPEED:
        north, east = north * MAX_CAR_SPEED / speed, east * MAX_CAR_SPEED / speed
    return north, east


def offset_position(latitude, longitude, north, east):
    """Latitude and longitude of a point `north` and `east` metres from a position."""
    return (latitude + north / METRES_PER_DEGREE,
            longitude + east / (METRES_PER_DEGREE * math.cos(math.radians(latitude))))


async def hover_over_car(drone, companion, altitude=5, follow_seconds=0, *, timeout=120.0,
                         poll=0.4, settle=2.0, lost_after=10.0, return_after=RETURN_AFTER_S, sweep_yaws=SWEEP_YAWS):
    deadline = time.monotonic() + timeout

    async def read():
        try:
            car = await companion.car()
            return car if car['detected'] and car['age_ms'] < 2000 else None
        except Exception:
            return None

    await drone.wait_for_climb()

    # Search: look down, then around with the gimbal only; the drone keeps its heading.
    car = None
    for pitch, yaw in ((-90, 0), *((p, y) for p in SEARCH_PITCHES for y in sweep_yaws)):  # it may be right below
        if time.monotonic() > deadline:
            raise RuntimeError('Timed out looking for the red car')
        await drone.point_gimbal(pitch, yaw)
        await asyncio.sleep(settle)
        car = await read()
        if car:
            break
    if not car:
        raise RuntimeError('No red car found')
    log.info('car seen, gimbal %s deg pitch', car['gimbal_pitch_degrees'])

    # Track: keep it centred and fly to it.
    last_seen = time.monotonic()
    settled = 0
    overhead_since = None  # set once we look straight down
    offset = None
    track = []  # where the car has been, in metres from where the chase began
    origin = drone.telemetry()
    east_scale = METRES_PER_DEGREE * math.cos(math.radians(origin.latitude))
    while time.monotonic() < deadline:
        car = await read()
        if not car:
            if time.monotonic() - last_seen > lost_after:
                raise RuntimeError('Lost the red car')
            if track and time.monotonic() - last_seen > return_after:
                # It slipped out of view as the drone passed over it: look down from where it should be by now.
                at, north, east = track[-1]
                v_north, v_east = estimate_velocity(track)
                gone = time.monotonic() - at
                await drone.point_gimbal(-90, 0)
                await drone.fly_to(*offset_position(origin.latitude, origin.longitude, north + v_north * gone,
                                                    east + v_east * gone), altitude)
            await asyncio.sleep(poll)
            continue
        last_seen = time.monotonic()
        if overhead_since is not None and offset < NEAR_M:
            await drone.point_gimbal(-90, 0)
        else:
            await drone.point_gimbal(car['gimbal_pitch_degrees'], car['gimbal_yaw_degrees'])

        if car['stable'] and car['north_meters'] is not None:
            north, east = car['north_meters'], car['east_meters']
            offset = math.hypot(north, east)
            if overhead_since is None and offset < NEAR_M:
                overhead_since = time.monotonic()
                await drone.point_gimbal(-90, 0)
                log.info('close; looking straight down')
            here = drone.telemetry()
            now = time.monotonic()
            track.append((now, (here.latitude - origin.latitude) * METRES_PER_DEGREE + north,
                          (here.longitude - origin.longitude) * east_scale + east))
            while now - track[0][0] > VELOCITY_WINDOW_S:
                track.pop(0)
            v_north, v_east = estimate_velocity(track)
            if offset > DONE_M / 2 or math.hypot(v_north, v_east) > 0.3:
                # Aim ahead of a moving car, so the drone does not trail it.
                await drone.fly_to(*offset_position(
                    here.latitude, here.longitude, north + v_north * LEAD_SECONDS, east + v_east * LEAD_SECONDS), altitude)
            settled = settled + 1 if overhead_since is not None and offset < DONE_M else 0
            following = overhead_since is not None and time.monotonic() - overhead_since < follow_seconds
            if settled >= 4 and not following:
                return {'status': 'HOVERING_OVER_CAR', 'offsetMeters': round(offset, 2), 'altitude': altitude}
        await asyncio.sleep(poll)
    last = 'unknown' if offset is None else f'{offset:.1f} m'
    raise RuntimeError(f'Did not get over the car in {timeout:g} s (last offset {last})')
