"""Xaero's World Map — native adaptation of xaero96's world-map mod.

A large, toggleable map of the terrain around the player.  Press the map key
(default ``M``) to open it; press again to close.  While open the map is drawn
as an overlay on top of the world (the game keeps running underneath, exactly
like the original's map screen), centred on the player with a marker, facing
tick and live coordinates.

How it works
------------
The original renders a whole explored world into a zoomable/pannable screen.
That is not practical here: the world is procedural and unbounded, and the
engine's UI renderer draws axis-aligned rectangles.  So this adaptation renders
a **large fixed-radius area** around the player instead of a full world map —
think of it as a zoomed-out map you carry with you.  To keep the rectangle
count sane it samples every ``step``-th column (one rectangle per sampled
block group) and caches the result, recomputing only when the player crosses
into a new block.

It shares nothing at runtime with the Xaero's Minimap mod (each is
self-contained), but uses the same north-up, block-colour approach for a
consistent look.

Scope note
----------
The original Xaero's World Map is a large mod (full explored-world map,
zoom/pan, waypoints shared with the minimap, cave mode, entity tracking, map
screens per dimension, hundreds of options).  This native adaptation recreates
the world map's core identity — a big toggleable terrain map with the player's
position — on this engine's HUD.  Zoom/pan, waypoints, cave mode and
multi-dimension maps are deliberately out of scope.

Configuration (persisted, shown in the mod menu)
------------------------------------------------
``map_key`` (OpenGL key code, default ``M``), ``map_zoom`` (radius in blocks),
``map_resolution`` (blocks per sampled rectangle).
"""

import math

MOD_ID = "xaeroworldmap"

# Block name -> 0..1 RGB, mirroring the minimap's palette for a consistent
# look.  Kept self-contained so this mod does not depend on the minimap.
BLOCK_COLORS = {
    "stone": (0.50, 0.50, 0.50), "cobblestone": (0.47, 0.47, 0.47),
    "stone_bricks": (0.48, 0.47, 0.45), "dirt": (0.52, 0.38, 0.26),
    "grass": (0.42, 0.66, 0.30), "grass_block": (0.42, 0.66, 0.30),
    "sand": (0.86, 0.81, 0.62), "gravel": (0.52, 0.50, 0.48),
    "water": (0.22, 0.40, 0.78), "bedrock": (0.20, 0.20, 0.22),
    "obsidian": (0.14, 0.10, 0.20), "netherrack": (0.40, 0.13, 0.13),
    "deepslate": (0.30, 0.30, 0.33), "cobbled_deepslate": (0.28, 0.28, 0.31),
    "tuff": (0.42, 0.43, 0.40), "calcite": (0.87, 0.87, 0.85),
    "andesite": (0.52, 0.52, 0.53), "diorite": (0.73, 0.73, 0.74),
    "granite": (0.58, 0.48, 0.42), "planks_oak": (0.64, 0.50, 0.32),
    "log_oak": (0.42, 0.32, 0.18), "leaves_oak": (0.22, 0.46, 0.16),
    "leaves_taiga": (0.17, 0.38, 0.20), "snow": (0.92, 0.94, 0.97),
    "ice": (0.62, 0.76, 0.92), "glass": (0.74, 0.85, 0.89),
    "brick": (0.58, 0.32, 0.26), "glowstone": (0.93, 0.82, 0.46),
    "coal_ore": (0.29, 0.29, 0.29), "iron_ore": (0.62, 0.56, 0.50),
    "gold_ore": (0.83, 0.69, 0.30), "diamond_ore": (0.40, 0.83, 0.81),
    "emerald_ore": (0.24, 0.79, 0.43), "lapis_ore": (0.22, 0.32, 0.68),
    "redstone_ore": (0.71, 0.16, 0.16), "copper_ore": (0.72, 0.46, 0.34),
}
DEFAULT_COLOR = (0.45, 0.45, 0.47)

_SETTING_KEYS = ("map_key", "map_zoom", "map_resolution")

_config = {}
_state = {"open": False, "cells": None, "anchor": None}


def block_color(name):
    return BLOCK_COLORS.get(name, DEFAULT_COLOR)


def sample_map(cubes, sky_heights, px, pz, radius, step):
    """Colour for each sampled ``step``x``step`` column group within ``radius``.

    Returns ``[(dx, dz, colour)]`` with ``dx``/``dz`` block offsets from the
    player's block.  Pure and side-effect free for direct unit testing.
    """
    if not cubes or not sky_heights or step < 1:
        return []
    origin_x = int(round(px))
    origin_z = int(round(pz))
    cells = []
    for dx in range(-radius, radius + 1, step):
        column_x = origin_x + dx
        for dz in range(-radius, radius + 1, step):
            column_z = origin_z + dz
            height = sky_heights.get((column_x, column_z))
            if height is None:
                continue
            cube = cubes.get((column_x, height, column_z))
            if cube is None:
                continue
            cells.append((dx, dz, block_color(cube.name)))
    return cells


def _load_config(api):
    for key in _SETTING_KEYS:
        _config[key] = api.get_setting(key)


def _register_settings(api):
    api.register_setting("map_key", "Open key (key code)", "int", ord("M"),
                         minimum=1, maximum=512)
    api.register_setting("map_zoom", "Radius (blocks)", "int", 48,
                         minimum=16, maximum=128)
    api.register_setting("map_resolution", "Detail (blocks/px)", "int", 2,
                         minimum=1, maximum=8)


def on_setting_changed(mod_id, key, value):
    if mod_id == MOD_ID and key in _config:
        _config[key] = value


def on_key(scene, symbol):
    """Toggle the map when the configured key is pressed; consume it."""
    del scene
    if symbol == int(_config.get("map_key", ord("M"))):
        _state["open"] = not _state["open"]
        return True
    return None


def _to255(colour):
    return (int(round(colour[0] * 255)), int(round(colour[1] * 255)),
            int(round(colour[2] * 255)))


def render_hud(scene, dt):
    """Draw the world-map overlay while it is open; cheap no-op otherwise."""
    del dt
    if not _state["open"]:
        return False
    gui = getattr(scene, "gui", None)
    renderer = getattr(gui, "renderer", None)
    if renderer is None or not callable(getattr(renderer, "rect", None)):
        return False
    player = getattr(scene, "player", None)
    position = getattr(player, "position", None)
    cubes_handler = getattr(scene, "cubes", None)
    cubes = getattr(cubes_handler, "cubes", None)
    sky_heights = getattr(cubes_handler, "sky_heights", None)
    if not position or not cubes or sky_heights is None:
        return False

    from game.GUI.modern import ModernCanvas
    canvas = ModernCanvas(scene, renderer)
    width = max(1, int(getattr(scene, "WIDTH", 0)))
    height = max(1, int(getattr(scene, "HEIGHT", 0)))

    radius = int(_config.get("map_zoom", 48))
    step = max(1, int(_config.get("map_resolution", 2)))
    anchor = (int(round(position[0])), int(round(position[2])))
    if _state["cells"] is None or _state["anchor"] != anchor:
        _state["cells"] = sample_map(cubes, sky_heights, position[0],
                                     position[2], radius, step)
        _state["anchor"] = anchor

    # A large centred panel leaves a margin so the world stays partly visible.
    margin = 24
    panel = min(width, height) - 2 * margin
    if panel < 40:
        return False
    origin_x = (width - panel) / 2.0
    origin_y = (height - panel) / 2.0
    canvas.rect(origin_x - 3, origin_y - 3, panel + 6, panel + 6,
                color=(10, 12, 18, 240), layer=60)
    canvas.rect(origin_x, origin_y, panel, panel, color=(16, 20, 28, 240),
                layer=61)

    pixels_per_block = panel / float(2 * radius)
    cell = step * pixels_per_block
    center_x = origin_x + panel / 2.0
    center_y = origin_y + panel / 2.0
    for dx, dz, colour in _state["cells"]:
        canvas.rect(center_x + dx * pixels_per_block - cell / 2.0,
                    center_y + dz * pixels_per_block - cell / 2.0,
                    cell + 0.5, cell + 0.5, color=_to255(colour), layer=62)

    sight = getattr(player, "get_sight_vector", None)
    facing = (0.0, -1.0)
    if callable(sight):
        try:
            fx, _fy, fz = sight()
            length = math.hypot(fx, fz)
            if length > 1e-6:
                facing = (fx / length, fz / length)
        except Exception:
            pass
    tick = max(6.0, panel * 0.03)
    canvas.rect(center_x + facing[0] * tick - 3.0,
                center_y + facing[1] * tick - 3.0, 6.0, 6.0,
                color=(250, 250, 250, 255), layer=64)
    canvas.circle(center_x, center_y, max(4.0, panel * 0.012),
                  (255, 90, 90, 255), layer=64)
    canvas.text("Xaero's World Map  (press {0} to close)".format(
                    chr(int(_config.get("map_key", ord("M"))))),
                origin_x + panel / 2.0, origin_y - 18, size=12,
                color=(235, 240, 248, 255), anchor_x="center", layer=64)
    canvas.text("{0}, {1}, {2}".format(int(position[0]), int(position[1]),
                                       int(position[2])),
                origin_x + panel / 2.0, origin_y + panel + 6, size=11,
                color=(235, 240, 248, 255), anchor_x="center", layer=64)
    return True


def pre_init(api):
    _register_settings(api)
    _load_config(api)
    api.subscribe("game_key", on_key)
    api.subscribe("render_hud", render_hud)
    api.subscribe("mod_setting_changed", on_setting_changed)