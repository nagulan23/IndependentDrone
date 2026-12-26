"""Find things of a given colour in a camera frame. No ROS imports.

The target is a parameter, not code: a colour name, or an ArUco marker id. Add a colour by
adding a row to COLOURS.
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
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    found = []
    for label in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label])
        if area >= min_area:
            found.append({'center': (float(centroids[label][0]), float(centroids[label][1])),
                          'box': (x, y, w, h), 'area': area})
    return sorted(found, key=lambda b: -b['area'])
