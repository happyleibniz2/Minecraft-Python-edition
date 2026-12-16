# Must run before settings imports pyglet.font (which imports pyglet.gl):
# pyglet 2.x creates a hidden 1x1 shadow window and a second GL context
# otherwise, and the game must own exactly one window/context.
import pyglet
pyglet.options['shadow_window'] = False

import os
import time
from random import randint

from OpenGL.GL import *
from settings import *
from game.texture_utils import get_mipmapped_texture
from game.resourcepacks import load_image, texture_source

def load_textures(self):
    print("Loading textures...")
    t = self.texture
    dirs = ['textures']
    # colormaps are sampled on the CPU and share names with real blocks
    # (grass.png), so they must never enter the block texture tables
    excluded_dirs = {'textures/colormap'}
    while dirs:
        d = dirs.pop(0)
        if d.replace('\\', '/') in excluded_dirs:
            continue
        textures = os.listdir(d)
        for file in textures:
            if os.path.isdir(d + '/' + file):
                dirs += [d + '/' + file]
            else:
                if not file.lower().endswith(".png"):
                    continue
                if d == "textures" and file in ("water_still.png", "water_flow.png"):
                    continue

                image = load_image(texture_source(d + '/' + file))
                if image.width == 1024 and image.height == 1024 or image.width == 512 and image.height == 512 or image.width == 256 and image.height == 256 or image.width == 128 and image.height == 128:
                    texture = image.get_texture()
                elif image.width == 8 and image.height == 8 or image.width == 16 and image.height == 16 or image.width == 32 and image.height == 32 or image.width == 64 and image.height == 64:
                    texture = get_mipmapped_texture(image)
                else:
                    texture = image.get_texture()

                n = file.split('.')[0]
                self.texture_dir[n] = d
                self.texture[n] = pyglet.graphics.TextureGroup(texture)
                glBindTexture(texture.target, texture.id)
                glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)

                print("Successful loaded", n, "texture!")
    done = []
    items = sorted(self.texture_dir.items(), key=lambda i: i[0])
    for n1, d in items:
        n = n1.split(' ')[0]
        if n in done:
            continue
        done += [n]
        if d.startswith('textures/blocks'):
            if d == 'textures/blocks':
                self.inventory_textures[n] = load_image(texture_source(f"{d}/{n}.png"))
                self.block[n] = t[n], t[n], t[n], t[n], t[n], t[n]
            elif d == 'textures/blocks/tbs':
                self.inventory_textures[n] = load_image(texture_source(f"{d}/{n} s.png"))
                self.block[n] = t[n + ' s'], t[n + ' s'], t[n + ' b'], t[n + ' t'], t[n + ' s'], t[n + ' s']
            elif d == 'textures/blocks/ts':
                self.inventory_textures[n] = load_image(texture_source(f"{d}/{n} s.png"))
                self.block[n] = t[n + ' s'], t[n + ' s'], t[n + ' t'], t[n + ' t'], t[n + ' s'], t[n + ' s']
        elif d == 'textures/items':
            self.inventory_textures[n] = load_image(texture_source(f"{d}/{n}.png"))
        if n in self.inventory_textures:
            self.inventory_textures[n].width = 22
            self.inventory_textures[n].height = 22

    from game.blocks.Water import configure_water_textures
    configure_water_textures(self)
    configure_grass_textures(self)
    configure_plant_textures(self)

    from game.entity.SpawnEggs import configure_spawn_eggs
    configure_spawn_eggs(self)

    from game.world.DayNightCycle import configure_celestial_textures
    configure_celestial_textures(self)


def configure_grass_textures(self):
    """Wire up the Minecraft 1.20.1 three-texture grass block.

    ``grass_block_top`` is grayscale and biome-tinted, ``grass_block_side`` is
    plain dirt, and ``grass_block_side_overlay`` is a grayscale cut-out drawn
    over the sides and tinted with the same biome colour.
    """
    required = ("grass_block_top", "grass_block_side", "grass_block_side_overlay")
    if not all(name in self.texture for name in required):
        return

    top = self.texture["grass_block_top"]
    side = self.texture["grass_block_side"]
    bottom = self.texture.get("dirt", side)

    # order: left, right, bottom, top, back, front
    self.block["grass"] = (side, side, bottom, top, side, side)
    self.grass_side_overlay = self.texture["grass_block_side_overlay"]

    path = os.path.join("textures", "blocks", "grass", "grass_block_side.png")
    if os.path.isfile(path):
        image = load_image(texture_source(path))
        image.width = 22
        image.height = 22
        self.inventory_textures["grass"] = image


def configure_plant_textures(self):
    """Register crossed short grass and preserve binary leaf cutouts."""
    tall_grass = self.texture.get("tall_grass")
    if tall_grass is not None:
        self.block["tall_grass"] = (tall_grass,) * 6
        image = pyglet.image.load(os.path.join("textures", "tall_grass.png"))
        image.width = 22
        image.height = 22
        self.inventory_textures["tall_grass"] = image

    for name in ("leaves_oak", "leaves_taiga", "tall_grass", "glass"):
        group = self.texture.get(name)
        if group is None:
            continue
        texture = group.texture
        glBindTexture(texture.target, texture.id)
        glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)


def translateSeed(seed):
    res = ""
    if seed == "":
        seed = str(randint(998, 43433))
    for i in seed:
        res += str(ord(i))
    while len(res) < 10:
        res += res[:-1]
    return int(res[0:10])


def cube_vertices(pos, n=0.5):
    x, y, z = pos
    x0, x1 = x - n, x + n
    y0, y1 = y - n, y + n
    z0, z1 = z - n, z + n
    return (
        (x0, y0, z0, x0, y0, z1, x0, y1, z1, x0, y1, z0),
        (x1, y0, z1, x1, y0, z0, x1, y1, z0, x1, y1, z1),
        (x0, y0, z0, x1, y0, z0, x1, y0, z1, x0, y0, z1),
        (x0, y1, z1, x1, y1, z1, x1, y1, z0, x0, y1, z0),
        (x1, y0, z0, x0, y0, z0, x0, y1, z0, x1, y1, z0),
        (x0, y0, z1, x1, y0, z1, x1, y1, z1, x0, y1, z1),
    )


def flatten(lst): return sum(map(list, lst), [])


def roundPos(pos):
    x, y, z = pos
    return round(x), round(y), round(z)


def getSum(s):
    res = 0
    for i in s:
        res += int(i)

    return res


def adjacent(x, y, z):
    for p in ((x - 1, y, z), (x + 1, y, z), (x, y - 1, z), (x, y + 1, z), (x, y, z - 1), (x, y, z + 1)): yield p


def _sync_info_label(target, text, size, x, y, anchor_x, anchor_y):
    """Apply layout-affecting properties only when they changed.

    pyglet 2.x reruns the DWrite layout whenever ``text`` is assigned, even
    for an identical string.  Menu labels are redrawn every frame, so
    unconditional assignment made the first frame take seconds and kept
    later frames needlessly expensive.
    """
    if target.text != text:
        target.text = text
    if target.font_size != size:
        target.font_size = size
    if target.x != x:
        target.x = x
    if target.y != y:
        target.y = y
    if target.anchor_x != anchor_x:
        target.anchor_x = anchor_x
    if target.anchor_y != anchor_y:
        target.anchor_y = anchor_y


def drawInfoLabel(gl, text, xx=0, yy=0, style=None, size=15, anchor_x='left',
                  anchor_y='baseline', opacity=1, rotate=0, label_color=None,
                  shadow_color=None, scale=0, shadow=True):
    """Queue legacy-positioned text through the native pyglet GUI batch.

    ``xx``/``yy`` retain the original screen coordinates.  New widgets call
    ``gl.gui.renderer.text`` directly and do not need this compatibility
    helper.  Rotation is intentionally limited to image sprites in pyglet 2.x.
    """
    renderer = gl.gui.renderer
    for index, line in enumerate(str(text).split("\n")):
        x = xx if xx else 0
        y = (yy if yy else gl.HEIGHT - 21) - index * 21
        renderer.text(
            line, x, y, size=size, color=label_color,
            shadow_color=shadow_color, anchor_x=anchor_x, anchor_y=anchor_y,
            opacity=opacity, shadow=shadow, scale=scale or 1.0,
        )


def getElpsTime():
    return time.perf_counter_ns() * 1000 / 1000000000


def checkHover(ox, oy, ow, oh, mx, my):
    if ox < mx < ox + ow and oy < my < oy + oh:
        return True
    return False
