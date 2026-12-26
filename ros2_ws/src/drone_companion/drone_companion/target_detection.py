"""Find things of a given colour in a camera frame. No ROS imports.

The target is a parameter, not code: a colour name, or an ArUco marker id. Add a colour by
adding a row to COLOURS. 'any' finds whatever stands out from the ground.
"""
import cv2
import numpy as np

# OpenCV hue runs 0-179 and red wraps around 0, so a colour is a list of (low, high) ranges.
# The saturation floor keeps grey, white ground and brown out of the coloured ranges.
COLOURS = {
    'red': [((0, 120, 50), (8, 255, 255)), ((172, 120, 50), (179, 255, 255))],
    'orange': [((9, 140, 80), (20, 255, 255))],
    'yellow': [((21, 120, 80), (34, 255, 255))],
    'green': [((40, 80, 40), (80, 255, 255))],
    'blue': [((100, 120, 40), (130, 255, 255))],
}


def known_colours():
    return sorted(COLOURS)


def _blobs(mask, min_area):
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    found = []
    for label in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label])
        if area >= min_area:
            found.append({'center': (float(centroids[label][0]), float(centroids[label][1])),
                          'box': (x, y, w, h), 'area': area})
    return sorted(found, key=lambda b: -b['area'])


def detect_colour(bgr, colour, min_area=40):
    """Every blob of this colour, biggest first: [{'center', 'box', 'area'}]."""
    if colour not in COLOURS:
        raise ValueError(f'unknown colour {colour!r}; known: {", ".join(known_colours())}')
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in COLOURS[colour]:
        mask = cv2.bitwise_or(mask, cv2.inRange(hsv, np.array(low), np.array(high)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return _blobs(mask, min_area)


def detect_standout(bgr, usable=None, min_area=60, min_colour=28.0, min_brighter=1.3):
    """Everything that does not look like the ground, biggest first, as detect_colour returns it.

    The ground is the median colour of the usable part of the picture, so it must fill most of
    it and be fairly even. A pixel stands out when its colour differs from the ground's, or when
    it is clearly brighter. A darker shade of the same colour is a shadow and is ignored, so
    dark grey things on grey ground are missed. Blobs cut off by the edge of the usable part
    are skipped: their middle is not known.
    """
    if usable is None:
        usable = np.ones(bgr.shape[:2], bool)
    if usable.sum() < 1000:
        return []
    small = cv2.GaussianBlur(bgr, (3, 3), 0).astype(np.float32)
    ground = np.median(small[usable][::7], axis=0)
    scale = small @ ground / max(float(ground @ ground), 1.0)
    colour = np.linalg.norm(small - scale[..., None] * ground, axis=2)
    mask = (((colour > min_colour) | (scale > min_brighter)) & usable).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    inner = np.zeros(usable.shape, np.uint8)
    inner[2:-2, 2:-2] = cv2.erode(usable.astype(np.uint8), np.ones((5, 5), np.uint8))[2:-2, 2:-2]
    whole = []
    for blob in _blobs(mask, min_area):
        x, y, w, h = blob['box']
        if inner[y:y + h, x:x + w][mask[y:y + h, x:x + w] > 0].all():
            whole.append(blob)
    return whole


def crop_around(bgr, box, margin=0.35, min_side=80, out_side=448):
    """A clean, enlarged square picture of one thing, for the vision model on the ground."""
    x, y, w, h = box
    side = int(max(w, h) * (1 + 2 * margin))
    side = min(max(side, min_side), *bgr.shape[:2])
    left = min(max(x + w // 2 - side // 2, 0), bgr.shape[1] - side)
    top = min(max(y + h // 2 - side // 2, 0), bgr.shape[0] - side)
    return cv2.resize(bgr[top:top + side, left:left + side], (out_side, out_side),
                      interpolation=cv2.INTER_CUBIC)
