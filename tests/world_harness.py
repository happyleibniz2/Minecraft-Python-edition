"""Construct a small real generated world without entering the game launcher."""

from types import SimpleNamespace

import settings
from game.Scene import Scene
from game.GUI.GUI import GUI
from game.blocks.Water import AnimatedTextureGroup
from game.entity.Player import Player
from game.entity.CreativeInventory import CreativeInventory
from game.sound.Sound import Sound
from game.world.worldGenerator import worldGenerator

_ORIGINAL_WATER_CLOCK = AnimatedTextureGroup.clock


def _silent_blocksound(scene):
    return SimpleNamespace(
        pickUpAlreadyPlayed=False,
        playStepSound=lambda *args, **kwargs: None,
        playBlockSound=lambda *args, **kwargs: None,
        damageByBlock=lambda *args, **kwargs: None,
        playBoomSound=lambda *args, **kwargs: None,
        playPickUpSound=lambda *args, **kwargs: None,
    )


def create_world(host, seed=1337, chunks=9):
    # Freeze animated water frames so repeated renders are pixel-identical.
    AnimatedTextureGroup.clock = staticmethod(lambda: 0.0)
    settings.SHADERS = True
    settings.SHADOW_QUALITY = "LOW"
    settings.CLOUD_QUALITY = "LOW"
    settings.SKY_QUALITY = "POTATO"
    settings.WATER_QUALITY = "LOW"
    settings.WATER_VISUAL_STYLE = "REALISTIC"
    scene = Scene()
    scene.host = host
    scene.WIDTH, scene.HEIGHT = host.size
    scene.sound = Sound()
    scene.gui = GUI(scene)
    scene.player = Player(gl=scene)
    scene.blockSound = _silent_blocksound(scene)
    scene.deathScreen = lambda: None
    scene.gui.loadTextures()
    scene.initScene()
    scene.player.inventory.initWindow()
    scene.creative_inventory = CreativeInventory(scene)
    scene.creative_inventory.initWindow()
    host.before_flip = scene.gui.renderer.render

    scene.worldGen = worldGenerator(scene, seed=seed)
    scene.worldGen._parallel_failed = True  # deterministic in-process test path
    scene.worldGen._gen_fast_sequential(chunks)
    scene.genTime = 10 ** 9  # do not expand the fixture during frame benchmarks
    spawn = scene.worldGen.find_safe_spawn(0, 0, radius=12, allow_water=True)
    if spawn is None:
        raise AssertionError("Generated fixture has no safe spawn")
    scene.startPlayerPos = list(spawn)
    scene.player.position = list(spawn)
    scene.player.lastPlayerPosOnGround = list(spawn)
    scene.player.hp = 20
    scene.player.spawn_protection = 0
    scene.player.rotation = [-12, 0]
    # HUD hearts bob once per draw call, independently of dt.  Freeze the
    # animation so shader/style round-trip tests compare identical frames.
    scene.player.inventory.heartAnimation = [[0, "-", 0.0] for _ in range(10)]

    # Freeze asynchronous lighting at a deterministic boundary. Otherwise a
    # worker commit can rebuild a chunk between the two images being compared
    # (or in the middle of a frame-time benchmark).
    if not scene.light.voxel_lighting.flush(timeout=10.0):
        raise AssertionError("Generated fixture lighting did not settle")

    # Finish all mesh work before timing steady-state frames.
    for _ in range(100):
        dirty = [chunk for chunk in scene.cubes.render_chunks.values() if chunk.dirty]
        if not dirty:
            break
        scene.cubes.rebuild_dirty_chunks(
            scene.player.position, max_rebuilds=1000,
            cube_budget=100000, time_budget=0,
        )
    if any(chunk.dirty for chunk in scene.cubes.render_chunks.values()):
        raise AssertionError("Generated fixture meshes did not finish rebuilding")
    return scene


def draw_world(scene, dt=0.0, flip=True):
    scene.updateScene(dt)
    scene.player.inventory.draw()
    scene.gui.update()
    if flip:
        scene.host.flip()
    else:
        scene.gui.renderer.render()


def close_world(scene):
    AnimatedTextureGroup.clock = staticmethod(_ORIGINAL_WATER_CLOCK)
    scene.close()
