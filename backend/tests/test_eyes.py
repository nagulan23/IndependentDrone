"""Boxes to places, merging, and the skills that see, with a drawn scene and no model."""
from io import BytesIO
import math

from agent.eyes import BOXES, Eyes
from agent.model import likelihoods, LocalModel
from agent.sight import measure, read_depth, Sightings, to_world, without_repeats
from contracts.agent import Look, Point, Seen, TooDark
from contracts.fakes import FakeDroneService, FakeModel
import numpy as np
from PIL import Image
import pytest

W, H, F = 1280, 720, 1108.5


def look(north=0.0, east=0.0, up=5.0, heading=0.0, tilt=0.0, id='1'):
    return Look(photo_id=id, taken_at=0, position=Point(north=north, east=east, up=up), heading=heading, tilt=tilt,
                width=W, height=H, focal_px=F)


def wall(distance=8.0):
    return np.full((H, W), distance, np.float32)


def box_at(across, down, wide, high, distance):
    """The box of something `across` m right and `down` m below the middle of the picture."""
    x, y, w, h = (v * F / distance for v in (across, down, wide, high))
    return tuple(round(v) for v in (W / 2 + x - w / 2, H / 2 + y - h / 2, W / 2 + x + w / 2, H / 2 + y + h / 2))


def fill(depth, box, value):
    depth[box[1]:box[3], box[0]:box[2]] = value


@pytest.mark.parametrize('heading, tilt, x, y, place', [
    (0, 0, W / 2, H / 2, (10, 0, 5)), (90, 0, W / 2, H / 2, (0, 10, 5)), (0, -90, W / 2, H / 2, (0, 0, -5)),
    (0, 0, W / 2 + F / 10, H / 2, (10, 1, 5)), (90, 0, W / 2 + F / 10, H / 2, (-1, 10, 5)),
    (0, 0, W / 2, H / 2 + F / 10, (10, 0, 4)), (0, -90, W / 2, H / 2 - F / 10, (1, 0, -5)),
    (180, -30, W / 2, H / 2, (-8.66, 0, 0))])
def test_a_pixel_and_a_depth_are_a_place(heading, tilt, x, y, place):
    assert to_world(look(heading=heading, tilt=tilt), x, y, 10) == pytest.approx(place, abs=.01)


def test_a_flat_picture_of_a_door_has_no_recess_and_a_real_one_does():
    box = box_at(1, .5, 1, 2, 8)
    painted = measure(look(), wall(), box)
    assert painted['recess_m'] == 0 and (painted['north'], painted['east'], painted['up']) == pytest.approx((8, 1, 4.5), abs=.02)
    room = wall()
    fill(room, box, 13)
    opened = measure(look(), room, box)
    assert opened['recess_m'] == 5 and opened['size_m'] == pytest.approx(2, abs=.02)
    assert (opened['north'], opened['east'], opened['top_m']) == pytest.approx((8, 1, 5.5), abs=.02)  # in the wall, not in the room
    fill(room, box, np.nan)  # nothing behind it within reach of the depth camera
    assert measure(look(), room, box)['recess_m'] == 22


def test_a_thing_before_a_far_wall_is_placed_at_itself_though_its_box_shows_the_wall():
    depth = wall(20)
    box = box_at(0, 0, 1, 1, 6)
    x1, y1, x2, y2 = box
    ys, xs = np.mgrid[y1:y2, x1:x2]
    dx, dy = (xs - W / 2) * 6 / F, (ys - H / 2) * 6 / F
    ball = dx ** 2 + dy ** 2 <= .25
    part = depth[y1:y2, x1:x2]
    part[ball] = 6 - np.sqrt(.25 - dx[ball] ** 2 - dy[ball] ** 2)
    seen = measure(look(), depth, box)
    assert (seen['north'], seen['east'], seen['up']) == pytest.approx((5.75, 0, 5), abs=.1)
    assert seen['recess_m'] < 0 and not seen['cut_off']


def test_an_airy_crown_before_the_sky_has_a_place():
    depth = np.full((H, W), np.nan, np.float32)
    box = box_at(1, -1, 5, 4, 12)
    fill(depth, box_at(1, 0, .3, 2, 12), 12)  # the trunk
    for i, distance in enumerate(np.linspace(9.8, 14.2, 12)):  # leaves on the near and the far side
        fill(depth, box_at(-.8 + .33 * i, -1.5, .1, 1.5, 12), distance)
    crown = measure(look(), depth, box)
    assert (crown['north'], crown['east']) == pytest.approx((12, 1), abs=.5) and crown['size_m'] == pytest.approx(5, abs=.3)
    assert measure(look(), np.full((H, W), np.nan, np.float32), box) is None


def lawn_from(up, tilt):
    """The depth of level ground seen from `up` metres at `tilt` degrees, and nothing above the horizon."""
    below = (np.arange(H) + .5 - H / 2) / F
    down = math.sin(math.radians(tilt)) - below * math.cos(math.radians(tilt))
    ground = np.where(down < -.02, -up / np.minimum(down, -.02), np.nan)
    return np.repeat(ground[:, None], W, axis=1).astype(np.float32)


@pytest.mark.parametrize('thin, high, across', [(.3, 8, 6), (.1, 3, 2), (.5, 9, 7)])  # a palm, a signpost, a mast with its stays
def test_a_thin_or_sparse_thing_before_a_lawn_is_measured_where_it_stands_not_where_the_lawn_behind_it_is(thin, high, across):
    depth = lawn_from(10, -20)
    where = 20.0
    base = where * (math.sin(math.radians(-20)) + 10 / where) / math.cos(math.radians(-20))  # metres below the axis, where it stands
    box = box_at(0, base - high / 2, across, high, where)
    x1, y1, x2, y2 = box
    ys, xs = np.mgrid[y1:y2, x1:x2]
    dx, dy = (xs - W / 2) * where / F, (ys - H / 2) * where / F
    stands = (np.abs(dx) <= thin / 2) | ((dy < dy.min() + high * .3) & (np.random.default_rng(2).random(dx.shape) < .35))  # the pole and a sparse top
    depth[y1:y2, x1:x2][stands] = where
    thing = measure(look(up=10, tilt=-20), depth, box)
    assert thing['distance'] == pytest.approx(where, abs=1.5) and thing['top_m'] > high / 2


def hillside_scene(rise, where, high, thin, up=18.0, tilt=-30):
    """Depth of a slope that rises `rise` m for every metre north, with a pole `high` m tall standing on it `where` m north of the camera."""
    camera = look(up=up, tilt=tilt)
    ys, xs = np.mgrid[0:H, 0:W]
    start = np.array([camera.position.north, camera.position.east, camera.position.up])
    aim = np.stack(to_world(camera, xs + .5, ys + .5, 1.0), -1) - start  # a ray for a depth of 1 along the camera's axis
    ground = (rise * start[0] - start[2]) / (aim[..., 2] - rise * aim[..., 0])
    depth = np.where((ground > 0) & (aim[..., 2] < rise * aim[..., 0]), ground, np.nan)
    on_pole = (where - start[0]) / aim[..., 0]
    place = start + on_pole[..., None] * aim
    stands = (on_pole > 0) & (np.abs(place[..., 1]) <= thin / 2) & (place[..., 2] >= rise * where) & (place[..., 2] <= rise * where + high)
    depth = np.where(stands & ~(depth < on_pole), on_pole, depth)
    return camera, depth.astype(np.float32), rise * where, stands


@pytest.mark.parametrize('rise', [0.0, .2, -.15])  # flat ground, a slope up the way the drone looks, and one down
def test_the_height_of_a_thing_is_above_the_ground_it_stands_on_not_above_the_start(rise):
    camera, depth, base, pole = hillside_scene(rise, 20, 8, .4)
    x1, x2 = round(W / 2 - 4 * F / 20), round(W / 2 + 4 * F / 20)
    rows = np.nonzero(pole.any(axis=1))[0]
    box = (x1, rows.min() - 4, x2, rows.max() + 8)
    thing = measure(camera, depth, box)
    assert thing['top_m'] == pytest.approx(base + 8, abs=.7)  # above the start: it follows the ground
    assert thing['height_m'] == pytest.approx(8, abs=.7)


def test_the_height_is_the_top_when_the_ground_it_stands_on_was_not_seen():
    depth = np.full((H, W), np.nan, np.float32)
    box = box_at(1, -1, 5, 4, 12)
    fill(depth, box_at(1, 0, .3, 2, 12), 12)
    for i, distance in enumerate(np.linspace(9.8, 14.2, 12)):
        fill(depth, box_at(-.8 + .33 * i, -1.5, .1, 1.5, 12), distance)
    seen = measure(look(), depth, box)
    assert seen['height_m'] == seen['top_m']


def test_the_border_of_the_picture_cuts_things_off_and_the_unknown_has_no_place():
    assert measure(look(), wall(), (0, 100, 200, 300))['cut_off'] and measure(look(), wall(), (900, 500, 1279, 700))['cut_off']
    assert measure(look(), np.full((H, W), np.nan, np.float32), (100, 100, 200, 200)) is None


def test_depth_png_in_millimetres():
    out = BytesIO()
    Image.fromarray(np.array([[1234, 0]], np.uint16)).save(out, 'PNG')
    depth = read_depth(out.getvalue())
    assert depth[0, 0] == pytest.approx(1.234) and math.isnan(depth[0, 1])


def test_boxes_of_one_thing_count_once():
    assert without_repeats([(0, 0, 100, 100), (3, 0, 100, 98), (80, 0, 200, 100)]) == [(0, 0, 100, 100), (80, 0, 200, 100)]


def seen(north, east, distance=8.0, size=.5, cut_off=False):
    return {'north': north, 'east': east, 'up': 1.0, 'size_m': size, 'top_m': 1.2, 'height_m': 1.2, 'recess_m': None, 'cut_off': cut_off, 'distance': distance}


def test_two_views_of_one_thing_are_merged_and_two_things_in_one_photo_are_not():
    s = Sightings()
    first, = s.add('ball', look(id='1'), [((0, 0, 9, 9), seen(8, 0), .5)])
    near, other = s.add('ball', look(id='2', east=8, north=8, heading=270), [((1, 1, 90, 90), seen(8.4, .2, distance=4), .9), ((5, 5, 9, 9), seen(8.3, .5), .8)])
    assert first.id == near.id == 1 and other.id == 2
    assert (near.photo, s.best(1)['box'], near.confidence) == ('2', (1, 1, 90, 90), .9)  # the closest view shows it best
    assert near.north == pytest.approx(8.27) and [round(v.bearing) for v in near.seen_from] == [180, 93]
    assert s.add('red ball', look(id='3'), [((0, 0, 9, 9), seen(8, 0), .5)])[0].id == 3
    assert [t.id for t in s.known('ball')] == [1, 2] and len(s.known()) == 3


def test_a_cut_off_view_does_not_move_a_thing_seen_whole():
    s = Sightings()
    s.add('van', look(), [((0, 0, 9, 9), seen(10, 0, size=5), .5)])
    thing, = s.add('van', look(id='2'), [((0, 0, 900, 700), seen(11, 1, distance=2, size=5, cut_off=True), .5)])
    assert (thing.id, thing.north, thing.photo, thing.cut_off) == (1, 10, '1', False)


def test_a_long_thing_is_in_the_middle_of_what_all_views_show_it_covers():
    s = Sightings()
    front = {**seen(9, 14, size=5), 'covers': [8, 10, 12, 16]}
    s.add('van', look(), [((0, 0, 9, 9), front, .5)])
    thing, = s.add('van', look(id='2'), [((0, 0, 9, 9), {**seen(9.6, 15, size=5), 'covers': [8.2, 11, 13.8, 17]}, .5)])
    assert (thing.id, thing.north, thing.east) == (1, 9.5, 14.5)


def test_something_hanging_free_is_half_its_depth_behind_its_front():
    depth = np.random.default_rng(1).uniform(4, 20, (H, W)).astype(np.float32)  # leaves all around, no flat surface
    box = box_at(0, 0, 1, .6, 8)
    fill(depth, box, 8)
    thing = measure(look(), depth, box)
    assert (thing['north'], thing['east'], thing['covers']) == (pytest.approx(8.3, abs=.02), pytest.approx(0, abs=.02), None)


def photo(brightness=120):
    out = BytesIO()
    Image.new('RGB', (W, H), (brightness,) * 3).save(out, 'JPEG')
    return out.getvalue()


def eyes(*sights, picture=None):
    depth = BytesIO()
    Image.fromarray(np.full((H, W), 8000, np.uint16)).save(depth, 'PNG')
    drone = FakeDroneService()
    drone.files = (picture or photo(), depth.getvalue())
    return Eyes(drone, FakeModel(sights=sights))


async def test_find_places_what_the_model_points_at_and_judge_looks_closer():
    e = eyes(Seen(answer={'objects': [{'bbox_2d': [450, 400, 550, 600]}, {'bbox_2d': [500, 500, 500, 500]}]}, likelihoods=[.9, .8]),
             Seen(answer={'reason': 'flat', 'answer': 'no'}), Seen(answer={'reason': 'lawn', 'answer': 'yes'}))
    door, = await e.find('open door')
    assert (door.north, door.east, door.recess_m, door.confidence) == (8, 0, 0, .9)
    assert e.known('open door') == [door] and e.known('car') == []
    assert (await e.judge('Is this door open?', door)).answer == 'no'
    assert 'not a hole' in e.model.asked[1][1]
    assert (await e.judge('Is there a lawn?', await e.look())).answer == 'yes'
    assert 'Measured' not in e.model.asked[2][1]


async def test_nothing_found_is_an_answer_and_darkness_is_not():
    assert await eyes(Seen(answer={'objects': []})).find('swimming pool') == []
    with pytest.raises(TooDark):
        await eyes(picture=photo(5)).find('swimming pool')


def test_a_wall_seen_from_the_side_is_no_recess_but_a_hole_in_it_is():
    depth = np.repeat((1 / (1 / 10 - (np.arange(W) - W / 2) / F / 12))[None], H, 0).astype(np.float32)  # nearer on the left
    depth[600:] = 6  # the ground before it
    box = (600, 400, 700, 596)
    assert abs(measure(look(), depth, box)['recess_m']) < .1
    fill(depth, box, 16)
    assert measure(look(), depth, box)['recess_m'] == pytest.approx(5.9, abs=.2)


def test_a_leaf_before_a_thing_does_not_move_it():
    depth = wall(20)
    box = box_at(0, 0, 1, 1, 6)
    fill(depth, box, 6)
    depth[box[1]:box[3], box[0]:box[2]:3] = 4.5  # a third of it hidden
    seen = measure(look(), depth, box)
    assert seen['north'] == pytest.approx(6, abs=.05) and seen['distance'] == 6


def tokens(*pairs):
    return [{'token': pair[0][0], 'top_logprobs': [{'token': t, 'logprob': math.log(p)} for t, p in pair]} for pair in pairs]


ONE_MORE = tokens([('{"', .99)], [('objects', 1)], [('":', 1)], [(' [{"', .6), (' []', .2)], [('bbox', 1)], [('}', 1)], [(', {"', .9), (']}', .1)], [('}]}', 1)])


def test_how_likely_each_object_is_comes_from_where_its_entry_begins():
    assert likelihoods(ONE_MORE) == [.75, .9]
    assert likelihoods(None) == []


async def test_the_model_answers_in_json_without_thinking(fake_ollama):
    asked = fake_ollama(lambda _: {'message': {'content': '{"objects": []}'}, 'logprobs': ONE_MORE[:3]})
    seen = await LocalModel('m').see(b'picture', 'Find it', BOXES)
    assert seen == Seen(answer={'objects': []})
    assert asked[0]['think'] is False and asked[0]['format'] == BOXES and asked[0]['options']['presence_penalty'] == 0
    fake_ollama(lambda _: {'message': {'content': '{"objects": [{"bb'}})
    with pytest.raises(RuntimeError, match='did not finish'):
        await LocalModel('m').see(b'picture', 'Find it', BOXES)


def test_a_car_cut_off_by_two_photos_is_one_car_but_two_small_balls_are_two():
    s = Sightings()
    s.add('car', look(id='1'), [((0, 0, 9, 9), seen(8, 0, size=2.2, cut_off=True), .5)])
    s.add('car', look(id='2'), [((0, 0, 9, 9), seen(8, 1.9, size=2.0, cut_off=True), .5)])  # the middles of its two ends, 1.9 m apart
    assert [t.id for t in s.known('car')] == [1]
    s.add('ball', look(id='3'), [((0, 0, 9, 9), seen(8, 0, size=.3), .5)])
    s.add('ball', look(id='4'), [((0, 0, 9, 9), seen(8, 1.2, size=.3), .5)])
    assert [t.id for t in s.known('ball')] == [2, 3]
    s.add('ball', look(id='5'), [((0, 0, 9, 9), seen(8, 0, size=.3, cut_off=True), .5)])  # a ball cut off is no larger for that
    assert len(s.known('ball')) == 2


def test_a_sliver_of_a_car_at_the_edge_joins_the_car_but_a_car_beside_it_does_not():
    s = Sightings()
    s.add('car', look(id='1'), [((0, 0, 9, 9), seen(8, 0, size=3.6), .5)])
    s.add('car', look(id='2'), [((0, 0, 9, 9), seen(8, 1.87, size=1.1, cut_off=True), .5)])  # measured in a flight: 1.87 m off
    assert [t.id for t in s.known('car')] == [1]
    s.add('car', look(id='3'), [((0, 0, 9, 9), seen(8, 2.7, size=1.5, cut_off=True), .5)])  # the next car, its middle 2.7 m away
    assert [t.id for t in s.known('car')] == [1, 2]
