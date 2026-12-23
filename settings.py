# pyglet.font imports pyglet.gl.  pyglet 2.x creates a hidden 1x1 shadow
# window/context during that import unless this option is set first, and the
# game must own exactly one window/context.  Set it here too so importing
# settings on its own can never create a window.
import pyglet
pyglet.options['shadow_window'] = False

import random
# import timeit

# Strict headless tooling must not initialize Pyglet's GL/font backend merely
# by importing settings. Interactive startup retains normal font registration.
if not pyglet.options['headless']:
    from pyglet import font
import json
import logging
import os

from game.frame_clock import FrameClock

lang_type_file = open("gui/lang.mclanguage", "r")
lang_type = str(lang_type_file.read())
current_language = lang_type
print(current_language)


def load_language():
    with open(f"assets/Minecraft/languages/{current_language}.json", "r", encoding="utf-8") as file:
        return json.load(file)


translations = load_language()
if not pyglet.options['headless']:
    if current_language == "zh":
        font.add_file('gui/MinecraftAE.ttf')
    elif current_language == "en":
        font.add_file('gui/main.ttf')

# pyglet 2.x font.load() requires a current GL context.  settings is imported
# before the host window exists, so only register the font files here.  Labels
# load the face lazily once the window/context is alive.  The old mainFont
# object was never used; keep the name defined for external callers.
mainFont = None

OPTIONS_FILE = os.path.join("gui", "options.json")
VISUAL_QUALITY_LEVELS = (
    "POTATO", "LOW", "NORMAL", "HIGH", "ULTRA", "MAX",
    "I PAID FOR MY GPU!!!",
)
WATER_VISUAL_STYLES = ("MINECRAFT", "REALISTIC", "ANIME")


def load_options():
    try:
        with open(OPTIONS_FILE, "r", encoding="utf-8") as options_file:
            return json.load(options_file)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_options():
    with open(OPTIONS_FILE, "w", encoding="utf-8") as options_file:
        json.dump({
            "shaders": SHADERS,
            "player_shadows": PLAYER_SHADOWS,
            "leaves_sway": LEAVES_SWAY,
            "shadow_quality": SHADOW_QUALITY,
            "cloud_quality": CLOUD_QUALITY,
            "anti_aliasing": ANTI_ALIASING,
            "dynamic_lighting": DYNAMIC_LIGHTING,
            "difficulty": DIFFICULTY,
            "sound_volume": SOUND_VOLUME,
            "visual_style": VISUAL_STYLE,
            "world_menu_style": WORLD_MENU_STYLE,
            "anime_bloom": ANIME_BLOOM,
            "fbx_texture_resolution": FBX_TEXTURE_RESOLUTION,
            "sky_quality": SKY_QUALITY,
            "black_hole_enabled": BLACK_HOLE_ENABLED,
            "water_visual_style": WATER_VISUAL_STYLE,
            "water_quality": WATER_QUALITY,
            "weather_enabled": WEATHER_ENABLED,
            "weather_precipitation": WEATHER_PRECIPITATION,
        }, options_file, indent=2)


def set_shaders(enabled):
    global SHADERS
    SHADERS = bool(enabled)
    save_options()


def set_player_shadows(enabled):
    global PLAYER_SHADOWS
    PLAYER_SHADOWS = bool(enabled)
    save_options()


def set_leaves_sway(enabled):
    global LEAVES_SWAY
    LEAVES_SWAY = bool(enabled)
    save_options()


def set_shadow_quality(quality):
    global SHADOW_QUALITY
    quality = str(quality).upper()
    SHADOW_QUALITY = quality if quality in ("LOW", "MEDIUM", "HIGH") else "MEDIUM"
    save_options()


def set_cloud_quality(quality):
    global CLOUD_QUALITY
    quality = str(quality).upper()
    CLOUD_QUALITY = (
        quality
        if quality in ("LOW", "MEDIUM", "HIGH", "ULTRA", "INSANE")
        else "LOW"
    )
    save_options()


def validate_visual_quality(value):
    value = str(value).upper()
    return value if value in VISUAL_QUALITY_LEVELS else "HIGH"


def set_sky_quality(quality):
    global SKY_QUALITY
    SKY_QUALITY = validate_visual_quality(quality)
    save_options()


def set_black_hole_enabled(enabled):
    global BLACK_HOLE_ENABLED
    BLACK_HOLE_ENABLED = bool(enabled)
    save_options()


def validate_water_visual_style(value):
    value = str(value).upper()
    return value if value in WATER_VISUAL_STYLES else "REALISTIC"


def set_water_visual_style(style):
    global WATER_VISUAL_STYLE
    WATER_VISUAL_STYLE = validate_water_visual_style(style)
    save_options()


def set_water_quality(quality):
    global WATER_QUALITY
    WATER_QUALITY = validate_visual_quality(quality)
    save_options()


def set_anti_aliasing(enabled):
    global ANTI_ALIASING
    ANTI_ALIASING = bool(enabled)
    save_options()


def set_dynamic_lighting(enabled):
    global DYNAMIC_LIGHTING
    DYNAMIC_LIGHTING = bool(enabled)
    save_options()


def set_difficulty(difficulty):
    global DIFFICULTY
    difficulty = str(difficulty).upper()
    DIFFICULTY = difficulty if difficulty in ("PEACEFUL", "EASY", "NORMAL", "HARD") else "NORMAL"
    save_options()


def set_sound_volume(volume):
    global SOUND_VOLUME
    try:
        volume = float(volume)
    except (TypeError, ValueError):
        volume = 1.0
    SOUND_VOLUME = max(0.0, min(1.0, volume))
    save_options()


def validate_visual_style(value):
    """Return a supported style, warning and falling back to the original."""
    value = str(value).lower()
    if value not in ("original", "anime_illustration"):
        logging.warning("Invalid visual_style %r; falling back to 'original'", value)
        return "original"
    return value


def set_visual_style(style):
    global VISUAL_STYLE
    VISUAL_STYLE = validate_visual_style(style)
    save_options()


def validate_world_menu_style(value):
    value = str(value).lower()
    return value if value in ("minecraft", "modern") else "minecraft"


def set_world_menu_style(style):
    global WORLD_MENU_STYLE
    WORLD_MENU_STYLE = validate_world_menu_style(style)
    save_options()


def set_anime_bloom(enabled):
    global ANIME_BLOOM
    ANIME_BLOOM = bool(enabled)
    save_options()


def validate_fbx_texture_resolution(value):
    """Return a power-of-two placeholder texture size for FBX mobs."""
    try:
        resolution = int(value)
    except (TypeError, ValueError):
        resolution = 16
    if resolution not in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048):
        logging.warning("Invalid fbx_texture_resolution %r; falling back to 16", value)
        return 16
    return resolution


def set_fbx_texture_resolution(resolution):
    global FBX_TEXTURE_RESOLUTION
    FBX_TEXTURE_RESOLUTION = validate_fbx_texture_resolution(resolution)
    save_options()


_options = load_options()
SHADERS = bool(_options.get("shaders", True))
PLAYER_SHADOWS = bool(_options.get("player_shadows", True))
LEAVES_SWAY = bool(_options.get("leaves_sway", True))
SHADOW_QUALITY = str(_options.get("shadow_quality", "MEDIUM")).upper()
if SHADOW_QUALITY not in ("LOW", "MEDIUM", "HIGH"):
    SHADOW_QUALITY = "MEDIUM"
CLOUD_QUALITY = str(_options.get("cloud_quality", "LOW")).upper()
if CLOUD_QUALITY not in ("LOW", "MEDIUM", "HIGH", "ULTRA", "INSANE"):
    CLOUD_QUALITY = "LOW"
ANTI_ALIASING = bool(_options.get("anti_aliasing", True))
DYNAMIC_LIGHTING = bool(_options.get("dynamic_lighting", True))
DIFFICULTY = str(_options.get("difficulty", "NORMAL")).upper()
if DIFFICULTY not in ("PEACEFUL", "EASY", "NORMAL", "HARD"):
    DIFFICULTY = "NORMAL"
try:
    SOUND_VOLUME = max(0.0, min(1.0, float(_options.get("sound_volume", 1.0))))
except (TypeError, ValueError):
    SOUND_VOLUME = 1.0
VISUAL_STYLE = validate_visual_style(_options.get("visual_style", "original"))
WORLD_MENU_STYLE = validate_world_menu_style(_options.get("world_menu_style", "minecraft"))
ANIME_BLOOM = bool(_options.get("anime_bloom", True))
FBX_TEXTURE_RESOLUTION = validate_fbx_texture_resolution(
    _options.get("fbx_texture_resolution", 16)
)
SKY_QUALITY = validate_visual_quality(_options.get("sky_quality", "HIGH"))
BLACK_HOLE_ENABLED = bool(_options.get("black_hole_enabled", True))
WATER_VISUAL_STYLE = validate_water_visual_style(
    _options.get("water_visual_style", "REALISTIC")
)
WATER_QUALITY = validate_visual_quality(_options.get("water_quality", "HIGH"))
# Weather: WEATHER_ENABLED runs the natural clear/rain/snow/thunder cycle,
# WEATHER_PRECIPITATION draws the rain/snow particles (strength/darkening still
# apply when precipitation is off).
WEATHER_ENABLED = bool(_options.get("weather_enabled", True))
WEATHER_PRECIPITATION = bool(_options.get("weather_precipitation", True))

WIDTH = 854
HEIGHT = 480
MAX_FPS = 2000
PAUSE = True
IN_MENU = True
MC_VERSION = "1"
clock = FrameClock()
DEBUG = True
FOV = 100
MOUSE_SENSITIVITY = 0.5
# pyglet exposes no raw finger events on Windows, so touch mode is a
# mouse-driven fallback.  Set TOUCH_MODE = True to show the on-screen controls
# at startup (F10 toggles it at runtime).
TOUCH_MODE = False
TOUCH_LOOK_SENSITIVITY = 0.22  # degrees per pixel of finger drag
RENDER_DISTANCE = 192
DISTANCE_CULLING = True
CHUNK_OCCLUSION = True
CHUNKS_RENDER_DISTANCE = 96
LIGHT_WORKERS = 1
LIGHT_COMMIT_BUDGET = 4
WORLD_MIN_Y = -64
WORLD_MAX_Y = 319
SEA_LEVEL = 63
PLAYER_EYE_HEIGHT = 1.62
CHUNK_SIZE = (4, WORLD_MAX_Y - WORLD_MIN_Y + 1, 4)
CHUNK_STREAM_BUDGET = 0.001  # seconds of main-thread terrain work per gameplay update
