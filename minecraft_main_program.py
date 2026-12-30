# Must run before any pyglet.gl/pyglet.window import.  pyglet 2.x otherwise
# creates a hidden 1x1 shadow window and GL context just from importing
# pyglet.gl, and the game must own exactly one window/context.
import pyglet
pyglet.options['shadow_window'] = False
pyglet.options['debug_gl'] = False

import os
import sys

# Filesystem anchors for a running or compiled game.  A compiled executable
# reads its bundled art relative to the working directory, so anchor CWD to the
# read-only bundle; user-writable data (mods, saves, logs, options) instead uses
# absolute paths beside the executable.  See game.runtime_paths.  This must run
# before ``settings`` is imported, because settings reads bundled language/font
# files at import time.
from game import runtime_paths
if runtime_paths.is_frozen():
    os.chdir(runtime_paths.resource_dir())
runtime_paths.ensure_runtime_dirs()
runtime_paths.install_default_mods()
runtime_paths.install_default_shaderpacks()

import datetime
import logging
import gc
import math
import os
import pickle
import sys
import time
from random import randint

import pyglet.display
from pyglet.window import key
from OpenGL.GL import *
from OpenGL.raw.GLU import gluOrtho2D
from functions import drawInfoLabel, getElpsTime, translateSeed
from game.DebugOverlay import DebugOverlay
from game.GUI.Button import Button
from game.GUI.Editarea import Editarea
from game.GUI.GUI import GUI
from game.GUI.Sliderbox import Sliderbox
from game.GUI.mod_menu import ModMenu
from game.GUI.shaderpack_menu import ShaderpackMenu
from game.GUI.startup import StartupProgress, StartupScreen
from game.GUI.world_menu import WorldMenu
from game.entity.Player import Player
from game.entity.CreativeInventory import CreativeInventory
from game.host import PygletHost
from game.sound.BlockSound import BlockSound
from game.sound.Sound import Sound
from game.sound.audio import load_sound, shutdown_audio
from game.Scene import Scene
from game.TouchControls import TouchControls
from game.world.worldGenerator import worldGenerator
from game.world.SaveManager import WorldRestore
from game.world.Checkpoints import Checkpoints
from game.world.WorldLibrary import WorldLibrary
from settings import *
import settings
from game.Mod.forge.mod_manager import ModManager
from game.GarbageCollector import GCController
from rendering.visual_styles import VisualStyleManager

log_directory = runtime_paths.logs_dir()
os.makedirs(log_directory, exist_ok=True)
log_filename = os.path.join(
    log_directory, datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S') + '.log')
logging.basicConfig(
    filename=log_filename,
    filemode='w+',
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.DEBUG
)

lang_choose = ["en", "zh"]
gc_controller = GCController()
saves_directory = runtime_paths.saves_dir()
world_library = WorldLibrary(saves_directory)
active_world_path = os.path.join(saves_directory, "Current_world")
active_world_name = "Current World"
pending_restore = None
pending_read = None
checkpoints = Checkpoints()
save_error = ''
exit_saved = False


def log_deb(msg):
    logging.debug(msg)


def create_host(size):
    """Create the single pyglet window/GL context with an MSAA fallback."""
    host = PygletHost(
        size[0], size[1],
        caption=f"Minecraft {MC_VERSION} {clock.get_fps()}",
        # MAX_FPS is the presentation cap; monitor vsync would otherwise hide
        # renderer headroom behind a fixed 60/75/144 Hz limit.
        vsync=False,
        headless=os.environ.get("MINECRAFT_HEADLESS", "").lower() in ("1", "true", "yes"),
    )
    if host.msaa_samples == 0:
        logging.warning("4x MSAA context unavailable; multisampling disabled")
        if settings.ANTI_ALIASING:
            settings.set_anti_aliasing(False)
    return host


def on_host_resize(width, height):
    global WIDTH, HEIGHT, resizeEvent
    WIDTH, HEIGHT = width, height
    resizeEvent = True
    if scene is not None:
        scene.resizeCGL(width, height)
        style_manager = getattr(scene, "visual_style_manager", None)
        if style_manager is not None:
            style_manager.resize(width, height)
        post_process = getattr(scene, "post_process", None)
        if post_process is not None:
            post_process.resize(width, height)


def choose_langs():
    global lang_choose, mainFunction, translations
    current = settings.current_language
    settings.current_language = "zh" if current == "en" else "en"
    settings.lang_type = settings.current_language
    settings.translations = settings.load_language()
    translations = settings.translations
    if settings.current_language == "zh":
        pyglet.font.add_file('gui/MinecraftAE.ttf')
    else:
        pyglet.font.add_file('gui/main.ttf')
    with open("gui/lang.mclanguage", "w") as mclanguagefile:
        mclanguagefile.write(settings.current_language)
    if hasattr(gui, 'GUI_TEXTURES'):
        gui.GUI_TEXTURES = gui.GUI_TEXTURES

def respawn():
    log_deb("respawning...")
    if scene.touchControls is not None:
        scene.touchControls.reset()
    pause()
    log_deb("setting player health point...")
    player.hp = 20
    player.playerDead = False
    player.hurt_cooldown = 0
    player.last_damage = 0
    player.hurt_time = 0
    player.spawn_protection = 3.0
    player.fall_distance = 0
    player.playerFallY = 0
    player.dy = 0
    player.velocity_x = 0
    player.velocity_z = 0
    player.bInAir = False
    player.in_water = False
    player.is_sprinting = False
    player.hand_swing = 0
    player.cameraShake = [0, False]
    # A creative player who dies mid-flight (void) must not respawn airborne.
    player.is_flying = False
    player._regen_timer = 0
    player._jump_tap_timer = 0
    player._prev_jump_held = False
    gui.hideText()
    log_deb("setting player position...")
    safe_spawn = scene.worldGen.find_safe_spawn()
    if safe_spawn:
        player.position = safe_spawn
        player.lastPlayerPosOnGround = safe_spawn
    else:
        player.position = scene.startPlayerPos
        player.lastPlayerPosOnGround = scene.startPlayerPos

def saveWorld(worldGen, save_path, sceneClass=None, world_name=None):
    global save_error
    target_scene = sceneClass or scene
    try:
        logging.info("Saving chunks for level 'Default'")
        checkpoints.flush(save_path, worldGen, target_scene, world_name)
    except Exception as error_msg:
        logging.exception("Could not save world")
        save_error = f'Save failed: {error_msg}. World kept open. Free space or check the save folder, then retry.'
        target_scene.gui.showText(save_error)
        print(f"WARNING: {error_msg} please check the log file")
        return False
    save_error = ''
    print("Successfully saved world")
    return True


def close_active_windows():
    """Destroy open modals (creative palette / inventory) and release the cursor.

    A window left open across a death, quit or world reset would re-grab
    ``allowEvents`` from its per-frame draw hook and lock the player out, so
    every transition path tears it down first. Safe before startup.
    """
    if creative_inventory is not None:
        creative_inventory.window.destroyWindow()
    player_ref = globals().get("player")
    inventory = getattr(player_ref, "inventory", None) if player_ref else None
    window = getattr(inventory, "window", None) if inventory else None
    if window is not None:
        window.destroyWindow()


def fail_world_load():
    """Discard a partial restore and return to a clean world selector."""
    global mainFunction
    close_active_windows()
    scene.resetScene()
    scene.initScene()
    player.inventory.initWindow()
    if creative_inventory is not None:
        creative_inventory.initWindow()
    player.reset_for_world()
    world_menu.error = "This world could not be loaded. Its save was not changed."
    mainFunction = draw_world_menu
    return False


def quit_to_menu():
    log_deb("quitting to menu...")
    global PAUSE, IN_MENU, mainFunction
    log_deb("saving world...")
    if not saveWorld(scene.worldGen, active_world_path, world_name=active_world_name): return False
    tex = gui.GUI_TEXTURES["options_background"]
    tex2 = gui.GUI_TEXTURES["black"]
    for scene_x in range(0, scene.WIDTH, tex.width):
        for scene_y in range(0, scene.HEIGHT, tex.height):
            gui.drawImage(tex, scene_x, scene_y, layer=0)
            gui.drawImage(tex2, scene_x, scene_y, layer=1)
    drawInfoLabel(scene, translations["quit.mainmenu"], xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2,
                  style=[('', '')], size=12, anchor_x='center')
    host.flip()
    clock.tick(MAX_FPS)

    PAUSE = True
    IN_MENU = True

    sound.initMusic(False)
    log_deb("playing musics...")
    sound.musicPlayer.play()
    sound.musicPlayer.set_volume(sound.volume)
    log_deb("resetting scene...")
    gc.unfreeze()
    close_active_windows()
    scene.resetScene()
    scene.initScene()
    player.inventory.initWindow()
    if creative_inventory is not None:
        creative_inventory.initWindow()

    player.reset_for_world()

    gc_controller.collect_loading(2, force=True)
    gc.freeze()
    mainFunction = draw_main_menu

def show_settings():
    global mainFunction
    mainFunction = draw_settings_menu


def show_mods():
    global mainFunction
    mods_menu.show()
    mainFunction = draw_mods_menu


def show_world_menu():
    global mainFunction
    world_menu.show()
    mainFunction = draw_world_menu


def close_world_menu():
    global mainFunction
    mainFunction = draw_main_menu


def draw_world_menu(mc):
    scene.set2d()
    world_menu.update(dt, host.mouse_pos, mc)
    world_menu.draw()
    host.flip()


def show_ui_settings():
    global mainFunction
    mainFunction = draw_ui_settings_menu


def close_ui_settings():
    global mainFunction
    mainFunction = draw_settings_menu


def cycle_world_menu_style():
    styles = ("minecraft", "modern")
    current = styles.index(settings.WORLD_MENU_STYLE)
    settings.set_world_menu_style(styles[(current + 1) % len(styles)])


def close_mods():
    global mainFunction
    mainFunction = draw_main_menu


def draw_mods_menu(mc):
    scene.set2d()
    mods_menu.update(dt, host.mouse_pos, mc)
    mods_menu.draw()
    host.flip()


def show_shader_settings():
    global mainFunction
    mainFunction = draw_shader_settings_menu

def close_shader_settings():
    global mainFunction
    mainFunction = draw_settings_menu


def show_shaderpacks():
    global mainFunction
    shaderpack_menu.selected = settings.SHADERPACK
    shaderpack_menu.refresh()
    mainFunction = draw_shaderpacks_menu


def draw_shaderpacks_menu(mc):
    scene.set2d()
    shaderpack_menu.update(dt, host.mouse_pos, mc)
    shaderpack_menu.draw()
    host.flip()


def close_shaderpacks():
    global mainFunction
    mainFunction = draw_shader_settings_menu


def show_effects_settings():
    global mainFunction
    mainFunction = draw_effects_settings_menu


def close_effects_settings():
    global mainFunction
    mainFunction = draw_shader_settings_menu


def toggle_shaders():
    settings.set_shaders(not settings.SHADERS)
    scene.light.set_enabled(settings.SHADERS)

def toggle_player_shadows():
    settings.set_player_shadows(not settings.PLAYER_SHADOWS)

def toggle_leaves_sway():
    settings.set_leaves_sway(not settings.LEAVES_SWAY)

def cycle_visual_style():
    styles = ("original", "anime_illustration")
    current = styles.index(settings.VISUAL_STYLE)
    scene.visual_style_manager.set_active(styles[(current + 1) % len(styles)])

def toggle_anime_bloom():
    enabled = not settings.ANIME_BLOOM
    settings.set_anime_bloom(enabled)
    scene.visual_style_manager.set_bloom_enabled(enabled)

def cycle_shadow_quality():
    qualities = ("LOW", "MEDIUM", "HIGH")
    current = qualities.index(settings.SHADOW_QUALITY)
    quality = qualities[(current + 1) % len(qualities)]
    settings.set_shadow_quality(quality)
    scene.light.set_shadow_quality(quality)

def cycle_cloud_quality():
    qualities = ("LOW", "MEDIUM", "HIGH", "ULTRA", "INSANE")
    current = qualities.index(settings.CLOUD_QUALITY)
    quality = qualities[(current + 1) % len(qualities)]
    settings.set_cloud_quality(quality)
    scene.clouds.set_quality(quality)

def cycle_sky_quality():
    qualities = settings.VISUAL_QUALITY_LEVELS
    current = qualities.index(settings.SKY_QUALITY)
    quality = qualities[(current + 1) % len(qualities)]
    settings.set_sky_quality(quality)
    scene.night_sky.set_quality(quality)


def toggle_black_hole():
    enabled = not settings.BLACK_HOLE_ENABLED
    settings.set_black_hole_enabled(enabled)
    scene.night_sky.set_black_hole_enabled(enabled)


def cycle_water_visual_style():
    styles = settings.WATER_VISUAL_STYLES
    current = styles.index(settings.WATER_VISUAL_STYLE)
    style = styles[(current + 1) % len(styles)]
    settings.set_water_visual_style(style)
    scene.cubes.set_water_visuals(style=style)


def cycle_water_quality():
    qualities = settings.VISUAL_QUALITY_LEVELS
    current = qualities.index(settings.WATER_QUALITY)
    quality = qualities[(current + 1) % len(qualities)]
    settings.set_water_quality(quality)
    scene.cubes.set_water_visuals(quality=quality)


def toggle_anti_aliasing():
    enabled = not settings.ANTI_ALIASING
    if enabled:
        enabled = scene.setAntialiasing(True)
    else:
        scene.setAntialiasing(False)
    settings.set_anti_aliasing(enabled)

def toggle_dynamic_lighting():
    settings.set_dynamic_lighting(not settings.DYNAMIC_LIGHTING)

def cycle_difficulty():
    difficulties = ("PEACEFUL", "EASY", "NORMAL", "HARD")
    current = difficulties.index(settings.DIFFICULTY)
    settings.set_difficulty(difficulties[(current + 1) % len(difficulties)])


# ------------------------------------------------- video settings callbacks
def cycle_fx_bloom():
    settings.cycle_fx("bloom")


def cycle_fx_god_rays():
    settings.cycle_fx("god_rays")


def cycle_fx_vignette():
    settings.cycle_fx("vignette")


def cycle_fx_color_grading():
    settings.cycle_fx("color_grading")


def cycle_fx_depth_of_field():
    settings.cycle_fx("depth_of_field")


def cycle_fx_ambient_occlusion():
    settings.cycle_fx("ambient_occlusion")


def cycle_fx_underwater():
    settings.cycle_fx("underwater")


def cycle_fx_ambient_particles():
    settings.cycle_fx("ambient_particles")


def toggle_fx_baked_ao():
    """Toggle baked per-vertex AO and re-mesh every loaded chunk."""
    settings.set_baked_ao(not settings.FX_BAKED_AO)
    handler = getattr(scene, "cubes", None) if scene is not None else None
    if handler is not None:
        handler.remesh_all_chunks()
    gui.showText("Baked AO " + ("on" if settings.FX_BAKED_AO else "off"))


def _distant_horizon():
    return getattr(scene, "distant_terrain", None) if scene is not None else None


def apply_dh_settings():
    """Push the persisted Distant Horizons preferences onto the live mod."""
    horizon = _distant_horizon()
    if horizon is None:
        return
    horizon.enabled = settings.DH_ENABLED
    horizon.radius = settings.DH_DRAW_DISTANCE
    if hasattr(horizon, "detail"):
        horizon.detail = settings.DH_DETAIL


def toggle_dh():
    settings.set_dh_enabled(not settings.DH_ENABLED)
    horizon = _distant_horizon()
    if horizon is not None:
        horizon.enabled = settings.DH_ENABLED
    gui.showText("Distant Horizons " + ("on" if settings.DH_ENABLED else "off"))


def cycle_dh_distance():
    distance = settings.cycle_dh_draw_distance()
    horizon = _distant_horizon()
    if horizon is not None:
        horizon.radius = distance
    gui.showText(f"DH draw distance: {distance}")


def cycle_dh_detail():
    detail = settings.cycle_dh_detail()
    horizon = _distant_horizon()
    if horizon is not None and hasattr(horizon, "detail"):
        horizon.detail = detail
    gui.showText(f"DH detail: {detail}")


def dh_mod_enabled():
    manager = globals().get("mod_manager")
    return bool(manager.enabled.get("distanthorizons", False)) if manager else False


def toggle_dh_mod():
    manager = globals().get("mod_manager")
    if manager is None:
        gui.showText("Distant Horizons mod is unavailable")
        return
    try:
        operation = manager.set_enabled("distanthorizons", not dh_mod_enabled())
    except Exception:
        gui.showText("Distant Horizons mod is unavailable")
        return
    apply_dh_settings()
    gui.showText(getattr(operation, "message", "Distant Horizons mod toggled"))


def show_video_settings():
    global mainFunction
    mainFunction = draw_video_settings_menu


def close_video_settings():
    global mainFunction
    mainFunction = draw_settings_menu


def draw_video_settings_menu(mc):
    """Post-processing quality steps and Distant Horizons controls."""
    scene.set2d()
    background = gui.GUI_TEXTURES["options_background"]
    shade = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, background.width):
        for iy in range(0, scene.HEIGHT, background.height):
            gui.drawImage(background, ix, iy, layer=0)
            gui.drawImage(shade, ix, iy, layer=1)
    mp = host.mouse_pos
    drawInfoLabel(scene, "Video Settings", xx=scene.WIDTH // 2,
                  yy=scene.HEIGHT - 26, style=[('', '')], size=18,
                  anchor_x='center')
    effects = (
        (f"Bloom: {settings.FX_BLOOM}", cycle_fx_bloom),
        (f"God Rays: {settings.FX_GOD_RAYS}", cycle_fx_god_rays),
        (f"Vignette: {settings.FX_VIGNETTE}", cycle_fx_vignette),
        (f"Color Grading: {settings.FX_COLOR_GRADING}", cycle_fx_color_grading),
        (f"Depth of Field: {settings.FX_DEPTH_OF_FIELD}", cycle_fx_depth_of_field),
        (f"Ambient Occlusion: {settings.FX_AMBIENT_OCCLUSION}", cycle_fx_ambient_occlusion),
        (f"Baked AO: {'ON' if settings.FX_BAKED_AO else 'OFF'}", toggle_fx_baked_ao),
        (f"Underwater: {settings.FX_UNDERWATER}", cycle_fx_underwater),
        (f"Ambient Particles: {settings.FX_AMBIENT_PARTICLES}", cycle_fx_ambient_particles),
    )
    left_center = scene.WIDTH // 2 - 110
    for index, (text, callback) in enumerate(effects):
        button = Button(scene, text, 0, 0, text_x=left_center)
        button.setEvent(callback)
        button.x = left_center - button.button.width // 2
        # Nine rows at 30px keep the column clear of the Back button.
        button.y = scene.HEIGHT // 2 - 120 + index * 30
        button.update(mp, mc)
    right_center = scene.WIDTH // 2 + 110
    drawInfoLabel(scene, "Distant Horizons", xx=right_center,
                  yy=scene.HEIGHT // 2 - 145, style=[('', '')], size=12,
                  anchor_x='center')
    dh_options = (
        (f"Distant Horizons: {'ON' if settings.DH_ENABLED else 'OFF'}", toggle_dh),
        (f"Draw Distance: {settings.DH_DRAW_DISTANCE}", cycle_dh_distance),
        (f"Detail: {settings.DH_DETAIL}", cycle_dh_detail),
        (f"Mod: {'Enabled' if dh_mod_enabled() else 'Disabled'}", toggle_dh_mod),
    )
    for index, (text, callback) in enumerate(dh_options):
        button = Button(scene, text, 0, 0, text_x=right_center)
        button.setEvent(callback)
        button.x = right_center - button.button.width // 2
        button.y = scene.HEIGHT // 2 - 110 + index * 32
        button.update(mp, mc)
    drawInfoLabel(scene, "Distant Horizons renders LOD terrain past the chunk radius.",
                  xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2 + 120,
                  style=[('', '')], size=10, anchor_x='center')
    back_button = Button(scene, "Back", 0, 0)
    back_button.setEvent(close_video_settings)
    back_button.x = scene.WIDTH // 2 - back_button.button.width // 2
    back_button.y = scene.HEIGHT // 2 + 155
    back_button.update(mp, mc)
    host.flip()


def update_sound_volume(value):
    volume = max(0.0, min(1.0, float(value) / 100))
    sound.volume = volume
    sound.musicPlayer.set_volume(volume)
    settings.set_sound_volume(volume)


def update_mouse_sensitivity(value):
    """Persist the look sensitivity and apply it to the live player."""
    sensitivity = max(0.1, min(1.0, float(value) / 100))
    settings.set_mouse_sensitivity(sensitivity)
    player_ref = globals().get("player")
    if player_ref is not None:
        player_ref.mouse_sensitivity = sensitivity

def edit_panorama():
    global mainFunction
    mainFunction = draw_panorama_menu

def draw_command_function():
    global mainFunction
    mainFunction = draw_command

def close_settings():
    global mainFunction
    mainFunction = draw_main_menu

def start_new_game(entry=None):
    """Load the selected world, or allocate a fresh one without overwriting."""
    global mainFunction, active_world_path, active_world_name, pending_restore, pending_read, save_error
    pending_restore = None
    pending_read = None
    save_error = ''
    if entry is None:
        entry = world_library.create_world(
            "New World", translateSeed(seedEditArea.text.strip()),
        )
    active_world_path = entry.path
    active_world_name = entry.name
    os.makedirs(active_world_path, exist_ok=True)

    if entry.has_save:
        try:
            # Block insertion is advanced by gen_world in small batches; do not
            # freeze the world selector while unpickling a large save's cubes.
            pending_read = checkpoints.read(active_world_path)
        except (OSError, ValueError, TypeError, KeyError, pickle.UnpicklingError):
            logging.exception("Selected world could not be loaded: %s", active_world_path)
            return fail_world_load()
    else:
        seed = entry.seed if entry.seed is not None else translateSeed("")
        scene.worldGen = worldGenerator(scene, seed)
        for slot in player.inventory.inventory:
            player.inventory.inventory[slot] = ["", 0]
        player.inventory.durability.clear()
        player.inventory.draggingItem = []
        player.inventory.pending_returns = []

    log_deb("starting new game, hang on tight!")
    sound.musicPlayer.stop()
    sound.initMusic(True)
    mainFunction = gen_world
    return True

def pause():
    log_deb("pausing")
    global PAUSE, mainFunction
    PAUSE = not PAUSE
    scene.allowEvents["movePlayer"] = True
    scene.allowEvents["keyboardAndMouse"] = True
    mainFunction = pause_menu

def death_screen():
    global PAUSE, mainFunction
    # The death screen stops updateScene, so a modal left open would re-grab
    # allowEvents right after respawn and lock the player out of the game.
    close_active_windows()
    PAUSE = True
    scene.allowEvents["movePlayer"] = True
    scene.allowEvents["keyboardAndMouse"] = True
    mainFunction = draw_death_screen

def draw_command(mc):
    scene.set2d()
    mp = host.mouse_pos
    # Use the key symbols collected for this frame so text fields receive
    # characters rather than a polled boolean sequence.
    _keys = handler.keys
    commandEditArea.x = scene.WIDTH // 2 - (commandEditArea.bg.width // 2)
    commandEditArea.y = scene.HEIGHT // 2 - (commandEditArea.bg.height // 2)
    commandEditArea.update(mp, mc, _keys)
    host.flip()
    clock.tick(MAX_FPS)

def draw_panorama_menu(mc):
    def set_panorama(path):
        log_deb("changing panorama...")
        with open("assets/Minecraft/panorama.txt", "w", encoding="utf-8") as panorama_file:
            panorama_file.write(path)
        scene.loadPanoramaTextures()
        print("done")

    def cpt_16x():
        set_panorama("assets/Minecraft/textures/gui/title/background/16x/")

    def cpt_17x():
        set_panorama("assets/Minecraft/textures/gui/title/background/17x/")

    def cpt_120x():
        set_panorama("assets/Minecraft/textures/gui/title/background/120x/")

    def rp():
        set_panorama("gui/bg/")

    scene.set2d()
    tex = gui.GUI_TEXTURES["options_background"]
    tex2 = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, tex.width):
        for iy in range(0, scene.HEIGHT, tex.height):
            gui.drawImage(tex, ix, iy, layer=0)
            gui.drawImage(tex2, ix, iy, layer=1)
    mp = host.mouse_pos
    Pa1Button = Button(scene, "Mc 1.6.x Panorama", 0, 0, text_x=scene.WIDTH // 7)
    Pa1Button.setEvent(cpt_16x)
    Pa1Button.x = scene.WIDTH // 7 - (Pa1Button.button.width // 3.5)
    Pa1Button.y = scene.HEIGHT // 3 - (Pa1Button.button.height // 4) - 125
    Pa1Button.update(mp, mc)
    Pa2Button = Button(scene, "Mc 1.7.x Panorama", 0, 0, text_x=scene.WIDTH // 7)
    Pa2Button.setEvent(cpt_17x)
    Pa2Button.x = scene.WIDTH // 7 - (Pa2Button.button.width // 3.5)
    Pa2Button.y = scene.HEIGHT // 2.4 - (Pa2Button.button.height // 4) - 125
    Pa2Button.update(mp, mc)
    Pa3Button = Button(scene, "Mc 1.20.x Panorama", 0, 0, text_x=scene.WIDTH // 7)
    Pa3Button.setEvent(cpt_120x)
    Pa3Button.x = scene.WIDTH // 7 - (Pa3Button.button.width // 3.5)
    Pa3Button.y = scene.HEIGHT // 2 - (Pa3Button.button.height // 4) - 125
    Pa3Button.update(mp, mc)
    rstButton = Button(scene, "Reset Panorama", 0, 0)
    rstButton.setEvent(rp)
    rstButton.x = scene.WIDTH // 2 - (rstButton.button.width // 2)
    rstButton.y = scene.HEIGHT // 2 - (rstButton.button.height // 2) + 130
    rstButton.update(mp, mc)
    closeSettingsButton.x = scene.WIDTH // 2 - (closeSettingsButton.button.width // 2)
    closeSettingsButton.y = scene.HEIGHT // 2 - (closeSettingsButton.button.height // 2) + 180
    closeSettingsButton.update(mp, mc)
    host.flip()

def draw_settings_menu(mc):
    scene.set2d()
    tex = gui.GUI_TEXTURES["options_background"]
    tex2 = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, tex.width):
        for iy in range(0, scene.HEIGHT, tex.height):
            gui.drawImage(tex, ix, iy, layer=0)
            gui.drawImage(tex2, ix, iy, layer=1)
    mp = host.mouse_pos

    soundVolumeSliderBox.x = scene.WIDTH // 2 - (soundVolumeSliderBox.bg.width // 2) - 170
    soundVolumeSliderBox.y = scene.HEIGHT // 2 - (soundVolumeSliderBox.bg.height // 2) - 180
    soundVolumeSliderBox.update(mp)

    # Right column, below the Video Settings button: look sensitivity.
    mouseSensitivitySliderBox.x = (scene.WIDTH // 2
                                  - (mouseSensitivitySliderBox.bg.width // 2) + 170)
    mouseSensitivitySliderBox.y = scene.HEIGHT // 2 - (mouseSensitivitySliderBox.bg.height // 2) - 80
    mouseSensitivitySliderBox.update(mp)

    seedEditArea.x = scene.WIDTH // 2 - (seedEditArea.bg.width // 2) - 170
    seedEditArea.y = scene.HEIGHT // 2 - (seedEditArea.bg.height // 2) - 130
    seedEditArea.update(mp, mc, handler.keys)

    editPanoramaButton = Button(scene, translations['ed.pano'], 0, 0, text_x=scene.WIDTH // 2 - (400 // 2))
    editPanoramaButton.setEvent(edit_panorama)
    editPanoramaButton.x = scene.WIDTH // 2 - (editPanoramaButton.button.width // 2) - 170
    editPanoramaButton.y = scene.HEIGHT // 2 - (editPanoramaButton.button.height // 2) - 80
    editPanoramaButton.update(mp, mc)

    closeSettingsButton.x = scene.WIDTH // 2 - (closeSettingsButton.button.width // 2)
    closeSettingsButton.y = scene.HEIGHT // 2 - (closeSettingsButton.button.height // 2) + 160
    closeSettingsButton.update(mp, mc)

    lang_button = Button(scene, translations["gui.lang"], 0, 0, text_x=scene.WIDTH // 2 - (400 // 2))
    lang_button.setEvent(choose_langs)
    lang_button.x = scene.WIDTH // 2 - (lang_button.button.width // 2) - 170
    lang_button.y = scene.HEIGHT // 2 - (lang_button.button.height // 2) - 30
    lang_button.update(mp, mc)

    shader_settings_button = Button(
        scene, "Shader Settings...", 0, 0,
        text_x=scene.WIDTH // 2 - (400 // 2),
    )
    shader_settings_button.setEvent(show_shader_settings)
    shader_settings_button.x = scene.WIDTH // 2 - (shader_settings_button.button.width // 2) - 170
    shader_settings_button.y = scene.HEIGHT // 2 - (shader_settings_button.button.height // 2) + 20
    shader_settings_button.update(mp, mc)

    difficulty_button = Button(
        scene, f"Difficulty: {settings.DIFFICULTY.title()}", 0, 0,
        text_x=scene.WIDTH // 2 - (400 // 2),
    )
    difficulty_button.setEvent(cycle_difficulty)
    difficulty_button.x = scene.WIDTH // 2 - (difficulty_button.button.width // 2) - 170
    difficulty_button.y = scene.HEIGHT // 2 - (difficulty_button.button.height // 2) + 70
    difficulty_button.update(mp, mc)

    ui_settings_button = Button(
        scene, "UI Settings...", 0, 0,
        text_x=scene.WIDTH // 2 - (400 // 2) + 170,
    )
    ui_settings_button.setEvent(show_ui_settings)
    ui_settings_button.x = scene.WIDTH // 2 - (ui_settings_button.button.width // 2) + 170
    ui_settings_button.y = scene.HEIGHT // 2 - (ui_settings_button.button.height // 2) - 180
    ui_settings_button.update(mp, mc)

    video_settings_button = Button(
        scene, "Video Settings...", 0, 0,
        text_x=scene.WIDTH // 2 - (400 // 2) + 170,
    )
    video_settings_button.setEvent(show_video_settings)
    video_settings_button.x = scene.WIDTH // 2 - (video_settings_button.button.width // 2) + 170
    video_settings_button.y = scene.HEIGHT // 2 - (video_settings_button.button.height // 2) - 130
    video_settings_button.update(mp, mc)

    sound.musicPlayer.set_volume(soundVolumeSliderBox.val / 100)
    sound.volume = soundVolumeSliderBox.val / 100

    host.flip()

def draw_death_screen(mc):
    scene.set2d()
    bg = gui.GUI_TEXTURES["red"]
    gui.drawImage(bg, 0, 0, width=scene.WIDTH, height=scene.HEIGHT, layer=0)
    mp = host.mouse_pos
    drawInfoLabel(scene, translations["player dead"], xx=scene.WIDTH // 2,
                  yy=scene.HEIGHT - scene.HEIGHT // 4, style=[('', '')],
                  size=34, anchor_x='center')
    respawnButton.x = scene.WIDTH // 2 - (respawnButton.button.width // 2)
    respawnButton.y = scene.HEIGHT // 2 - (respawnButton.button.height // 2) - 50
    respawnButton.update(mp, mc)
    quitWorldButton.text = translations["death.titlescreen"]
    quitWorldButton.x = scene.WIDTH // 2 - (quitButton.button.width // 2)
    quitWorldButton.y = scene.HEIGHT // 2 - (quitButton.button.height // 2)
    quitWorldButton.update(mp, mc)
    host.flip()

def pause_menu(mc):
    scene.set2d()
    bg = gui.GUI_TEXTURES["black"]
    gui.drawImage(bg, 0, 0, width=scene.WIDTH, height=scene.HEIGHT, layer=0)
    mp = host.mouse_pos
    drawInfoLabel(scene, translations["game.menu"], xx=scene.WIDTH // 2, yy=scene.HEIGHT - scene.HEIGHT // 4,
                  style=[('', '')], size=12, anchor_x='center')
    resumeButton.x = scene.WIDTH // 2 - (resumeButton.button.width // 2)
    resumeButton.y = scene.HEIGHT // 2 - (resumeButton.button.height // 2) - 50
    resumeButton.update(mp, mc)
    quitWorldButton.text = translations["quit.title"]
    quitWorldButton.x = scene.WIDTH // 2 - (quitButton.button.width // 2)
    quitWorldButton.y = scene.HEIGHT // 2 - (quitButton.button.height // 2)
    quitWorldButton.update(mp, mc)
    if save_error: gui.renderer.text(save_error[:110],scene.WIDTH//2,40,size=10,anchor_x='center',layer=90)
    if save_error: gui.renderer.text(save_error[:110],scene.WIDTH//2,40,size=10,anchor_x='center',layer=90)
    host.flip()

def gen_world(mc):
    global IN_MENU, PAUSE, resizeEvent, pending_restore, pending_read
    gc_controller.collect_loading(0)
    scene.set2d()
    chunk_cnt = 64
    tex = gui.GUI_TEXTURES["options_background"]
    tex2 = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, tex.width):
        for iy in range(0, scene.HEIGHT, tex.height):
            gui.drawImage(tex, ix, iy, layer=0)
            gui.drawImage(tex2, ix, iy, layer=1)
    if pending_read is not None:
        if not pending_read.done():
            drawInfoLabel(scene,'Reading world checkpoint…',xx=scene.WIDTH//2,yy=scene.HEIGHT//2,style=[('','')],size=12,anchor_x='center')
            host.flip(); return
        try:
            pending_restore=WorldRestore(scene,pending_read.result())
        except Exception:
            logging.exception('Cannot read world %s',active_world_path)
            pending_read=None; fail_world_load(); return
        pending_read=None
    if pending_restore is not None:
        try:
            restored = False
            restore_deadline = time.perf_counter() + 0.012
            while not restored:
                restored = pending_restore.step(block_budget=256, lighting_budget=1)
                if restored or time.perf_counter() >= restore_deadline:
                    break
        except Exception:
            logging.exception("Selected world could not be restored: %s", active_world_path)
            pending_restore = None
            fail_world_load()
            return
        if not restored:
            proc = round(pending_restore.progress * 100)
            drawInfoLabel(scene, translations["load.world"], xx=scene.WIDTH // 2,
                          yy=scene.HEIGHT // 2, style=[('', '')], size=12, anchor_x='center')
            drawInfoLabel(scene, translations["gen.terrain"] + f" {proc}%...",
                          xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2 - 39,
                          style=[('', '')], size=12, anchor_x='center')
            host.flip()
            return
        pending_restore = None
        scene.worldGen.resumed_checkpoint = True
        logging.info("Restored saved world: %s", active_world_path)
    if getattr(scene.worldGen,'resumed_checkpoint',False): chunk_cnt=1
    needs_spawn = scene.startPlayerPos == [0, -9000, 0]
    if needs_spawn and scene.worldGen.generated_count == 0 and not getattr(scene.worldGen,'land_searched',False):
        # Center initial generation on dry terrain instead of generating an
        # ocean first and later falling back to a water spawn.
        land = scene.worldGen.find_land_column()
        if land is not None:
            player.position[0], player.position[2] = land
        scene.worldGen.land_searched=True
    under_player=scene.worldGen.column_origin(player.position[0],player.position[2])
    generated_before_update = scene.worldGen.generated_count >= chunk_cnt and under_player in scene.worldGen.generated_chunks
    if generated_before_update:
        # Stop expanding the initial radius and drain blocks already generated.
        scene.worldGen.genChunk(player, max_chunks_per_call=0, max_blocks_per_call=1024)
    else:
        scene.genWorld()
    mesh_center = (player.position if not needs_spawn else
                   [player.position[0], settings.SEA_LEVEL + settings.PLAYER_EYE_HEIGHT,
                    player.position[2]])
    # Commit lighting while the loading screen is visible.  Deferring hundreds
    # of commits until gameplay repeatedly dirties meshes and causes the first
    # in-game seconds to run at only a few frames per second.
    scene.light.update(dt)
    generated_enough = scene.worldGen.generated_count >= chunk_cnt and under_player in scene.worldGen.generated_chunks
    pending_blocks_ready = (
        not scene.worldGen.loading and not scene.worldGen.generating_chunks
    )
    lighting = scene.light.voxel_lighting
    lighting_ready = not (lighting.pending or lighting.scheduled or lighting.completed)
    if generated_enough and pending_blocks_ready and needs_spawn:
        # Never use the ocean as a fallback. If the initially loaded area is
        # all water, keep expanding it until a safe land column is available.
        spawn = scene.worldGen.find_safe_spawn(
            player.position[0], player.position[2], radius=96,
        )
        if spawn is not None:
            scene.startPlayerPos = list(spawn)
            player.position = list(spawn)
            player.lastPlayerPosOnGround = list(spawn)
            needs_spawn = False
        else:
            scene.genWorld()
    initial_chunks = scene.cubes.chunks_within_distance(
        player.position if not needs_spawn else mesh_center
    )
    loading_data_ready = (
        generated_enough and pending_blocks_ready and lighting_ready
        and not needs_spawn
    )
    if loading_data_ready:
        # Mesh only after generation and lighting stop invalidating sections.
        # Otherwise every small lighting commit can restart the same mesh and
        # multiply the total loading work by dozens of passes.
        scene.cubes.rebuild_dirty_chunks(
            mesh_center, max_rebuilds=4, cube_budget=512, time_budget=0.012
        )
    initial_meshes_ready = all(not chunk.dirty for chunk in initial_chunks)
    if loading_data_ready and initial_meshes_ready:
        # Spawn the streaming worker and collect the restored terrain graph
        # before the first interactive frame. quit_to_menu unfreezes on reset.
        scene.worldGen.genChunk(player, max_chunks_per_call=1, max_blocks_per_call=0)
        gc_controller.collect_loading(2, force=True)
        gc.freeze()
        scene.genTime = 2
        scene.worldGen.guard_unloaded=True
        checkpoints.entered()
        if getattr(scene.worldGen,'_used_backup',False): gui.showText('Recovered the previous world checkpoint from backup')
        IN_MENU = False
        PAUSE = False
    proc = min(100, round(scene.worldGen.generated_count * 100 / chunk_cnt))
    drawInfoLabel(scene, translations["load.world"], xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2, style=[('', '')],
                  size=12, anchor_x='center')
    drawInfoLabel(scene, translations["gen.terrain"] + f" {proc}%...", xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2 - 39,
                  style=[('', '')], size=12, anchor_x='center')
    host.flip()

def draw_main_menu(mc):
    global mainMenuRotation, IN_MENU, PAUSE
    mainMenuRotation[0] = 20 + math.sin(time.perf_counter() * 0.05) * 25
    mainMenuRotation[1] = (mainMenuRotation[1] - 2 * dt) % 360
    glFogfv(GL_FOG_COLOR, (GLfloat * 4)(0.5, 0.7, 1, 1))
    glFogf(GL_FOG_START, 0)
    glFogf(GL_FOG_END, 1000)
    scene.set3d()
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
    glLoadIdentity()
    glPushMatrix()
    glRotatef(mainMenuRotation[0], 1, 0, 0)
    glRotatef(mainMenuRotation[1], 0, 1, 0)
    glTranslatef(0, 0, 0)
    #scene.draw()
    scene.drawPanorama()
    glPopMatrix()
    scene.set2d()
    mp = host.mouse_pos
    tex = gui.GUI_TEXTURES["game_logo"]
    gui.drawImage(tex, scene.WIDTH // 2 - (tex.width // 2), scene.HEIGHT - tex.height - (scene.HEIGHT // 15), layer=10)
    drawInfoLabel(scene, f"Minecraft {MC_VERSION}", xx=10, yy=10, style=[('', '')], size=12)
    singleplayer_button.x = scene.WIDTH // 2 - (singleplayer_button.button.width // 2)
    singleplayer_button.y = scene.HEIGHT // 2 - (singleplayer_button.button.height // 2) - 25
    singleplayer_button.update(mp, mc)
    mods_button.x = scene.WIDTH // 2 - (mods_button.button.width // 2)
    mods_button.y = scene.HEIGHT // 2 - (mods_button.button.height // 2) + 55
    mods_button.update(mp, mc)
    optionsButton = Button(scene, translations["options"], 0, 0, button=gui.GUI_TEXTURES["button_bg_half"],
                           button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"],
                           text_x=scene.WIDTH // 2 - (200 // 2))
    optionsButton.setEvent(show_settings)
    optionsButton.x = scene.WIDTH // 2 - (optionsButton.button.width // 2) - 100
    optionsButton.y = scene.HEIGHT // 2 - (optionsButton.button.height // 2) + 125
    optionsButton.update(mp, mc)
    quitButton_ = Button(scene, translations["quit_game"], 0, 0, button=gui.GUI_TEXTURES["button_bg_half"],
                         button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"],
                         text_x=scene.WIDTH // 2 - (200 // 2) + 200)
    quitButton_.setEvent(quit_game)
    quitButton_.x = scene.WIDTH // 2 - (quitButton_.button.width // 2) + 100
    quitButton_.y = scene.HEIGHT // 2 - (quitButton_.button.height // 2) + 125
    quitButton_.update(mp, mc)
    lang_bb.x = scene.WIDTH // 2 - (optionsButton.button.width // 2) - 140
    lang_bb.y = scene.HEIGHT // 2 - (lang_bb.button.height // 2) + 125
    lang_bb.update(mp, mc)
    glPushMatrix()
    glTranslatef((scene.WIDTH // 2 + (tex.width // 2)) - 90, scene.HEIGHT - tex.height - (scene.HEIGHT // 15) + 15, 0.0)
    glRotatef(20.0, 0.0, 0.0, 1.0)
    var8 = 1.8 - abs(math.sin((getElpsTime() % 1000) / 1000.0 * math.pi * 2.0) * 0.1)
    var8 = var8 * 100.0 / ((24 * 12) + 32)
    drawInfoLabel(scene, splash, xx=1, yy=1, style=[('', '')], scale=var8, size=30, anchor_x='center',
                  label_color=(255, 255, 0), shadow_color=(63, 63, 0))
    glPopMatrix()
    host.flip()

def draw_ui_settings_menu(mc):
    """Choose the world selector's classic or animated modern presentation."""
    scene.set2d()
    background = gui.GUI_TEXTURES["options_background"]
    shade = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, background.width):
        for iy in range(0, scene.HEIGHT, background.height):
            gui.drawImage(background, ix, iy, layer=0)
            gui.drawImage(shade, ix, iy, layer=1)
    mp = host.mouse_pos
    drawInfoLabel(scene, "UI Settings", xx=scene.WIDTH // 2,
                  yy=scene.HEIGHT - 52, style=[('', '')], size=20,
                  anchor_x='center')
    style_name = "Minecraft" if settings.WORLD_MENU_STYLE == "minecraft" else "Modern"
    style_button = Button(scene, f"World Menu: {style_name}", 0, 0)
    style_button.setEvent(cycle_world_menu_style)
    style_button.x = scene.WIDTH // 2 - style_button.button.width // 2
    style_button.y = scene.HEIGHT // 2 - 60
    style_button.update(mp, mc)
    drawInfoLabel(scene, "Minecraft uses classic gray controls.\nModern uses a swift, animated theme.",
                  xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2 + 5,
                  style=[('', '')], size=11, anchor_x='center')
    back_button = Button(scene, "Back", 0, 0)
    back_button.setEvent(close_ui_settings)
    back_button.x = scene.WIDTH // 2 - back_button.button.width // 2
    back_button.y = scene.HEIGHT // 2 + 90
    back_button.update(mp, mc)
    host.flip()


def draw_effects_settings_menu(mc):
    """Tune the procedural celestial sky and water independently."""
    scene.set2d()
    background = gui.GUI_TEXTURES["options_background"]
    shade = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, background.width):
        for iy in range(0, scene.HEIGHT, background.height):
            gui.drawImage(background, ix, iy, layer=0)
            gui.drawImage(shade, ix, iy, layer=1)

    mp = host.mouse_pos
    drawInfoLabel(scene, "Sky & Water Settings", xx=scene.WIDTH // 2,
                  yy=scene.HEIGHT - 42, style=[('', '')], size=18,
                  anchor_x='center')
    options = (
        (f"Night Sky Quality: {settings.SKY_QUALITY}", cycle_sky_quality),
        (f"Black Hole: {'ON' if settings.BLACK_HOLE_ENABLED else 'OFF'}", toggle_black_hole),
        (f"Water Visuals: {settings.WATER_VISUAL_STYLE.title()}", cycle_water_visual_style),
        (f"Water Quality: {settings.WATER_QUALITY}", cycle_water_quality),
    )
    for index, (text, callback) in enumerate(options):
        button = Button(scene, text, 0, 0, text_x=scene.WIDTH // 2)
        button.setEvent(callback)
        button.x = scene.WIDTH // 2 - button.button.width // 2
        button.y = scene.HEIGHT // 2 - 105 + index * 52
        button.update(mp, mc)
    drawInfoLabel(
        scene, "POTATO saves GPU power; higher presets add detail and reflections.",
        xx=scene.WIDTH // 2, yy=scene.HEIGHT // 2 + 112,
        style=[('', '')], size=10, anchor_x='center',
    )
    back_button = Button(scene, "Back", 0, 0)
    back_button.setEvent(close_effects_settings)
    back_button.x = scene.WIDTH // 2 - back_button.button.width // 2
    back_button.y = scene.HEIGHT // 2 + 145
    back_button.update(mp, mc)
    host.flip()
    pyglet.gl.glViewport(0, 0, WIDTH, HEIGHT)


def draw_shader_settings_menu(mc):
    """Dedicated blank page for the Zentra shader controls."""
    scene.set2d()
    background = gui.GUI_TEXTURES["options_background"]
    shade = gui.GUI_TEXTURES["black"]
    for ix in range(0, scene.WIDTH, background.width):
        for iy in range(0, scene.HEIGHT, background.height):
            gui.drawImage(background, ix, iy, layer=0)
            gui.drawImage(shade, ix, iy, layer=1)

    mp = host.mouse_pos
    drawInfoLabel(scene, "Shader Settings", xx=scene.WIDTH // 2,
                  yy=scene.HEIGHT - 42, style=[('', '')], size=18,
                  anchor_x='center')

    logo = gui.GUI_TEXTURES.get("zentra")
    if logo is not None:
        logo_x = max(28, scene.WIDTH // 2 - 330)
        logo_y = scene.HEIGHT // 2 - logo.height // 2
        gui.drawImage(logo, logo_x, logo_y, layer=10)
        drawInfoLabel(scene, "Zentra teK", xx=logo_x + logo.width + 62,
                      yy=logo_y + logo.height // 2, style=[('', '')], size=16,
                      anchor_x='center')

    center_x = scene.WIDTH // 2 + 105
    button_x = center_x - 200
    options = (
        (f"Shaders: {'YES' if settings.SHADERS else 'NO'}", toggle_shaders),
        (f"Shadow Quality: {settings.SHADOW_QUALITY}", cycle_shadow_quality),
        (f"Cloud Quality: {settings.CLOUD_QUALITY}", cycle_cloud_quality),
        (f"Anti-Aliasing: {'YES' if settings.ANTI_ALIASING else 'NO'}", toggle_anti_aliasing),
        (f"Dynamic Lighting: {'YES' if settings.DYNAMIC_LIGHTING else 'NO'}", toggle_dynamic_lighting),
        (f"Player Shadows: {'YES' if settings.PLAYER_SHADOWS else 'NO'}", toggle_player_shadows),
        (f"Leaves Sway: {'YES' if settings.LEAVES_SWAY else 'NO'}", toggle_leaves_sway),
        ("Sky & Water Settings...", show_effects_settings),
    )
    for index, (text, callback) in enumerate(options):
        button = Button(scene, text, 0, 0, text_x=center_x)
        button.setEvent(callback)
        button.x = button_x
        button.y = scene.HEIGHT // 2 - 150 + index * 42
        button.update(mp, mc)

    # Additive style controls use the empty left column; existing controls do
    # not move and the original style remains the default.
    control_x = max(28, scene.WIDTH // 2 - 330)
    style_button = Button(
        scene, f"Visual: {'Original' if settings.VISUAL_STYLE == 'original' else 'Anime'}",
        0, 0, button=gui.GUI_TEXTURES["button_bg_half"],
        button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"], text_x=control_x + 100,
    )
    style_button.setEvent(cycle_visual_style)
    style_button.x = control_x
    style_button.y = scene.HEIGHT // 2 + 55
    style_button.update(mp, mc)
    bloom_button = Button(
        scene, f"Anime Bloom: {'ON' if settings.ANIME_BLOOM else 'OFF'}",
        0, 0, button=gui.GUI_TEXTURES["button_bg_half"],
        button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"], text_x=control_x + 100,
    )
    bloom_button.setEvent(toggle_anime_bloom)
    bloom_button.x = control_x
    bloom_button.y = scene.HEIGHT // 2 + 100
    bloom_button.update(mp, mc)
    shaderpack_button = Button(
        scene, "Shaderpacks...",
        0, 0, button=gui.GUI_TEXTURES["button_bg_half"],
        button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"], text_x=control_x + 100,
    )
    shaderpack_button.setEvent(show_shaderpacks)
    shaderpack_button.x = control_x
    shaderpack_button.y = scene.HEIGHT // 2 + 145
    shaderpack_button.update(mp, mc)

    back_button = Button(scene, "Back", 0, 0)
    back_button.setEvent(close_shader_settings)
    back_button.x = scene.WIDTH // 2 - back_button.button.width // 2
    back_button.y = scene.HEIGHT // 2 + 190
    back_button.update(mp, mc)

    host.flip()
    pyglet.gl.glViewport(0, 0, WIDTH, HEIGHT)

if settings.DEBUG:
    log_deb(f"PyOpenGL version: {OpenGL.__version__}")
    log_deb(f"PyOpenGL platform: {OpenGL.platform}")
    log_deb(f"Python Version:{sys.version}")
    log_deb(f"Python Platform:{sys.platform}")
    log_deb(f"Python Path:{sys.path}")
    log_deb(f"Python Executable:{sys.executable}")
    log_deb(f"PID process: {os.getpid()}")
    log_deb(f"PATH : {os.get_exec_path()}")

logging.info("Loading the game...")

resizeEvent = False
LAST_SAVED_RESOLUTION = [WIDTH, HEIGHT]
scene = None
# Assigned during startup once the player inventory exists; every reference
# below guards on None so menu/reset paths stay safe before it is set.
creative_inventory = None
host = create_host((WIDTH, HEIGHT))
host.resize_callback = on_host_resize
fullscreen = False

if settings.DEBUG:
    host.window.switch_to()
    log_deb(f"Pyglet version:{pyglet.version}")
    log_deb(f"Pyglet platform:{pyglet.compat_platform}")
    log_deb(f"Pyglet display driver:{pyglet.display.get_display()}")
    log_deb(f"Pyglet display info:{pyglet.display.get_display().get_default_screen()}")
    log_deb(f"Window size:{host.size}")
    log_deb(f"Window MSAA samples:{host.msaa_samples}")
    log_deb(f"PyOpenGL extensions: {OpenGL.GL.glGetString(OpenGL.GL.GL_EXTENSIONS)}")
    log_deb(f"PyOpenGL renderer: {OpenGL.GL.glGetString(OpenGL.GL.GL_RENDERER)}")
    log_deb(f"PyOpenGL vendor: {OpenGL.GL.glGetString(OpenGL.GL.GL_VENDOR)}")
    log_deb(f"PyOpenGL GL version: {OpenGL.GL.glGetString(OpenGL.GL.GL_VERSION)}")

glClearColor(1, 1, 1, 1)
glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
glLoadIdentity()
glMatrixMode(GL_PROJECTION)
glLoadIdentity()
gluOrtho2D(0, WIDTH, 0, HEIGHT)
logo = pyglet.resource.image("gui/mojang_studios.jpg")
logo_sprite = pyglet.sprite.Sprite(
    logo, WIDTH // 2 - (logo.width // 2), HEIGHT // 2 - (logo.height // 2)
)
logo_sprite.draw()
host.flip()

sound = Sound()


def approve_close():
    global exit_saved, PAUSE, mainFunction
    if not IN_MENU and not exit_saved and scene is not None and scene.player is not None:
        if not saveWorld(scene.worldGen,active_world_path,world_name=active_world_name):
            PAUSE=True; mainFunction=draw_death_screen if scene.player.playerDead else pause_menu
            return False
        exit_saved=True
    return True


def quit_game(*_args):
    """Save the active world, then release the single GL context and exit."""
    if not approve_close(): return False
    checkpoints.close()
    try:
        sound.shutdown()
    except Exception:
        logging.exception("Error while closing audio")
    try:
        shutdown_audio()
    except Exception:
        logging.exception("Error while shutting down the audio stub")
    try:
        if scene is not None:
            if scene.mod_loader is not None:
                scene.mod_loader.close()
            scene.close()
    except Exception:
        logging.exception("Error while releasing scene resources")
    host.close()
    pyglet.app.exit()
    sys.exit(0)


scene = Scene()
scene.host = host
gui = GUI(scene)
gui.enable_modern()
host.before_flip = gui.renderer.render
blockSound = BlockSound(scene)
player = Player(gl=scene)

player.position = [0, -9000, 0]

scene.blockSound = blockSound
scene.gui = gui
scene.sound = sound
scene.player = player

scene.deathScreen = death_screen
startup_progress = StartupProgress()
startup_screen = StartupScreen(scene, startup_progress)


def render_startup(fraction, stage, detail, activity=None):
    startup_progress.update(fraction, stage, detail, activity)
    scene.set2d()
    glClearColor(0.03, 0.05, 0.08, 1)
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
    startup_screen.draw(logo)
    host.flip()


def report_mod_progress(phase, mod_id, index, total):
    ranges = {
        "pre_init": (0.34, 0.55),
        "init": (0.75, 0.90),
        "post_init": (0.90, 0.99),
    }
    start, end = ranges[phase]
    completed = index + 1
    fraction = start + (end - start) * completed / max(1, total)
    label = phase.replace("_", " ").title()
    activity = f"{label}: {mod_id} ({completed}/{total})"
    render_startup(fraction, "Loading mods", activity, activity)


render_startup(0.05, "Initializing engine", "Creating the world renderer...")
scene.initScene()
render_startup(0.25, "Initializing engine", "Core resources ready")
logging.debug("Scene initialization complete")
# Touch mode is created after initScene() so player.inventory exists.  Pyglet
# exposes no raw finger events on Windows, so F10 or TOUCH_MODE enables it.
scene.touchControls = TouchControls(
    scene, player,
    is_gameplay=lambda: not PAUSE and not IN_MENU,
    pause_callback=pause,
)
host.touch_controls = scene.touchControls
render_startup(0.30, "Discovering mods", "Reading mod metadata...")
mod_manager = ModManager(
    gl=scene, sound=sound, settings=settings, player=player, gui=gui, gc=gc,
    mods_path=runtime_paths.mods_dir(),
    progress_callback=report_mod_progress,
)
ModLoader = mod_manager.loader
scene.mod_manager = mod_manager
scene.mod_loader = ModLoader
render_startup(0.34, "Loading mods", f"{len(mod_manager.infos)} mods discovered")
mod_manager.load_pre_init()
render_startup(0.58, "Preparing resources", "Registering silent sound tables...")
logging.info("setting player: happyleibniz")
logging.info("Setting up sound tables...")

# Audio is disabled in this build: the target environment blocks audio.  The
# tables below are still populated so the block/damage logic in BlockSound
# keeps its normal code paths and random selection, but every entry is a silent
# no-op -- no file is opened, decoded or verified, and pyglet.media is never
# imported.

def _list_sound_dir(directory):
    """List a sound directory, tolerating a build without it."""
    try:
        return os.listdir(directory)
    except (FileNotFoundError, NotADirectoryError):
        logging.debug("Sound directory missing, skipping: %s", directory)
        return []


def queue_sound(path):
    return load_sound(path)


sound.BLOCKS_SOUND["pickUp"] = queue_sound("sounds/pick.mp3")

sound.BLOCKS_SOUND["step"] = {}
for i in _list_sound_dir("sounds/step"):
    soundName = i.split(".")[0][:-1]
    if soundName not in sound.BLOCKS_SOUND["step"]:
        sound.BLOCKS_SOUND["step"][soundName] = []
    sound.BLOCKS_SOUND["step"][soundName].append(
        queue_sound("sounds/step/" + i)
    )
logging.debug("Registered %d step sound groups", len(sound.BLOCKS_SOUND["step"]))

sound.BLOCKS_SOUND["dig"] = {}
for i in _list_sound_dir("sounds/dig"):
    soundName = i.split(".")[0][:-1]
    if soundName not in sound.BLOCKS_SOUND["dig"]:
        sound.BLOCKS_SOUND["dig"][soundName] = []
    sound.BLOCKS_SOUND["dig"][soundName].append(queue_sound("sounds/dig/" + i))
logging.debug("Registered %d dig sound groups", len(sound.BLOCKS_SOUND["dig"]))

sound.BLOCKS_SOUND["explode"] = [
    queue_sound("sounds/explode/" + i)
    for i in _list_sound_dir("sounds/explode")
]
logging.debug("Registered %d explode sounds", len(sound.BLOCKS_SOUND["explode"]))

sound.SOUNDS["damage"] = {}
for i in _list_sound_dir("sounds/damage"):
    soundName = i.split(".")[0][:-1]
    if soundName not in sound.SOUNDS["damage"]:
        sound.SOUNDS["damage"][soundName] = []
    sound.SOUNDS["damage"][soundName].append(queue_sound("sounds/damage/" + i))
logging.debug("Registered %d damage sound groups", len(sound.SOUNDS["damage"]))

sound.SOUNDS["GUI"] = {}
for i in _list_sound_dir("sounds/gui"):
    soundName = i.split(".")[0][:-1]
    if soundName not in sound.SOUNDS["GUI"]:
        sound.SOUNDS["GUI"][soundName] = []
    sound.SOUNDS["GUI"][soundName].append(queue_sound("sounds/gui/" + i))
logging.debug("Registered %d GUI sound groups", len(sound.SOUNDS["GUI"]))

for i in _list_sound_dir("sounds/music/menu"):
    sound.MENU_MUSIC.append("sounds/music/menu/" + i)
for i in _list_sound_dir("sounds/music/game"):
    sound.MUSIC.append("sounds/music/game/" + i)
logging.debug(
    "Registered %d menu and %d game music tracks (not loaded: audio disabled)",
    len(sound.MENU_MUSIC), len(sound.MUSIC),
)
logging.debug("Audio disabled in this build; no sound is loaded or played")

render_startup(0.68, "Preparing resources", "Loading GUI textures...")
print("Loading GUI textures...")
logging.debug("Loading GUI textures...")
gui.loadTextures()

player.inventory.initWindow()
logging.debug("Player inventory window initialized")
# Creative palette shares the scene; it builds its full item list lazily on
# first show so startup does not pay for sorting every registry twice.
creative_inventory = CreativeInventory(scene)
creative_inventory.initWindow()
logging.debug("Creative inventory window initialized")
render_startup(0.75, "Loading mods", "Running initialization phases...")
mod_manager.load_remaining()
# Apply persisted Distant Horizons preferences to the live LOD renderer now
# that the mod (and its distant_terrain service) is loaded.
apply_dh_settings()
mods_menu = ModMenu(scene, mod_manager, on_back=close_mods)
shaderpack_menu = ShaderpackMenu(scene, on_back=close_shaderpacks)
world_menu = WorldMenu(
    scene, world_library, on_play=start_new_game, on_create=start_new_game,
    on_back=close_world_menu,
    style_provider=lambda: settings.WORLD_MENU_STYLE,
)
logging.debug("Mod loader initialization complete")

# Optional visual styles are initialized only after original scene resources,
# GUI textures and mods exist. Original remains the default and every anime
# subsystem independently falls back to the original on failure.
render_startup(0.99, "Finalizing", "Preparing menus and visual styles...")
style_manager = VisualStyleManager(scene, host)
scene.visual_style_manager = style_manager
if style_manager.get_active() == "anime_illustration":
    style_manager.initialize_anime()
startup_progress.complete()
render_startup(1.0, "Ready", "Loading complete")
host.before_flip = style_manager.before_flip
logging.debug("Visual style manager initialized: %s", style_manager.get_active())

debug_overlay = DebugOverlay(MC_VERSION)

print("Loading splashes...")
logging.debug("Loading splashes...")
splfile = open("gui/splashes.txt", "r", errors='replace')
splash = (splfile.read().split("\n"))
splash = splash[randint(0, len(splash) - 1)]
splfile.close()

sound.musicPlayer.play()
sound.musicPlayer.set_volume(sound.volume)

singleplayer_button = Button(scene, translations["singleplayer"], 0, 0)
mods_button = Button(scene, "Mods", 0, 0)
options_button = Button(
    scene, translations["options"], 0, 0,
    button=gui.GUI_TEXTURES["button_bg_half"],
    button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"],
)
quit_game_button = Button(
    scene, translations["quit_game"], 0, 0,
    button=gui.GUI_TEXTURES["button_bg_half"],
    button_hovered=gui.GUI_TEXTURES["button_bg_hover_half"],
)
quitButton = Button(scene, translations["quit_game"], 0, 0)
lang_bb = Button(scene, "", 0, 0, button=gui.GUI_TEXTURES['language'],
                 button_hovered=gui.GUI_TEXTURES['language_hover'])
singleplayer_button.setEvent(show_world_menu)
mods_button.setEvent(show_mods)
options_button.setEvent(show_settings)
quit_game_button.setEvent(quit_game)
quitButton.setEvent(quit_game)

closeSettingsButton = Button(scene, "Close", 0, 0)
soundVolumeSliderBox = Sliderbox(scene, translations["sound.volume"], 100, 0, 0)
soundVolumeSliderBox.val = round(settings.SOUND_VOLUME * 100)
soundVolumeSliderBox.setEvent(update_sound_volume)
mouseSensitivitySliderBox = Sliderbox(scene, "Mouse Sensitivity", 100, 0, 0)
mouseSensitivitySliderBox.val = round(settings.MOUSE_SENSITIVITY * 100)
mouseSensitivitySliderBox.setEvent(update_mouse_sensitivity)
seedEditArea = Editarea(scene, translations["World.Seed"], 0, 0)
commandEditArea = Editarea(scene, "Commands input here", 0, 0)

GAMEMODE_ALIASES = {
    "creative": "creative", "c": "creative", "1": "creative",
    "survival": "survival", "s": "survival", "0": "survival",
    "spectator": "spectator", "sp": "spectator", "3": "spectator",
}


def apply_gamemode(text):
    """``/gamemode <creative|survival|spectator>`` with numeric/short aliases."""
    parts = text.split()
    if len(parts) < 2:
        return False
    mode = GAMEMODE_ALIASES.get(parts[1].lower())
    if mode is None:
        return False
    player.is_creative = mode == "creative"
    player.is_spectator = mode == "spectator"
    # Leaving creative must close the palette and hand the cursor back.
    if not player.is_creative and creative_inventory is not None:
        if creative_inventory.visible:
            creative_inventory.window.destroyWindow()
    return True


def apply_weather_command(text):
    """``/weather <clear|rain|snow|thunder>`` drives the weather system."""
    weather = getattr(scene, "weather", None) if scene is not None else None
    if weather is None:
        return False
    words = text.split()
    if len(words) < 2:
        gui.showText(weather.describe())
        return True
    kind = weather.set_weather(words[1])
    if kind is None:
        gui.showText("Unknown weather '" + words[1] + "'; use clear, rain, snow or thunder")
    else:
        gui.showText("Weather: " + kind)
    return True


def dispatch_mod_command(words, raw):
    """Route an unrecognized command to the mods' command registry.

    Returns ``True`` when a mod handled it.  A handler exception is contained
    by :meth:`ModLoader.dispatch_command`, so a buggy mod command can never
    crash the command pipeline.
    """
    loader = getattr(scene, "mod_loader", None) if scene is not None else None
    if loader is None:
        return False
    try:
        return loader.dispatch_command(
            words[0], words[1:], raw, scene=scene, player=player,
        )
    except Exception:
        logging.exception("Mod command dispatch failed")
        return False


def process_command(command):
    text = command.strip()
    if text == "/clear":
        commandEditArea.text = ""
    elif text == "/exit":
        quit_game()
    elif text:
        words = text.split()
        if words and words[0].lower() == "/gamemode":
            apply_gamemode(text)
        elif words and words[0].lower() == "/weather":
            apply_weather_command(text)
        elif not dispatch_mod_command(words, text):
            # Tell the player instead of silently swallowing the typo.
            gui.showText("Unknown command: " + words[0])

commandEditArea.setEvent(process_command)
closeSettingsButton.setEvent(close_settings)

resumeButton = Button(scene, translations["backgame"], 0, 0)
quitWorldButton = Button(scene, translations["gui.qtt"], 0, 0)
resumeButton.setEvent(pause)
quitWorldButton.setEvent(quit_to_menu)

respawnButton = Button(scene, translations["respawn"], 0, 0)
respawnButton.setEvent(respawn)

print("Loading complete!")
logging.debug("Startup complete; entering the main loop")
mainMenuRotation = [20, 180]
mainFunction = draw_main_menu

# Keep the long-lived world/UI graph out of cyclic-GC scans. Reference counting
# still frees ordinary objects, while new cycles remain collectible.
gc_controller.collect_loading(2, force=True)
gc.freeze()

# Delta time variables
last_time = time.perf_counter()
last_caption_update = 0.0
first_frame_logged = False


class GameEventHandler:
    """Apply deterministic game actions to normalized pyglet events."""

    def __init__(self, host):
        self.host = host
        self.dt = 0.0
        self.keys = []
        self.mbclicked = None
        # Symbols currently held down.  The OS delivers a key-repeat press for
        # every frame a key stays down; action keys (Esc, E, F5, F11, P, Q,
        # spawn keys, ...) must fire once per physical press or they flicker.
        # Text fields still receive repeats through ``self.keys``.
        self._pressed_symbols = set()

    def begin_frame(self, dt):
        self.dt = dt
        self.keys = []
        self.mbclicked = None

    def on_focus_lost(self):
        # A held key never gets its release while the window is unfocused, so
        # forget the pressed set to avoid treating the next press as a repeat.
        self._pressed_symbols.clear()
        if not IN_MENU and not PAUSE and not player.playerDead:
            player.clear_look()
            pause()

    def on_key_press(self, symbol, modifiers):
        global fullscreen, WIDTH, HEIGHT, resizeEvent
        self.keys.append(symbol)
        repeat = symbol in self._pressed_symbols
        self._pressed_symbols.add(symbol)
        if repeat:
            return

        if symbol == key.F11:
            if not fullscreen:
                LAST_SAVED_RESOLUTION[:] = [scene.WIDTH, scene.HEIGHT]
                host.set_fullscreen(True)
                fullscreen = True
            else:
                host.set_fullscreen(False)
                host.set_size(*LAST_SAVED_RESOLUTION)
                fullscreen = False
            WIDTH, HEIGHT = host.size
            scene.resizeCGL(WIDTH, HEIGHT)
            resizeEvent = True
        if symbol == key.F10 and scene.touchControls is not None:
            scene.touchControls.toggle()

        if IN_MENU:
            return
        if symbol==key.F6:
            checkpoints.manual=True
            return
        if PAUSE:
            if symbol==key.ESCAPE and not player.playerDead: pause()
            return
        modal = getattr(scene,'active_modal',None)
        if not PAUSE and modal is not None and modal.visible:
            modal.handle_key(symbol,modifiers)
            return
        if not scene.allowEvents["keyboardAndMouse"]:
            return

        if not PAUSE and any(scene.mod_loader.post('game_key', scene=scene, symbol=symbol)):
            return
        if not PAUSE and symbol==key.SPACE: player.queue_jump()

        if symbol == key.ESCAPE:
            pause()
        if symbol == key.E:
            if getattr(player, "is_creative", False):
                creative_inventory.show()
            else:
                player.inventory.showWindow()
        if symbol == key._1:
            player.inventory.activeInventory = 0
        if symbol == key._2:
            player.inventory.activeInventory = 1
        if symbol == key._3:
            player.inventory.activeInventory = 2
        if symbol == key._4:
            player.inventory.activeInventory = 3
        if symbol == key._5:
            player.inventory.activeInventory = 4
        if symbol == key._6:
            player.inventory.activeInventory = 5
        if symbol == key._7:
            player.inventory.activeInventory = 6
        if symbol == key._8:
            player.inventory.activeInventory = 7
        if symbol == key._9:
            player.inventory.activeInventory = 8
        if symbol == key.F3:
            debug_overlay.toggle()
        if symbol == key.B and self.host.key_down(key.F3):
            scene.show_hitboxes = not scene.show_hitboxes
        if symbol == key.T and not IN_MENU:
            draw_command_function()
        if symbol == key.F4:
            # Quick "show my character" toggle: jump straight to the over-the-
            # shoulder third-person view (player + surroundings), or back to
            # first person. F5 still cycles through all three camera modes.
            player.cameraType = 2 if player.cameraType == 1 else 1
        if symbol == key.F5:
            player.cameraType += 1
            if player.cameraType > 3:
                player.cameraType = 1
        if symbol == key.Z:
            scene.spawn_random_entity()
        if symbol == key.C:
            scene.spawn_cow()
        if symbol == key.V:
            scene.spawn_sheep()
        if symbol == key.P:
            # legacy spectator toggle: keep the flags consistent with
            # /gamemode, otherwise a creative+spectator mix silently blocks
            # attacks (spectator wins) and leaves the palette flag set.
            player.is_spectator = not player.is_spectator
            if player.is_spectator:
                player.is_creative = False
                if creative_inventory is not None and creative_inventory.visible:
                    creative_inventory.window.destroyWindow()
        if symbol == key.L:
            player.give_debug_items()
        if symbol == key.Q:
            player.dropSelectedItem(bool(modifiers & key.MOD_CTRL))

    def on_key_release(self, symbol, modifiers):
        self._pressed_symbols.discard(symbol)

    def on_mouse_press(self, x, y, button, modifiers):
        self.mbclicked = button
        if IN_MENU:
            return
        if not scene.allowEvents["keyboardAndMouse"]:
            return
        if button in (2, 3):
            player.mouseEvent(button, self.dt)

    def on_mouse_release(self, x, y, button, modifiers):
        pass

    def on_mouse_motion(self, x, y, dx, dy):
        if PAUSE or IN_MENU:
            return
        can_look = (scene.allowEvents["keyboardAndMouse"] and
                    scene.allowEvents["movePlayer"] and
                    scene.allowEvents["grabMouse"])
        # Ignore mouse motion while a touch gesture owns the pointer, or the
        # camera would be rotated twice.
        touch_motion = (scene.touchControls is not None and
                        scene.touchControls.blocks_mouse)
        if can_look and not touch_motion:
            player.queue_look(dx / scene.view_zoom, dy / scene.view_zoom)

    def on_mouse_scroll(self, x, y, scroll_x, scroll_y):
        if not scroll_y:
            return
        button = 4 if scroll_y > 0 else 5
        self.mbclicked = button
        if not IN_MENU and not PAUSE and scene.mod_loader is not None:
            if any(scene.mod_loader.post('game_scroll', scene=scene, steps=int(scroll_y))):
                return
        # The creative palette owns the wheel while it is open. This runs after
        # the mod hooks (so JEI/mousetweaks still capture first) but before the
        # keyboardAndMouse gate, which the modal sets False exactly while open.
        if (creative_inventory is not None and creative_inventory.visible
                and not IN_MENU and not PAUSE):
            creative_inventory.cycle_page(-1 if scroll_y > 0 else 1)
            return
        if IN_MENU or not scene.allowEvents["keyboardAndMouse"]:
            return
        if button == 4:
            player.inventory.activeInventory -= 1
            if player.inventory.activeInventory < 0:
                player.inventory.activeInventory = 8
        else:
            player.inventory.activeInventory += 1
            if player.inventory.activeInventory > 8:
                player.inventory.activeInventory = 0
        slot = player.inventory.inventory[player.inventory.activeInventory]
        if slot[1]:
            gui.showText(slot[0])


handler = GameEventHandler(host)
host.event_handler = handler

host.confirm_close = approve_close
while not host.closed:
    # Calculate delta time
    current_time = time.perf_counter()
    dt = current_time - last_time
    last_time = current_time
    # Clamp dt to avoid physics explosion if game freezes
    if dt > 0.05:
        dt = 0.05

    pyglet.options['debug_gl'] = False
    if current_time - last_caption_update >= 0.25:
        host.set_caption(f"Minecraft {MC_VERSION} {clock.get_fps()}")
        last_caption_update = current_time
    handler.begin_frame(dt)
    host.pump()
    if host.closed:
        break

    mbclicked = handler.mbclicked
    keys = handler.keys
    mod_manager.update(dt)
    if not IN_MENU:
        notice=checkpoints.tick(active_world_path,scene.worldGen,scene,active_world_name)
        if notice:
            save_error=notice if notice.startswith('Save failed') else ''
            gui.showText(notice)
    gui.update_animations(
        dt, mainFunction.__name__ if (IN_MENU or PAUSE) else "gameplay",
    )

    gameplay_input = (not PAUSE and not IN_MENU and
                      scene.allowEvents["keyboardAndMouse"] and
                      scene.allowEvents["movePlayer"])
    if gameplay_input:
        mouse_left = bool(host.mouse_buttons[0])
        touch_controls = scene.touchControls
        # A touch gesture can leave the left mouse button "pressed" while a
        # finger drags to look, which would break blocks unintentionally.
        if touch_controls is not None and touch_controls.blocks_mouse:
            mouse_left = False
        touch_break = bool(touch_controls is not None and
                           touch_controls.break_held)
        player.mouseEvent(1 if (mouse_left or touch_break) else -1, dt)

    touch_controls = scene.touchControls
    touch_mode = bool(touch_controls is not None and touch_controls.enabled)
    if touch_mode:
        # Do not grab the cursor: the touchscreen must be able to drive the
        # modal inventory via the normal mouse path.
        grab_mouse = False
    else:
        grab_mouse = (gameplay_input and scene.allowEvents["grabMouse"] and
                      host.focused)
    # set_exclusive_mouse returns the state actually in effect.  If raw input
    # is unavailable, keep the normal cursor visible and use motion deltas.
    grab_mouse = host.set_exclusive_mouse(grab_mouse)
    hide_touch_cursor = (touch_mode and not PAUSE and not IN_MENU and
                         not (touch_controls is not None and
                              touch_controls.gui_open))
    if hide_touch_cursor:
        host.set_mouse_visible(False)
    else:
        host.set_mouse_visible(not grab_mouse)

    if IN_MENU:
        if not first_frame_logged:
            first_frame_started = time.perf_counter()
        mainFunction(mbclicked)
        if not first_frame_logged:
            logging.debug(
                "First menu frame took %.2f s",
                time.perf_counter() - first_frame_started,
            )
            first_frame_logged = True

    if not PAUSE:
        sound.playMusic()
        if scene.allowEvents["showCrosshair"]:
            gui.shows["crosshair"][1] = (scene.WIDTH // 2 - 9, scene.HEIGHT // 2 - 9)
        else:
            gui.shows["crosshair"][1] = (-100, -100)
        # pyglet exclusive mouse supplies raw deltas; no recentering is needed.
        # Automatic cyclic GC is suspended only for this intensive world/render
        # section and is restored immediately afterward, including on failure.
        with gc_controller.render_tick():
            scene.updateScene(dt)
        if not style_manager.draw_hud():
            player.inventory.draw()
            gui.update()

        # Draw the touch overlay last so it sits above the 3D world and HUD.
        # It is positioned away from the hotbar/hearts and hides itself while
        # the inventory or a mod GUI is open.
        if scene.touchControls is not None:
            scene.touchControls.render()

        debug_overlay.draw(scene, clock.get_fps())
        if checkpoints.job or save_error:
            label='Save failed · F6 to retry' if save_error else 'Saving world…'
            gui.renderer.text(label,scene.WIDTH-10,scene.HEIGHT-18,size=10,anchor_x='right',layer=90)
        host.flip()
    elif PAUSE and not IN_MENU:
        scene.allowEvents["movePlayer"] = False
        scene.allowEvents["keyboardAndMouse"] = False
        if scene.allowEvents["showCrosshair"]:
            gui.shows["crosshair"][1] = (scene.WIDTH // 2 - 9, scene.HEIGHT // 2 - 9)
        else:
            gui.shows["crosshair"][1] = (-100, -100)
        scene.drawPaused()
        if not style_manager.draw_hud():
            player.inventory.draw()
            gui.update()
        mainFunction(mbclicked)

    # Menus and the pause screen were running uncapped. Pace the whole loop,
    # including the loading UI; don't spend a full core on an unfocused window.
    clock.tick(15 if not host.focused else min(MAX_FPS or 60,60) if IN_MENU or PAUSE else MAX_FPS)

# Clean shutdown: close audio (a no-op in this build), then destroy the single
# GL context.
quit_game()

