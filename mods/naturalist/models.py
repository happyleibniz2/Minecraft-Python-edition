"""Small procedural box renderer used only outside strict headless mode.

Original Naturalist textures are optional decoration on the boxes.  Their UV
layouts are not claimed to be Java-model compatible: each available source
image is mapped over the procedural faces, while untextured species use the
species palette.  No images are opened by this module.
"""

import math
from functools import lru_cache

from OpenGL.GL import (
    GL_COMPILE, GL_QUADS, GL_TEXTURE_2D, glBegin, glBindTexture, glCallList,
    glColor3f, glDisable, glEnable, glEnd, glEndList, glGenLists, glNewList,
    glPopMatrix, glPushMatrix, glRotatef, glScalef, glTexCoord2f,
    glTranslatef, glVertex3f,
)

from mods.naturalist.runtime import strict_headless


# unit cube faces, counter-clockwise enough for the engine's default two-sided
# fixed-function entity rendering; each tuple contains four vertex indices.
_FACES = (
    ((0, 1, 2, 3), 0.78),
    ((4, 7, 6, 5), 0.92),
    ((0, 4, 5, 1), 0.82),
    ((3, 2, 6, 7), 0.88),
    ((1, 5, 6, 2), 0.72),
    ((7, 4, 0, 3), 1.00),
)


def _rgb(value):
    return ((value >> 16 & 255) / 255.0,
            (value >> 8 & 255) / 255.0,
            (value & 255) / 255.0)


def _mix(color, other, amount):
    return tuple(a * (1.0 - amount) + b * amount for a, b in zip(color, other))


_DISPLAY_LISTS = {}
_DISPLAY_LIST_LIMIT = 2048


def _box_geometry(center, size, color, textured):
    cx, cy, cz = center
    sx, sy, sz = (component * 0.5 for component in size)
    vertices = (
        (cx - sx, cy - sy, cz - sz), (cx + sx, cy - sy, cz - sz),
        (cx + sx, cy + sy, cz - sz), (cx - sx, cy + sy, cz - sz),
        (cx - sx, cy - sy, cz + sz), (cx + sx, cy - sy, cz + sz),
        (cx + sx, cy + sy, cz + sz), (cx - sx, cy + sy, cz + sz),
    )
    for indices, shade in _FACES:
        shaded = color if textured else tuple(min(1.0, channel * shade) for channel in color)
        glColor3f(*shaded)
        glBegin(GL_QUADS)
        coords = ((0, 0), (1, 0), (1, 1), (0, 1))
        for index, uv in zip(indices, coords):
            if textured:
                glTexCoord2f(*uv)
            glVertex3f(*vertices[index])
        glEnd()


def _box(center, size, color, textured, cache=False):
    # Static grounded parts dominate wildlife draw cost. Share their compiled
    # geometry across entities, but never cache continuously deforming wings or
    # swimming pulses (which would create unbounded display-list keys).
    key = (center, size, color, textured) if cache else None
    display_list = _DISPLAY_LISTS.get(key) if cache else None
    if cache and display_list is None and len(_DISPLAY_LISTS) < _DISPLAY_LIST_LIMIT:
        display_list = glGenLists(1)
        glNewList(display_list, GL_COMPILE)
        _box_geometry(center, size, color, textured)
        glEndList()
        _DISPLAY_LISTS[key] = display_list
    if display_list is not None:
        glCallList(display_list)
        return
    _box_geometry(center, size, color, textured)


def _leg(parts, x, y, z, width, height, depth):
    parts.append(((x, y, z), (width, height, depth), 1))


@lru_cache(maxsize=128)
def _ground_parts(definition):
    # SpeciesDef is immutable; callers only iterate this shared static part list.
    w, h = definition.width, definition.height
    model = definition.model
    parts = []
    if model in ("insect", "scorpion"):
        parts.extend([
            ((0, h * 0.52, h * 0.10), (w * 0.72, h * 0.55, w * 0.72), 0),
            ((0, h * 0.52, -w * 0.37), (w * 0.55, h * 0.48, w * 0.45), 1),
        ])
        for side in (-1, 1):
            for row in (-0.22, 0.0, 0.22):
                _leg(parts, side * w * 0.48, h * 0.25, row * w,
                     w * 0.42, max(0.035, h * 0.12), max(0.035, w * 0.10))
        if model == "scorpion":
            parts.append(((0, h * 0.85, w * 0.60), (w * 0.20, h * 0.75, w * 0.20), 1))
        return parts
    if model in ("reptile", "snake", "caterpillar"):
        segments = 4 if model != "reptile" else 2
        for index in range(segments):
            z = (index - (segments - 1) / 2) * w * 0.38
            scale = 1.0 - index * 0.09
            parts.append(((0, h * 0.40, z),
                          (w * 0.62 * scale, h * 0.55, w * 0.48), index % 2))
        parts.append(((0, h * 0.48, -w * 0.62), (w * 0.58, h * 0.62, w * 0.48), 1))
        if model == "reptile":
            for side in (-1, 1):
                for z in (-w * 0.25, w * 0.30):
                    _leg(parts, side * w * 0.38, h * 0.18, z,
                         w * 0.32, h * 0.25, w * 0.14)
        return parts
    if model == "snail":
        return [
            ((0, h * 0.18, 0), (w * 0.65, h * 0.25, w * 1.15), 1),
            ((0, h * 0.62, w * 0.12), (w * 0.85, h * 0.85, w * 0.75), 0),
            ((0, h * 0.35, -w * 0.62), (w * 0.48, h * 0.42, w * 0.42), 1),
        ]
    if model == "tortoise":
        parts = [
            ((0, h * 0.52, 0), (w * 0.92, h * 0.72, w * 1.05), 0),
            ((0, h * 0.38, -w * 0.67), (w * 0.40, h * 0.38, w * 0.40), 1),
        ]
        for side in (-1, 1):
            for z in (-w * 0.32, w * 0.32):
                _leg(parts, side * w * 0.37, h * 0.13, z, w * 0.22, h * 0.25, w * 0.22)
        return parts
    if model == "crab":
        parts = [((0, h * 0.45, 0), (w, h * 0.48, w * 0.68), 0)]
        for side in (-1, 1):
            parts.append(((side * w * 0.65, h * 0.52, -w * 0.32),
                          (w * 0.38, h * 0.38, w * 0.38), 1))
            for row in (-0.2, 0.1, 0.35):
                _leg(parts, side * w * 0.58, h * 0.20, row * w,
                     w * 0.45, h * 0.14, w * 0.10)
        return parts
    if model == "bird":
        parts = [
            ((0, h * 0.48, 0), (w * 0.68, h * 0.55, w * 0.82), 0),
            ((0, h * 0.83, -w * 0.33), (w * 0.48, h * 0.42, w * 0.46), 1),
            ((0, h * 0.78, -w * 0.62), (w * 0.22, h * 0.14, w * 0.30), 1),
        ]
        for side in (-1, 1):
            _leg(parts, side * w * 0.20, h * 0.13, 0, w * 0.10, h * 0.27, w * 0.10)
        return parts

    # Quadrupeds, rodents and the long-neck silhouette share a small number of
    # boxes.  Large species remain visually proportional without custom assets.
    body_z = w * 0.10
    parts.append(((0, h * 0.48, body_z), (w * 0.78, h * 0.42, w * 1.02), 0))
    head_y = h * (0.90 if model == "longneck" else 0.66)
    if model == "longneck":
        parts.append(((0, h * 0.70, -w * 0.40), (w * 0.25, h * 0.70, w * 0.25), 1))
    parts.append(((0, head_y, -w * 0.53), (w * 0.52, h * 0.30, w * 0.50), 1))
    leg_height = h * 0.48
    for side in (-1, 1):
        for z in (-w * 0.28, w * 0.43):
            _leg(parts, side * w * 0.27, leg_height * 0.5, z,
                 w * 0.18, leg_height, w * 0.18)
    return parts


def _flying_parts(entity):
    w, h = entity.species.width, entity.species.height
    insect = entity.species.model == "insect"
    parts = [
        ((0, 0, 0), (w * 0.48, h * 0.52, w * 0.82), 0),
        ((0, h * 0.08, -w * 0.48), (w * 0.38, h * 0.40, w * 0.36), 1),
    ]
    flap = math.sin(entity.animation_time * (18 if insect else 10)) * h * 0.35
    for side in (-1, 1):
        parts.append(((side * w * 0.55, flap, w * 0.03),
                      (w * (0.90 if insect else 0.75), max(0.025, h * 0.10), w * 0.65), 1))
    if not insect:
        parts.append(((0, -h * 0.02, w * 0.55), (w * 0.38, h * 0.16, w * 0.48), 0))
    return parts


def _aquatic_parts(entity):
    definition = entity.species
    w, h = definition.width, definition.height
    model = definition.model
    if model == "jellyfish":
        parts = [((0, h * 0.22, 0), (w, h * 0.48, w), 1)]
        for side in (-0.3, 0.0, 0.3):
            parts.append(((side * w, -h * 0.30, 0), (w * 0.10, h * 0.75, w * 0.10), 0))
        return parts
    if model == "clam":
        return [((0, 0, 0), (w, h * 0.65, w * 0.75), 0),
                ((0, h * 0.18, 0), (w * 0.92, h * 0.25, w * 0.70), 1)]
    if model == "starfish":
        return [((0, 0, 0), (w * 0.32, h * 0.35, w * 0.32), 1)] + [
            ((math.sin(index * math.tau / 5) * w * 0.28, 0,
              math.cos(index * math.tau / 5) * w * 0.28),
             (w * 0.22, h * 0.28, w * 0.65), 0)
            for index in range(5)
        ]
    if model == "ray":
        return [((0, 0, 0), (w, h * 0.35, w * 0.75), 0),
                ((0, 0, w * 0.70), (w * 0.10, h * 0.16, w * 0.90), 1)]
    if model == "insect":
        return _ground_parts(definition)
    pulse = 1.0 + math.sin(entity.animation_time * 5.0) * 0.05
    return [
        ((0, 0, 0), (w * 0.62, h * 0.70, w * 1.05 * pulse), 0),
        ((0, 0, w * 0.75), (w * 0.12, h * 0.75, w * 0.55), 1),
        ((0, h * 0.42, 0), (w * 0.12, h * 0.38, w * 0.38), 1),
        ((0, -h * 0.10, -w * 0.58), (w * 0.42, h * 0.40, w * 0.35), 0),
    ]


def draw_model(entity):
    """Draw the current entity.  This function contains no AI or asset I/O."""
    if strict_headless() or entity.is_dead:
        return
    definition = entity.species
    textured = bool(entity.has_texture and entity.tex_id)
    if textured:
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, entity.tex_id)
    else:
        glDisable(GL_TEXTURE_2D)

    primary = _rgb(definition.primary)
    secondary = _rgb(definition.secondary)
    # A stable per-variant tint makes metadata visible even with procedural art.
    variant_shift = (sum(ord(char) for char in entity.variant) % 7 - 3) * 0.025
    primary = tuple(max(0.0, min(1.0, channel + variant_shift)) for channel in primary)
    if entity.glowing:
        secondary = _mix(secondary, (1.0, 0.95, 0.35), 0.70)
    if entity.sleeping:
        primary = tuple(channel * 0.72 for channel in primary)
    palette = (primary, secondary)

    glPushMatrix()
    if definition.movement == "grounded":
        glTranslatef(entity.position[0], entity.position[1] - 1.25, entity.position[2])
        glRotatef(entity.rotation[1], 0, 1, 0)
        if entity.hidden:
            glScalef(1.0, 0.62, 1.0)
        parts = _ground_parts(definition)
    else:
        glTranslatef(*entity.position)
        glRotatef(entity.rotation[1], 0, 1, 0)
        parts = (_flying_parts(entity) if definition.movement == "flying"
                 else _aquatic_parts(entity))
    cache_geometry = definition.movement == "grounded"
    for center, size, color_index in parts:
        _box(center, size, palette[color_index], textured, cache=cache_geometry)
    glPopMatrix()
    glDisable(GL_TEXTURE_2D)


__all__ = ["draw_model"]
