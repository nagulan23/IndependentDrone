"""Draw the textures and meshes of the phase 14 scene into simulation/models/surfaces.

Run on the Mac after a change here, and commit what it writes: uv run python simulation/make_surfaces.py
"""
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent / 'models/surfaces'
SIZE = 512
rng = np.random.default_rng(14)


def noise(size, blur):
    """Smooth noise from -1 to 1 that repeats without a seam."""
    field = np.fft.fft2(rng.normal(size=(size, size)))
    f = np.fft.fftfreq(size)
    field *= np.exp(-2 * (math.pi * blur) ** 2 * (f[:, None] ** 2 + f[None] ** 2))
    out = np.real(np.fft.ifft2(field))
    return out / np.abs(out).max()


def save(name, rgb):
    Image.fromarray(np.uint8(np.clip(rgb, 0, 255))).save(OUT / 'textures' / f'{name}.jpg', quality=88)


def tint(colour, *layers):
    return np.array(colour, float)[None, None] * (1 + sum(layers))[..., None]


def grass():
    picture = Image.fromarray(np.uint8(np.clip(tint((62, 98, 38), .25 * noise(SIZE, 40), .2 * noise(SIZE, 6)), 0, 255)))
    draw = ImageDraw.Draw(picture)
    for _ in range(9000):
        x, y, a, long = rng.uniform(0, SIZE), rng.uniform(0, SIZE), rng.uniform(0, math.tau), rng.uniform(4, 13)
        shade = rng.uniform(.6, 1.45)
        colour = tuple(int(c * shade) for c in ((74, 112, 42) if rng.random() < .85 else (128, 122, 66)))
        for dx in (-SIZE, 0, SIZE):  # a blade over the edge comes back on the other side
            for dy in (-SIZE, 0, SIZE):
                draw.line((x + dx, y + dy, x + dx + long * math.cos(a), y + dy + long * math.sin(a)), colour)
    save('grass', np.asarray(picture))


def stucco():
    save('stucco', tint((205, 188, 156), .07 * noise(SIZE, 50), .06 * noise(SIZE, 3), .05 * noise(SIZE, 1)))


def wood_door():
    """A brown panelled door with its frame, handle and shadows: the picture of a door, for a flat wall."""
    grain = .10 * np.repeat(noise(SIZE, 1)[:1], SIZE, 0) + .06 * noise(SIZE, 5)
    picture = Image.fromarray(np.uint8(np.clip(tint((112, 66, 34), grain), 0, 255)))
    draw = ImageDraw.Draw(picture)
    for x in (70, 280):
        for y, high in ((50, 180), (270, 190)):
            draw.rectangle((x, y, x + 160, y + high), outline=(58, 32, 15), width=7)
            draw.line((x + 7, y + high - 5, x + 155, y + high - 5, x + 155, y + 7), (160, 104, 62), 4)
    draw.rectangle((0, 0, SIZE - 1, SIZE - 1), outline=(236, 232, 222), width=22)
    draw.rectangle((22, 22, SIZE - 23, SIZE - 23), outline=(48, 28, 14), width=5)
    draw.ellipse((440, 250, 468, 266), fill=(206, 178, 84))
    save('door', np.asarray(picture.filter(ImageFilter.GaussianBlur(.8))))


def dark_glass():
    """A window pane nobody can see through: dark, with the sky and trees faintly on it."""
    down = np.linspace(0, 1, SIZE)[:, None]
    skyline = .62 + .07 * noise(SIZE, 30)[:1]
    light = np.where(down < skyline, 1.9 - 1.1 * down, .55)
    streak = np.exp(-((np.arange(SIZE)[None] - 330 + 190 * down) / 34) ** 2)
    save('dark_glass', np.array((20., 27., 33.))[None, None] * (light + .9 * streak + .1 * noise(SIZE, 20))[..., None])


def bark():
    rings = .16 * np.sin(np.linspace(0, 2 * math.pi * 14, SIZE))[:, None] + .13 * noise(SIZE, 4) + .08 * noise(SIZE, 1)
    save('bark', tint((128, 108, 84), rings))


def leaves(name, colour):
    streaks = np.repeat(noise(SIZE, 2)[:1], SIZE, 0)
    save(name, tint(colour, .16 * streaks, .2 * noise(SIZE, 12)))


class Mesh:
    """An OBJ with one texture. The texture must come with the mesh: Gazebo draws one that is named in an SDF
    <material> as if it were see-through, so what is behind shows in front."""

    def __init__(self, surface):
        self.surface = surface
        self.lines, self.corners = [f'mtllib {surface}.mtl', f'usemtl {surface}'], 0

    def quad(self, points, uv=((0, 0), (1, 0), (1, 1), (0, 1)), both=False):
        a, b, d = (np.array(points[i], float) for i in (0, 1, 3))
        normal = np.cross(b - a, d - a)
        normal /= np.linalg.norm(normal)
        for order, n in (((0, 1, 2, 3), normal), ((3, 2, 1, 0), -normal))[:2 if both else 1]:
            for i in order:
                self.lines += ['v %.4f %.4f %.4f' % tuple(points[i]), 'vt %.3f %.3f' % uv[i], 'vn %.3f %.3f %.3f' % tuple(n)]
            k = self.corners
            self.lines += ['f ' + ' '.join(f'{j}/{j}/{j}' for j in tri) for tri in ((k + 1, k + 2, k + 3), (k + 1, k + 3, k + 4))]
            self.corners += 4

    def save(self, name):
        (OUT / 'meshes' / f'{name}.obj').write_text('\n'.join(self.lines) + '\n')
        (OUT / 'meshes' / f'{self.surface}.mtl').write_text(
            f'newmtl {self.surface}\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nmap_Kd ../textures/{self.surface}.jpg\n')


def box(surface):
    """A cube of 1 m to be scaled, the whole texture upright on each side."""
    mesh, h = Mesh(surface), .5
    for a in range(4):
        c, s = round(math.cos(a * math.pi / 2)), round(math.sin(a * math.pi / 2))
        mesh.quad([(h * c - y * s, h * s + y * c, z) for y, z in ((-h, -h), (h, -h), (h, h), (-h, h))])
    for z in (h, -h):
        mesh.quad([(x * (1 if z > 0 else -1), y, z) for x, y in ((-h, -h), (h, -h), (h, h), (-h, h))])
    mesh.save(f'box_{surface}')


def trunk():
    """A cylinder of radius 1 and height 1 to be scaled, without ends."""
    mesh = Mesh('bark')
    ring = [(math.cos(a), math.sin(a)) for a in np.linspace(0, math.tau, 17)]
    for i, (p, q) in enumerate(zip(ring, ring[1:])):
        u, v = i / 16, (i + 1) / 16
        mesh.quad(((*p, -.5), (*q, -.5), (*q, .5), (*p, .5)), ((u, 0), (v, 0), (v, 1), (u, 1)))
    mesh.save('trunk')


def frond(surface):
    """A palm frond 2.6 m long from the origin towards +x, bending down, with a leaflet every 8 cm on both sides."""
    mesh = Mesh(surface)
    steps = np.linspace(0, 1, 33)
    rib = [np.array((2.35 * t, 0, .55 * t - 1.35 * t * t)) for t in steps]
    for p, q in zip(rib, rib[1:]):
        w = np.array((0, .022, 0))
        mesh.quad((p - w, q - w, q + w, p + w), both=True)
    for i in range(3, 33):
        t, p = steps[i], rib[i]
        long = .62 * math.sin(math.pi * (.12 + .84 * t)) + .08
        for side in (1, -1):
            tip = p + np.array((.45 * long, side * .8 * long, -.38 * long))
            half = np.array((.028, 0, 0))
            mesh.quad((p - half, tip - half * .3, tip + half * .3, p + half), both=True)
    mesh.save(f'frond_{surface}')


def lawn():
    mesh = Mesh('grass')
    mesh.quad(((-60, -60, 0), (60, -60, 0), (60, 60, 0), (-60, 60, 0)), ((0, 0), (48, 0), (48, 48), (0, 48)))
    mesh.save('lawn')


if __name__ == '__main__':
    for make in (grass, stucco, wood_door, dark_glass, bark, lawn, trunk):
        make()
    for name in ('stucco', 'door', 'dark_glass'):
        box(name)
    for name in ('leaf', 'dead_leaf'):
        frond(name)
    leaves('leaf', (66, 108, 40))
    leaves('dead_leaf', (134, 100, 58))
