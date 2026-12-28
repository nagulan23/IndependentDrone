"""Print the SDF of one realistic test object: lawn, van, person or house.

Usage: phase5_objects.py <name> <east> <north> [heading_degrees]
Built from boxes, cylinders and ellipsoids. The lidar sees the collision shape each part gets.
Each object faces +x before the heading is applied; the house's doors are on its +x side.
"""
import math
import sys

WHITE, BLACK, GLASS = '.95 .95 .95 1', '.04 .04 .04 1', '.08 .12 .16 1'


class Model:
    def __init__(self):
        self.parts = []

    def add(self, geometry, at, colour, turn=(0, 0, 0), collision=None):
        pose = ' '.join(f'{v:.4f}' for v in (*at, *(math.radians(a) for a in turn)))
        self.parts.append(
            f'<visual name="p{len(self.parts)}"><pose>{pose}</pose><geometry>{geometry}</geometry>'
            f'<material><ambient>{colour}</ambient><diffuse>{colour}</diffuse></material></visual>'
            f'<collision name="p{len(self.parts)}"><pose>{pose}</pose><geometry>{collision or geometry}</geometry></collision>')

    def box(self, size, at, colour, turn=(0, 0, 0)):
        self.add('<box><size>{} {} {}</size></box>'.format(*size), at, colour, turn)

    def cylinder(self, radius, length, at, colour, turn=(0, 0, 0)):
        self.add(f'<cylinder><radius>{radius}</radius><length>{length}</length></cylinder>', at, colour, turn)

    def ellipsoid(self, radii, at, colour, turn=(0, 0, 0)):
        # The lidar reads the far side of an ellipsoid on some rays, but not of a mesh.
        self.add('<ellipsoid><radii>{} {} {}</radii></ellipsoid>'.format(*radii), at, colour, turn,
                 '<mesh><uri>model://ball/meshes/ball.obj</uri><scale>{} {} {}</scale></mesh>'.format(*radii))


def lawn(m):
    m.add('<plane><normal>0 0 1</normal><size>120 120</size></plane>', (0, 0, .01), '.22 .42 .16 1')


def van(m):  # a panel van, 5.2 x 1.95 x 2.3 m
    m.box((3.7, 1.95, 1.75), (-.75, 0, 1.4), WHITE)              # cargo box
    m.box((1.5, 1.93, .75), (1.85, 0, .9), WHITE)                # bonnet and lower cab
    m.box((.75, 1.85, .95), (1.35, 0, 1.7), WHITE)               # cab roof
    m.box((.95, 1.7, .05), (1.98, 0, 1.68), GLASS, (0, 48, 0))   # windscreen
    for side in (1, -1):
        m.box((.75, .03, .55), (1.3, side * .955, 1.75), GLASS)      # cab door window
        m.box((.03, .02, 1.5), (.75, side * .985, 1.35), '.5 .5 .5 1')   # door seams
        m.box((.03, .02, 1.5), (-.6, side * .985, 1.35), '.5 .5 .5 1')
        m.box((.2, .14, .28), (1.75, side * 1.05, 1.45), BLACK)      # mirrors
        m.box((.04, .4, .2), (2.61, side * .7, 1.0), '1 1 .75 1')    # headlights
        m.box((.04, .18, .5), (-2.61, side * .85, 1.2), '.75 .03 .03 1')  # tail lights
        m.box((.03, .75, .5), (-2.61, side * .42, 1.8), GLASS)       # rear windows
        for x in (1.75, -1.75):
            m.cylinder(.36, .26, (x, side * .87, .36), BLACK, (90, 0, 0))
            m.cylinder(.2, .28, (x, side * .87, .36), '.6 .6 .6 1', (90, 0, 0))
    m.box((.04, 1.0, .22), (2.61, 0, 1.0), BLACK)                # grille
    m.box((.16, 1.95, .22), (2.6, 0, .55), '.2 .2 .2 1')         # bumpers
    m.box((.16, 1.95, .22), (-2.6, 0, .55), '.2 .2 .2 1')


def person(m):  # 1.75 m, blue shirt, dark trousers, arms slightly out
    skin, shirt, trousers = '.85 .62 .48 1', '.12 .25 .7 1', '.12 .12 .2 1'
    for side in (1, -1):
        m.cylinder(.075, .82, (0, side * .1, .46), trousers)
        m.box((.27, .1, .09), (.05, side * .1, .045), BLACK)
        m.cylinder(.05, .6, (0, side * .3, 1.14), shirt, (side * 14, 0, 0))
        m.ellipsoid((.05, .045, .08), (0, side * .38, .82), skin)
    m.ellipsoid((.13, .2, .17), (0, 0, .92), trousers)
    m.ellipsoid((.14, .22, .34), (0, 0, 1.2), shirt)
    m.cylinder(.055, .12, (0, 0, 1.5), skin)
    m.ellipsoid((.1, .085, .125), (.01, 0, 1.63), skin)
    m.ellipsoid((.105, .095, .1), (-.02, 0, 1.68), '.12 .07 .03 1')


def house(m):  # 8 m wide, 6 m deep; closed door at y = -2, open door at y = +2
    wall, frame, inside = '.85 .75 .58 1', '.97 .97 .97 1', '.03 .03 .03 1'
    m.box((5.8, 8, 2.8), (-.1, 0, 1.4), wall)
    m.box((5.0, 7.0, .02), (0, 0, 2.81), wall)
    for side in (1, -1):                                         # gable roof, ridge along y
        m.box((3.6, 8.6, .12), (side * 1.55, 0, 3.55), '.5 .16 .1 1', (0, side * 25, 0))
    m.box((.6, .6, 1.4), (-1.2, 2.6, 4.2), '.55 .25 .18 1')      # chimney
    front = 2.8
    for y in (-2, 2):                                            # door frames
        m.box((.1, .1, 2.15), (front + .05, y - .5, 1.075), frame)
        m.box((.1, .1, 2.15), (front + .05, y + .5, 1.075), frame)
        m.box((.1, 1.1, .1), (front + .05, y, 2.15), frame)
        m.box((.7, 1.3, .1), (front + .35, y, .05), '.55 .55 .55 1')  # step
    m.box((.06, .9, 2.0), (front + .03, -2, 1.1), '.4 .2 .08 1')     # closed door
    m.ellipsoid((.05, .05, .05), (front + .1, -1.65, 1.05), '.85 .7 .2 1')
    m.box((.02, .9, 2.0), (front + .02, 2, 1.1), inside)             # open doorway
    m.box((.9, .06, 2.0), (front + .5, 2.47, 1.1), '.4 .2 .08 1')    # its door, swung out
    m.box((.05, 1.3, 1.0), (front + .02, 0, 1.5), frame)             # window between them
    m.box((.06, 1.1, .8), (front + .03, 0, 1.5), GLASS)
    m.box((.07, .05, .8), (front + .03, 0, 1.5), frame)


BUILDERS = {'lawn': lawn, 'van': van, 'person': person, 'house': house}

if __name__ == '__main__':
    name, east, north = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    heading = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
    model = Model()
    BUILDERS[name](model)
    print(f'<sdf version="1.9"><model name="p5_{name}"><static>true</static>'
          f'<pose>{east} {north} 0 0 0 {math.radians(heading):.4f}</pose>'
          f'<link name="link">{"".join(model.parts)}</link></model></sdf>')
