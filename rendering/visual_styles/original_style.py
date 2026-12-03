"""Passthrough implementation of the game's original visual style."""

import logging


class OriginalStyle:
    """Resolve original resources lazily so Scene.resetScene() stays safe."""

    name = "original"

    def __init__(self, scene):
        self.scene = scene

    def get_shader(self, name):
        if name == "world":
            return getattr(getattr(self.scene, "light", None), "shader", None)
        if name == "clouds":
            return getattr(getattr(self.scene, "clouds", None), "volume_shader", None)
        logging.warning("Unknown original shader %r; returning None", name)
        return None

    def get_texture(self, name):
        if name.startswith("gui/"):
            gui = getattr(self.scene, "gui", None)
            textures = getattr(gui, "GUI_TEXTURES", {})
            return textures.get(name[4:])
        texture = getattr(self.scene, "texture", {}).get(name)
        if texture is None:
            logging.warning("Unknown original texture %r; returning None", name)
        return texture

    def apply_postprocess(self, framebuffer=None):
        """The original path has no scene-color FBO or post-processing."""
        return False

    def render_scene(self, scene, dt=0.0):
        """Returning False tells the unmodified Scene.draw() path to continue."""
        return False

    def draw_hud(self):
        """Returning False keeps Inventory.draw() and GUI.update() unchanged."""
        return False

    def draw_modal_panel(self, win, origin_x, origin_y):
        return False

    def before_flip(self):
        renderer = getattr(getattr(self.scene, "gui", None), "renderer", None)
        if renderer is not None:
            return renderer.render()
        return False

    def resize(self, width, height):
        return False
