"""Shared real-world harness for the additive visual-style test phases."""

import gc

from rendering.visual_styles import VisualStyleManager
from tests.world_harness import close_world, create_world


def create_style_world(host, *, scene=None, world=False, postprocess=False, hud=False):
    """Build the deterministic generated world and selected additive layers."""
    # Finalize stale pyglet batch/VAO owners between frames, never during a
    # benchmark. This keeps deferred destructor GL calls out of later passes.
    gc.collect()
    scene = create_world(host) if scene is None else scene
    manager = VisualStyleManager(scene, host)
    scene.visual_style_manager = manager
    host.before_flip = manager.before_flip
    initializers = (
        (world, manager.initialize_world, "world"),
        (postprocess, manager.initialize_postprocess, "postprocess"),
        (hud, manager.initialize_hud, "HUD"),
    )
    for requested, initialize, label in initializers:
        if requested and not initialize():
            manager.close()
            close_world(scene)
            raise AssertionError(f"Anime {label} failed to initialize on the test GL context")
    manager.set_active("original", persist=False)
    return scene, manager


def draw_style_frame(scene, dt=0.0, flip=False):
    """Match the launcher's gameplay world/HUD/final-UI order exactly."""
    scene.updateScene(dt)
    manager = scene.visual_style_manager
    if not manager.draw_hud():
        scene.player.inventory.draw()
        scene.gui.update()
    if flip:
        scene.host.flip()
    else:
        manager.before_flip()


def close_style_world(scene):
    """Release additive GL resources before the shared original world."""
    manager = getattr(scene, "visual_style_manager", None)
    if manager is not None:
        manager.close()
        scene.visual_style_manager = None
    scene.host.before_flip = scene.gui.renderer.render
    close_world(scene)
    gc.collect()
