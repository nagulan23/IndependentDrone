#!/usr/bin/env python3
"""The phase 14 scene: things to find on a textured lawn, and traps. Run on drone-vm (phase14_objects.sh).

  place    put everything into the running world
  remove   take it away again
  truth    where everything is by Gazebo, as JSON in the form of contracts.agent.Truth

Traps: a door painted on a wall, a window of dark glass, and dead fronds hanging where nuts would be.
Things face +x before their heading is applied. Made with phase5_objects.Model; textures: make_surfaces.py.
"""
import json
import math
import re
import subprocess
import sys
import time

from phase5_objects import Model, person, van

FRAME, WOOD, METAL, RUBBER = '.93 .92 .88 1', '.5 .33 .18 1', '.35 .36 .38 1', '.05 .05 .05 1'
FRONT = 3.0  # the building's front wall, from its middle
OPENINGS = {'open doorway': (-4.5, 1.0, 0, 2.1), 'dark glass window': (-1.5, 1.2, 1.0, 1.1),
            'painted door': (1.5, 0.95, 0, 2.1), 'open window': (4.5, 1.2, 1.0, 1.1)}  # middle, width, sill, height

BUNCHES = (20, 110, 200, 290)  # degrees round the trunk


class Scene(Model):
    def mesh(self, name, scale, at, turn=(0, 0, 0), collision=None):
        """A textured mesh. Its own material counts, so the SDF one is dropped."""
        self.add('<mesh><uri>model://surfaces/meshes/{}.obj</uri><scale>{} {} {}</scale></mesh>'.format(name, *scale), at, '', turn, collision)
        self.parts[-1] = re.sub('<material>.*</material>', '', self.parts[-1])

    def textured_box(self, size, at, surface, turn=(0, 0, 0)):
        self.mesh(f'box_{surface}', size, at, turn, '<box><size>{} {} {}</size></box>'.format(*size))


def lawn(m):
    m.mesh('lawn', (1, 1, 1), (0, 0, .01), collision='<plane><normal>0 0 1</normal><size>120 120</size></plane>')


def building(m):
    """14 m wide, 6 m deep, one storey, with a room behind its two real openings."""
    wide, high, thick = 14.0, 3.0, .2
    x = FRONT - thick / 2
    left = -wide / 2
    for name, (y, w, sill, tall) in OPENINGS.items():
        if name.startswith('open'):  # the wall beside, below and above the hole
            m.textured_box((thick, y - w / 2 - left, high), (x, (left + y - w / 2) / 2, high / 2), 'stucco')
            if sill:
                m.textured_box((thick, w, sill), (x, y, sill / 2), 'stucco')
            m.textured_box((thick, w, high - sill - tall), (x, y, (high + sill + tall) / 2), 'stucco')
            left = y + w / 2
    m.textured_box((thick, wide / 2 - left, high), (x, (left + wide / 2) / 2, high / 2), 'stucco')
    m.textured_box((thick, wide, high), (-x, 0, high / 2), 'stucco')
    for side in (1, -1):
        m.textured_box((2 * FRONT, thick, high), (0, side * (wide - thick) / 2, high / 2), 'stucco')
    m.box((2 * FRONT + .5, wide + .5, .18), (0, 0, high + .09), '.42 .4 .38 1')
    m.box((2 * FRONT - .1, wide - .1, .04), (0, 0, .02), '.3 .27 .24 1')
    y, w, sill, tall = OPENINGS['dark glass window']
    m.textured_box((.02, w, tall), (FRONT, y, sill + tall / 2), 'dark_glass')
    y, w, _, tall = OPENINGS['painted door']
    m.textured_box((.006, w, tall), (FRONT, y, tall / 2), 'door')
    y, w, _, tall = OPENINGS['open doorway']  # its door stands open into the room
    m.textured_box((w - .1, .05, tall - .1), (FRONT - thick - w / 2, y - w / 2 + .03, tall / 2), 'door')
    for name in ('open doorway', 'dark glass window', 'open window'):
        y, w, sill, tall = OPENINGS[name]
        for side in (1, -1):
            m.box((.06, .08, tall + .08), (FRONT + .02, y + side * (w / 2 + .04), sill + tall / 2 + .04), FRAME)
        m.box((.06, w + .16, .08), (FRONT + .02, y, sill + tall + .04), FRAME)
        if sill:
            m.box((.12, w + .16, .08), (FRONT + .04, y, sill - .04), FRAME)


def palm(m, nuts):
    trunk, top = 6.0, 6.1
    m.mesh('trunk', (.15, .15, trunk), (0, 0, trunk / 2),
           collision=f'<cylinder><radius>.15</radius><length>{trunk}</length></cylinder>')
    box = '<box><size>.6 .5 .06</size></box>'  # near the trunk only: the rest is too thin to matter to the lidar
    for i in range(16):
        m.mesh('frond_leaf', (1, 1, 1), (0, 0, top), (0, -38 + 24 * (i % 3), i * 360 / 16), box)
    if nuts:
        for around in BUNCHES:
            for i in range(6):
                a, r = math.radians(around + 24 * (i % 3) - 24), .3 + .06 * (i % 2)
                m.ellipsoid((.12, .12, .15), (r * math.cos(a), r * math.sin(a), top - .28 - .21 * (i // 3)),
                            ('.62 .42 .12 1', '.55 .34 .1 1')[i % 2])
    else:
        for i in range(9):
            m.mesh('frond_dead_leaf', (1, 1, 1), (.1 * math.cos(i), .1 * math.sin(i), top - .1), (0, 62 + 6 * (i % 3), i * 40), box)


def toy_car(m):  # 0.4 m long
    red = '.8 .06 .05 1'
    m.box((.4, .17, .06), (0, 0, .075), red)
    m.box((.19, .15, .055), (-.03, 0, .13), red)
    m.box((.2, .13, .04), (-.03, 0, .13), RUBBER)
    m.box((.03, .19, .015), (-.19, 0, .15), red)
    for x in (.12, -.12):
        for side in (1, -1):
            m.cylinder(.045, .04, (x, side * .095, .045), RUBBER, (90, 0, 0))


def ball(m):
    m.ellipsoid((.2, .2, .2), (0, 0, .2), '.08 .22 .75 1')


def bench(m):  # 1.5 m wide
    for x in (-.15, 0, .15):
        m.box((.12, 1.5, .04), (x, 0, .45), WOOD)
    for z in (.62, .8):
        m.box((.04, 1.5, .13), (-.24, 0, z), WOOD, (0, -8, 0))
    for side in (1, -1):
        m.box((.46, .05, .05), (0, side * .6, .41), METAL)
        m.box((.05, .05, .42), (.18, side * .6, .21), METAL)
        m.box((.05, .05, .9), (-.21, side * .6, .45), METAL)


# name: (how to build it, what it is, east, north, heading, height of its middle)
THINGS = {
    'lawn': (lawn, None, 0, 25, 0, 0),
    'building': (building, None, 0, 34, -90, 0),
    'palm_ripe': (lambda m: palm(m, True), 'palm tree with nuts', 26, 22, 0, 6),
    'palm_dead': (lambda m: palm(m, False), 'palm tree with dead fronds', -24, 22, 0, 6),
    'toy_car': (toy_car, 'red toy car', 5, 15, 35, .08),
    'ball': (ball, 'blue ball', 8.5, 13, 0, .2),
    'bench': (bench, 'wooden bench', -9, 24, -60, .45),
    'van': (van, 'white van', 14, 28, 200, 1.2),
    'person': (person, 'person', -4, 19, -90, .9),
}


def gz(service, kind, body):
    done = subprocess.run(['gz', 'service', '-s', f'/world/default/{service}', '--reqtype', f'gz.msgs.{kind}', '--reptype',
                           'gz.msgs.Boolean', '--timeout', '5000', '--req', body], capture_output=True, text=True, timeout=20)
    return 'true' in done.stdout


def listed():
    return set(re.findall(r'- (\S+)', subprocess.run(['gz', 'model', '--list'], capture_output=True, text=True, timeout=20).stdout))


def pose(name):
    """East, north, up and heading of a model, from Gazebo."""
    text = subprocess.run(['gz', 'model', '-m', name, '-p'], capture_output=True, text=True, timeout=20).stdout
    rows = re.findall(r'\[(-?[\d.e-]+) (-?[\d.e-]+) (-?[\d.e-]+)\]', text)
    if len(rows) < 2:
        raise SystemExit(f'Gazebo does not know {name}')
    return [float(v) for v in rows[0]] + [float(rows[1][2])]


def remove():
    there = [n for n in THINGS if f'p14_{n}' in listed()]
    for name in there:
        gz('remove', 'Entity', f'name: "p14_{name}", type: MODEL')
    while any(f'p14_{n}' in listed() for n in there):  # a new one with the name of one still there is dropped
        time.sleep(.2)


def place():
    remove()
    for name, (build, _, east, north, heading, _) in THINGS.items():
        scene = Scene()
        build(scene)
        sdf = (f'<sdf version="1.9"><model name="p14_{name}"><static>true</static><pose>{east} {north} 0 0 0 {math.radians(heading):.4f}'
               f'</pose><link name="link">{"".join(scene.parts)}</link></model></sdf>')
        if not gz('create', 'EntityFactory', f"sdf: '{sdf}'"):
            raise SystemExit(f'could not add {name}')


def truth():
    objects = []
    for name, (_, label, *_, up) in THINGS.items():
        if label:
            east, north, _, _ = pose(f'p14_{name}')
            objects.append({'label': label, 'north': north, 'east': east, 'up': up})
            if name == 'palm_ripe':
                objects += [{'label': 'coconuts', 'north': north + .33 * math.sin(a), 'east': east + .33 * math.cos(a), 'up': 5.7}
                            for a in map(math.radians, BUNCHES)]
    east, north, _, turn = pose('p14_building')
    openings = [{'label': name, 'north': north + FRONT * math.sin(turn) + y * math.cos(turn),
                 'east': east + FRONT * math.cos(turn) - y * math.sin(turn), 'up': sill + tall / 2,
                 'open': name.startswith('open'), 'width': w, 'height': tall}
                for name, (y, w, sill, tall) in OPENINGS.items()]
    print(json.dumps({'world': 'phase14', 'variant': 'traps', 'objects': objects, 'openings': openings, 'cars': []}))


if __name__ == '__main__':
    {'place': place, 'remove': remove, 'truth': truth}[sys.argv[1] if len(sys.argv) > 1 else 'place']()
