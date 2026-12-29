#!/usr/bin/env python3
"""Gazebo's truth for the phase 17 check. Run on drone-vm (phase17_truth.sh).

  record                      write the drone's true place ten times a second, until stopped
  place [mission] | remove    a wall and a roof on posts, beside what phase 14 placed; for `mission` a wall across the way
                              to the toy car, and a second toy car
  here                        how many places are written, and the last one: north, east, up
  nearest <from> [without]    how close the drone came to anything since then: metres, to what, and where it was
  move <name> <north> <east>  put a thing of the phase 14 scene somewhere else

The distance is from the drone's middle to the surfaces of everything placed, thin leaves included, as they were built
and where Gazebo says they are now.
"""
import math
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET

import numpy as np

import phase14_objects as scene

TRACK = Path('/tmp/phase17_track')
MESHES = Path(__file__).parent / 'models'
APART_M = .15  # between the points that stand for a surface: at 2 m the distance is right within 3 mm


def wall(m):  # between the start and the tree; the way leads over it or round it
    m.box((.3, 9, 7), (0, 0, 3.5), '.7 .6 .5 1')


def roof(m):  # the lidar and the camera do not see through it, and nobody is told of it
    m.box((10.4, 10.4, .2), (0, 0, 8), '.5 .4 .3 1')
    for n in (5, -5):
        for e in (5, -5):
            m.box((.2, .2, 8), (n, e, 4), '.4 .4 .4 1')


# as in phase14_objects.THINGS
FLIGHT = {'wall': (wall, 'wall', 11, 0, 0, 0), 'roof': (roof, 'roof', -30, 4, 0, 0)}
MISSION = {'cross_wall': (wall, 'wall', 5, 6, 90, 0), 'toy_car_2': (scene.toy_car, 'red toy car', 2.5, 17.5, -20, .08)}
OWN = {**FLIGHT, **MISSION}


def grid(size):
    """Points on the surface of a box."""
    out = []
    for axis in range(3):
        a, b = (np.linspace(-size[i] / 2, size[i] / 2, max(2, math.ceil(size[i] / APART_M) + 1)) for i in range(3) if i != axis)
        a, b = (v.ravel() for v in np.meshgrid(a, b))
        for side in (1, -1):
            out.append(np.insert(np.stack([a, b], 1), axis, side * size[axis] / 2, axis=1))
    return np.concatenate(out)


def round_points(rx, ry, high=None, rz=None):
    turns = np.linspace(0, 2 * math.pi, max(12, math.ceil(2 * math.pi * max(rx, ry) / APART_M)), endpoint=False)
    if rz is None:
        heights = np.linspace(-high / 2, high / 2, max(2, math.ceil(high / APART_M) + 1))
        t, h = (v.ravel() for v in np.meshgrid(turns, heights))
        return np.stack([rx * np.cos(t), ry * np.sin(t), h], 1)
    t, p = (v.ravel() for v in np.meshgrid(turns, np.linspace(-math.pi / 2, math.pi / 2, max(8, math.ceil(math.pi * rz / APART_M)))))
    return np.stack([rx * np.cos(t) * np.cos(p), ry * np.sin(t) * np.cos(p), rz * np.sin(p)], 1)


def turned(roll, pitch, yaw):
    (cr, sr), (cp, sp), (cy, sy) = ((math.cos(a), math.sin(a)) for a in (roll, pitch, yaw))
    return np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]]) @ np.array(
        [[1, 0, 0], [0, cr, -sr], [0, sr, cr]])


def surface(part):
    """Points on one visual or collision shape, in its model's frame."""
    def numbers(path):
        return [float(v) for v in part.findtext(path).split()]
    shape = part.find('geometry')[0]
    if shape.tag == 'plane':
        return np.empty((0, 3))
    if shape.tag == 'box':
        points = grid(numbers('geometry/box/size'))
    elif shape.tag == 'cylinder':
        radius = numbers('geometry/cylinder/radius')[0]
        points = round_points(radius, radius, numbers('geometry/cylinder/length')[0])
    elif shape.tag == 'ellipsoid':
        x, y, z = numbers('geometry/ellipsoid/radii')
        points = round_points(x, y, rz=z)
    else:
        name = shape.findtext('uri').replace('model://', '')
        if 'lawn' in name:
            return np.empty((0, 3))
        rows = [line.split()[1:4] for line in (MESHES / name).read_text().splitlines() if line.startswith('v ')]
        points = np.array(rows, float) * numbers('geometry/mesh/scale')
    x, y, z, *turn = numbers('pose')
    return points @ turned(*turn).T + (x, y, z)


def obstacles(without=()):
    there, out = scene.listed(), {}
    for name, (build, *_) in {**scene.THINGS, **OWN}.items():
        if f'p14_{name}' in there and name not in without:
            m = scene.Scene()
            build(m)
            east, north, up, turn = scene.pose(f'p14_{name}')
            points = np.concatenate([surface(p) for p in ET.fromstring(f'<all>{"".join(m.parts)}</all>')]) @ turned(0, 0, turn).T
            if len(points):
                out[name] = (points + (east, north, up))[:, [1, 0, 2]]
    if 'tree' in there:  # phase4_tree.sh, 6 m high
        east, north, _, _ = scene.pose('tree')
        out['tree'] = np.concatenate([round_points(.15, .15, 2.3) + (0, 0, 1.15), round_points(1.3, 1.3, rz=2) + (0, 0, 4)]) + (north, east, 0)
    return out


def track():
    return np.array([[float(v) for v in row.split()] for row in TRACK.read_text().splitlines()[:-1]])


def record():
    from gz.msgs10.pose_v_pb2 import Pose_V
    from gz.transport13 import Node
    last = [0.0]
    with TRACK.open('w', buffering=1) as out:
        def on_poses(msg):
            for pose in msg.pose:
                if pose.name == 'x500_companion_0' and time.monotonic() - last[0] >= .1:
                    last[0] = time.monotonic()
                    p = pose.position
                    out.write(f'{p.y:.3f} {p.x:.3f} {p.z:.3f}\n')
        node = Node()
        if not node.subscribe(Pose_V, '/world/default/dynamic_pose/info', on_poses):
            raise SystemExit('no positions from Gazebo')
        time.sleep(3600)


def nearest(since, without):
    path, best = track()[since:], (math.inf, 'anything', (0, 0, 0))
    path = path[path[:, 2] > 1]  # not on the ground
    for name, points in obstacles(without).items():
        for some in np.array_split(points, max(1, len(points) // 2000)):
            to_box = np.linalg.norm(np.maximum(0, np.maximum(some.min(axis=0) - path, path - some.max(axis=0))), axis=1)
            close = path[to_box < best[0]]  # the others cannot be nearer than what was found already
            if len(close):
                away = np.linalg.norm(close[:, None] - some[None], axis=2).min(axis=1)
                if away.min() < best[0]:
                    best = float(away.min()), name, tuple(close[away.argmin()])
    print(f'{best[0]:.2f} {best[1]} {best[2][0]:.1f} {best[2][1]:.1f} {best[2][2]:.1f} {len(path)}')


def place(things):
    for name, (build, _, east, north, heading, _) in things.items():
        m = scene.Scene()
        build(m)
        sdf = (f'<sdf version="1.9"><model name="p14_{name}"><static>true</static><pose>{east} {north} 0 0 0 {math.radians(heading):.4f}'
               f'</pose><link name="link">{"".join(m.parts)}</link></model></sdf>')
        if not scene.gz('create', 'EntityFactory', f"sdf: '{sdf}'"):
            raise SystemExit(f'could not add {name}')


def remove(names):
    names = [n for n in names if f'p14_{n}' in scene.listed()]
    for name in names:
        scene.gz('remove', 'Entity', f'name: "p14_{name}", type: MODEL')
    while any(f'p14_{n}' in scene.listed() for n in names):
        time.sleep(.2)
    if names:
        time.sleep(1)  # the lidar goes on seeing the old one when a new one of the same name follows at once


def move(name, north, east):
    build, label, _, _, heading, up = scene.THINGS[name]
    remove([name])
    place({name: (build, label, east, north, heading, up)})


if __name__ == '__main__':
    what, *given = sys.argv[1:] or ['here']
    if what == 'record':
        record()
    elif what == 'place':
        remove(OWN)
        place(MISSION if 'mission' in given else FLIGHT)
    elif what == 'remove':
        remove(OWN)
    elif what == 'here':
        so_far = track()
        print(len(so_far), *so_far[-1])
    elif what == 'nearest':
        nearest(int(given[0]), given[1:])
    elif what == 'move':
        move(given[0], float(given[1]), float(given[2]))
