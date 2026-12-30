"""Xaero's Minimap — native adaptation of xaero96's minimap mod.

A corner minimap: a top-down view of the terrain around the player, with a
facing arrow and live coordinates.  It is drawn from the ``render_hud`` event
using the engine's batched UI renderer, so it costs no extra window or GL
context.

How it works
------------
Each frame the mod samples the topmost opaque block of every column within a
configurable radius of the player (via ``cubes.sky_heights`` — one dict lookup
per column, no world scanning) and paints one small rectangle per column in a
corner panel.  North is up; the player marker and its facing tick sit at the
centre.  Coordinates read out below the map.

Scope note
----------
The original Xaero's Minimap is a very large mod (entity radar, cave mode,
waypoints, the party/share system, mob hospital, mini-map modes, hundreds of
config options and a map screen that lives in Xaero's World Map).  This native
adaptation recreates the minimap's core identity — a terrain minimap with a
player arrow and coordinates — on this engine's HUD.  Waypoints, entity radar
and cave mode are deliberately out of scope; the map is north-up (it does not
rotate with the player), and water columns show their bed because the height
map tracks opaque blocks.

Configuration (persisted, shown in the mod menu)
------------------------------------------------
``minimap_corner``, ``minimap_zoom`` (radius in blocks), ``minimap_size``
(pixels), ``show_player_arrow``, ``show_coordinates``.
"""

import math

from game.GUI.modern import ModernCanvas

MOD_ID = "xaerominimap"

# Block name -> minimap colour as 0..1 RGB.  Common terrain, stone variants,
# ores, woods and the wool palette; anything unknown falls back to a neutral
# stone grey so unlisted blocks still read as solid ground.
BLOCK_COLORS = {
    "stone": (0.50, 0.50, 0.50),
    "cobblestone": (0.47, 0.47, 0.47),
    "cobblestone_mossy": (0.42, 0.47, 0.40),
    "stone_bricks": (0.48, 0.47, 0.45),
    "dirt": (0.52, 0.38, 0.26),
    "grass": (0.42, 0.66, 0.30),
    "grass_block": (0.42, 0.66, 0.30),
    "sand": (0.86, 0.81, 0.62),
    "gravel": (0.52, 0.50, 0.48),
    "clay": (0.62, 0.64, 0.70),
    "water": (0.22, 0.40, 0.78),
    "bedrock": (0.20, 0.20, 0.22),
    "obsidian": (0.14, 0.10, 0.20),
    "netherrack": (0.40, 0.13, 0.13),
    "deepslate": (0.30, 0.30, 0.33),
    "cobbled_deepslate": (0.28, 0.28, 0.31),
    "deepslate_bricks": (0.26, 0.26, 0.29),
    "polished_deepslate": (0.27, 0.27, 0.30),
    "tuff": (0.42, 0.43, 0.40),
    "polished_tuff": (0.40, 0.41, 0.38),
    "calcite": (0.87, 0.87, 0.85),
    "andesite": (0.52, 0.52, 0.53),
    "polished_andesite": (0.54, 0.54, 0.55),
    "diorite": (0.73, 0.73, 0.74),
    "polished_diorite": (0.75, 0.75, 0.76),
    "granite": (0.58, 0.48, 0.42),
    "polished_granite": (0.56, 0.47, 0.42),
    "planks_oak": (0.64, 0.50, 0.32),
    "log_oak": (0.42, 0.32, 0.18),
    "leaves_oak": (0.22, 0.46, 0.16),
    "leaves_taiga": (0.17, 0.38, 0.20),
    "sapling": (0.26, 0.46, 0.18),
    "snow": (0.92, 0.94, 0.97),
    "snow_block": (0.92, 0.94, 0.97),
    "ice": (0.62, 0.76, 0.92),
    "glass": (0.74, 0.85, 0.89),
    "brick": (0.58, 0.32, 0.26),
    "brick_block": (0.58, 0.32, 0.26),
    "glowstone": (0.93, 0.82, 0.46),
    "lamp": (0.93, 0.80, 0.44),
    "coal_ore": (0.29, 0.29, 0.29),
    "iron_ore": (0.62, 0.56, 0.50),
    "gold_ore": (0.83, 0.69, 0.30),
    "diamond_ore": (0.40, 0.83, 0.81),
    "emerald_ore": (0.24, 0.79, 0.43),
    "lapis_ore": (0.22, 0.32, 0.68),
    "redstone_ore": (0.71, 0.16, 0.16),
    "copper_ore": (0.72, 0.46, 0.34),
    "deepslate_coal_ore": (0.24, 0.24, 0.26),
    "deepslate_iron_ore": (0.55, 0.50, 0.46),
    "deepslate_gold_ore": (0.74, 0.62, 0.28),
    "deepslate_diamond_ore": (0.36, 0.75, 0.73),
    "deepslate_emerald_ore": (0.21, 0.71, 0.39),
    "deepslate_lapis_ore": (0.19, 0.28, 0.61),
    "deepslate_redstone_ore": (0.64, 0.15, 0.15),
    "deepslate_copper_ore": (0.65, 0.42, 0.31),
    "iron_block": (0.78, 0.78, 0.78),
    "gold_block": (0.90, 0.75, 0.30),
    "diamond_block": (0.45, 0.88, 0.86),
    "emerald_block": (0.25, 0.82, 0.45),
    "white_wool": (0.90, 0.90, 0.90),
    "orange_wool": (0.94, 0.58, 0.18),
    "magenta_wool": (0.76, 0.30, 0.72),
    "light_blue_wool": (0.42, 0.62, 0.88),
    "yellow_wool": (0.94, 0.80, 0.22),
    "lime_wool": (0.50, 0.82, 0.24),
    "pink_wool": (0.92, 0.50, 0.62),
    "gray_wool": (0.34, 0.34, 0.35),
    "light_gray_wool": (0.58, 0.58, 0.58),
    "cyan_wool": (0.22, 0.60, 0.62),
    "purple_wool": (0.52, 0.26, 0.62),
    "blue_wool": (0.26, 0.30, 0.72),
    "brown_wool": (0.44, 0.30, 0.20),
    "green_wool": (0.36, 0.50, 0.18),
    "red_wool": (0.66, 0.20, 0.18),
    "black_wool": (0.12, 0.12, 0.14),
}
DEFAULT_COLOR = (0.45, 0.45, 0.47)

# corner name -> (x fraction anchor, y anchor) handled in _panel_origin.
_CORNERS = ("top_right", "top_left", "bottom_right", "bottom_left")

_SETTING_KEYS = ("minimap_corner", "minimap_zoom", "minimap_size",
                 "show_player_arrow", "show_coordinates")

_config = {}


def block_color(name):
    """Minimap colour (0..1 RGB) for a block name, with a neutral fallback."""
    return BLOCK_COLORS.get(name, DEFAULT_COLOR)


def sample_minimap(cubes, sky_heights, px, pz, radius):
    """Topmost-opaque-block colour for each column within ``radius`` of the
    player.

    Returns a list of ``(dx, dz, colour)`` where ``dx``/``dz`` are integer
    block offsets from the player's block and ``colour`` is 0..1 RGB.  Pure and
    side-effect free so it is directly unit-testable.
    """
    if not cubes or not sky_heights:
        return []
    origin_x = int(round(px))
    origin_z = int(round(pz))
    cells = []
    for dx in range(-radius, radius + 1):
        column_x = origin_x + dx
        for dz in range(-radius, radius + 1):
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
    api.register_setting("minimap_corner", "Corner", "choice", "top_right",
                         choices=list(_CORNERS))
    api.register_setting("minimap_zoom", "Zoom (radius)", "int", 20,
                         minimum=8, maximum=48)
    api.register_setting("minimap_size", "Size (pixels)", "int", 120,
                         minimum=60, maximum=220)
    api.register_setting("show_player_arrow", "Player arrow", "bool", True)
    api.register_setting("show_coordinates", "Coordinates", "bool", True)


def on_setting_changed(mod_id, key, value):
    if mod_id == MOD_ID and key in _config:
        _config[key] = value


def _panel_origin(width, height, size, corner, margin=10):
    """Top-left screen position of the minimap panel for a corner name."""
    if corner == "top_right":
        return width - size - margin, margin
    if corner == "top_left":
        return margin, margin
    if corner == "bottom_right":
        return width - size - margin, height - size - margin
    return margin, height - size - margin  # bottom_left


def _to255(colour):
    return (int(round(colour[0] * 255)), int(round(colour[1] * 255)),
            int(round(colour[2] * 255)))


def render_hud(scene, dt):
    """Draw the minimap; returns False (and draws nothing) when unavailable."""
    del dt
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

    canvas = ModernCanvas(scene, renderer)
    width = max(1, int(getattr(scene, "WIDTH", 0)))
    height = max(1, int(getattr(scene, "HEIGHT", 0)))
    size = int(_config.get("minimap_size", 120))
    radius = int(_config.get("minimap_zoom", 20))
    corner = _config.get("minimap_corner", "top_right")
    if corner not in _CORNERS:
        corner = "top_right"

    origin_x, origin_y = _panel_origin(width, height, size, corner)
    # Frame, then a dark backdrop so missing columns read as void.
    canvas.rect(origin_x - 2, origin_y - 2, size + 4, size + 4,
                color=(10, 12, 18, 235), layer=60)
    canvas.rect(origin_x, origin_y, size, size, color=(18, 22, 30, 235),
                layer=61)

    scale = size / float(2 * radius + 1)
    center_x = origin_x + size / 2.0
    center_y = origin_y + size / 2.0
    half = scale / 2.0
    for dx, dz, colour in sample_minimap(cubes, sky_heights, position[0],
                                         position[2], radius):
        canvas.rect(center_x + dx * scale - half, center_y + dz * scale - half,
                    scale + 0.5, scale + 0.5, color=_to255(colour), layer=62)

    if _config.get("show_player_arrow", True):
        sight = getattr(player, "get_sight_vector", None)
        facing = (0.0, -1.0)
        if callable(sight):
            try:
                dx, _dy, dz = sight()
                length = math.hypot(dx, dz)
                if length > 1e-6:
                    facing = (dx / length, dz / length)
            except Exception:
                pass
        # Facing tick: a small marker nudged toward where the player looks.
        canvas.rect(center_x + facing[0] * (size * 0.16) - 2.0,
                    center_y + facing[1] * (size * 0.16) - 2.0,
                    4.0, 4.0, color=(250, 250, 250, 255), layer=64)
        canvas.circle(center_x, center_y, 3.0, (255, 80, 80, 255), layer=64)

    if _config.get("show_coordinates", True):
        canvas.text("{0}, {1}, {2}".format(int(position[0]), int(position[1]),
                                           int(position[2])),
                    origin_x + size / 2.0, origin_y + size + 4, size=10,
                    color=(235, 240, 248, 255), anchor_x="center", layer=64)
    return True


def pre_init(api):
    _register_settings(api)
    _load_config(api)
    api.subscribe("render_hud", render_hud)
    api.subscribe("mod_setting_changed", on_setting_changed)