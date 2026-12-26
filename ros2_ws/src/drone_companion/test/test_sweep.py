import math

import cv2
import numpy as np
import pytest

from drone_companion.sweep_plan import Candidates, footprint, lawnmower, path_length
from drone_companion.target_detection import crop_around, detect_colour, detect_standout, known_colours


def test_footprint_grows_with_height():
    assert footprint(6.0, 1.0) == pytest.approx(18.69, abs=0.01)
    assert footprint(12.0, 1.0) == pytest.approx(2 * footprint(6.0, 1.0))


def test_lawnmower_covers_the_area_and_alternates_direction():
    points = lawnmower(15, 35, -5, 25, lane_width=18.7, overlap=0.3)
    lanes = [points[i:i + 2] for i in range(0, len(points), 2)]
    assert len(lanes) == 3  # 30 m wide, 13 m between lanes
    assert [lane[0][1] for lane in lanes] == pytest.approx([0.0, 10.0, 20.0])
    assert lanes[0] == [(15, 0.0), (35, 0.0)] and lanes[1][0] == (35, 10.0)  # comes back


def test_lawnmower_lanes_overlap():
    for width in (12.0, 30.0, 47.0):
        points = lawnmower(0, 10, 0, width, lane_width=10.0, overlap=0.3)
        easts = sorted({p[1] for p in points})
        gaps = [b - a for a, b in zip(easts, easts[1:])]
        assert all(g <= 10.0 * 0.7 + 1e-9 for g in gaps)
        assert easts[0] <= 5.0 + 1e-9 and width - easts[-1] <= 5.0 + 1e-9  # edges are seen


def test_a_narrow_area_is_one_lane():
    assert lawnmower(0, 10, 0, 3, lane_width=10.0) == [(0, 1.5), (10, 1.5)]


def test_path_length():
    assert path_length([(3, 4)], start=(0, 0)) == pytest.approx(5.0)


def test_candidates_merge_by_place_and_keep_the_best_frame():
    c = Candidates(merge_radius=1.5, min_sightings=2)
    c.add(10.0, 5.0, 100, b'a')
    assert c.confirmed() == []                     # one sighting is not enough
    c.add(10.4, 5.2, 300, b'b')                    # same thing from another spot
    c.add(20.0, 5.0, 150, b'x'); c.add(20.1, 5.1, 120, b'y'); c.add(20.0, 5.0, 130, b'z')
    got = c.confirmed()
    assert len(got) == 2
    first = [g for g in got if g['id'] == 1][0]
    assert first['frame'] == b'b' and first['sightings'] == 2
    assert first['north'] == pytest.approx(10.2) and first['east'] == pytest.approx(5.1)
    assert got[0]['sightings'] == 3                # most sightings first


def picture(colour_bgr, box=(100, 100, 20, 12)):
    img = np.full((480, 640, 3), 150, np.uint8)
    x, y, w, h = box
    cv2.rectangle(img, (x, y), (x + w, y + h), colour_bgr, -1)
    return img


@pytest.mark.parametrize('name,bgr', [
    ('red', (0, 0, 220)), ('blue', (220, 30, 20)), ('green', (30, 200, 30)),
    ('yellow', (0, 230, 230)), ('orange', (0, 128, 255))])
def test_each_colour_is_found_and_the_others_are_not(name, bgr):
    img = picture(bgr)
    found = detect_colour(img, name)
    assert len(found) == 1 and found[0]['center'] == pytest.approx((110.0, 106.0), abs=2)
    for other in known_colours():
        if other != name:
            assert detect_colour(img, other) == [], f'{name} object seen as {other}'


def test_finds_every_blob_biggest_first_and_skips_specks():
    img = picture((0, 0, 220), (100, 100, 30, 20))
    cv2.rectangle(img, (300, 300), (312, 308), (0, 0, 220), -1)
    cv2.rectangle(img, (500, 50), (503, 52), (0, 0, 220), -1)
    areas = [b['area'] for b in detect_colour(img, 'red')]
    assert len(areas) == 2 and areas[0] > areas[1]


def test_unknown_colour_is_a_clear_error():
    with pytest.raises(ValueError, match='unknown colour'):
        detect_colour(picture((0, 0, 220)), 'purple')


def test_oblique_lane_is_wider_than_looking_down_and_capped():
    import math
    from drone_companion.sweep_plan import footprint, oblique_lane
    half = math.atan(320 / 205)
    assert oblique_lane(6, half, 35) > footprint(6, half)
    # a high drone does not make the lane grow without limit
    assert oblique_lane(40, half, 35) == oblique_lane(60, half, 35)
    assert abs(oblique_lane(40, half, 35) - 2 * 10 * math.tan(half)) < 1e-9


def lawn_picture(box=None, bgr=(240, 240, 240)):
    img = np.full((480, 640, 3), (45, 110, 60), np.uint8)
    if box:
        x, y, w, h = box
        cv2.rectangle(img, (x, y), (x + w, y + h), bgr, -1)
    return img


@pytest.mark.parametrize('bgr', [(240, 240, 240), (20, 20, 220), (180, 60, 30), (128, 128, 128)])
def test_standout_finds_things_of_any_colour_on_grass(bgr):
    found = detect_standout(lawn_picture((200, 150, 60, 30), bgr))
    assert len(found) == 1 and found[0]['center'] == pytest.approx((230, 165), abs=2)


def test_standout_ignores_plain_ground_and_shadows():
    assert detect_standout(lawn_picture()) == []
    assert detect_standout(lawn_picture((200, 150, 60, 30), (22, 55, 30))) == []


def test_standout_skips_things_cut_off_by_the_edge_or_outside_the_usable_part():
    assert detect_standout(lawn_picture((0, 150, 60, 30))) == []
    usable = np.zeros((480, 640), bool)
    usable[200:] = True
    assert detect_standout(lawn_picture((200, 185, 60, 40)), usable) == []
    assert detect_standout(lawn_picture((200, 50, 60, 40)), usable) == []
    assert len(detect_standout(lawn_picture((200, 300, 60, 40)), usable)) == 1


def test_crop_is_square_clean_and_inside_the_picture():
    for box in ((200, 150, 60, 30), (0, 0, 5, 5), (600, 440, 39, 39), (5, 5, 630, 470)):
        assert crop_around(lawn_picture(box), box).shape == (448, 448, 3)


def test_a_picture_is_only_made_when_it_is_kept():
    made = []
    c = Candidates()
    for quality in (5, 3, 9):
        c.add(1.0, 1.0, quality, lambda q=quality: made.append(q) or q)
    assert made == [5, 9] and c.confirmed()[0]['frame'] == 9
