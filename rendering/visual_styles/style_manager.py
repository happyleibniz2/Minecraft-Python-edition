"""Selectable, reversible dispatch between original and anime rendering."""

import logging

import settings
from rendering.visual_styles.gl_utils import preserve_vertex_array_state
from rendering.visual_styles.original_style import OriginalStyle


class VisualStyleManager:
    """Own optional anime systems without replacing original resources.

    Until ``initialize_*`` is called, both names deliberately use the original
    passthrough. This is also the graceful fallback when a shader or asset is
    unavailable on the current context.
    """

    VALID_STYLES = ("original", "anime_illustration")

    def __init__(self, scene, host=None):
        self.scene = scene
        self.host = host
        self.original = OriginalStyle(scene)
        self.active = "original"
        self.world_renderer = None
        self.postprocess = None
        self.anime_hud = None
        self.set_active(getattr(settings, "VISUAL_STYLE", "original"), persist=False)

    def get_active(self):
        return self.active

    def set_active(self, name, persist=True):
        name = str(name)
        if name not in self.VALID_STYLES:
            logging.warning("Invalid visual style %r; using 'original'", name)
            name = "original"
        if self.active != name and self.anime_hud is not None:
            self.anime_hud.clear()
        self.active = name
        if persist:
            settings.set_visual_style(name)
            if name == "anime_illustration":
                self.initialize_anime()
        return self.active

    def initialize_world(self):
        if self.world_renderer is not None:
            return True
        try:
            from rendering.visual_styles.anime_world import AnimeWorldRenderer
            with preserve_vertex_array_state():
                self.world_renderer = AnimeWorldRenderer(self.scene, self)
            return True
        except Exception:
            logging.exception("Anime world renderer unavailable; using original world")
            self.world_renderer = None
            return False

    def initialize_postprocess(self):
        if self.postprocess is not None:
            return self.postprocess.available
        try:
            from rendering.visual_styles.anime_postprocess import AnimePostprocess
            with preserve_vertex_array_state():
                self.postprocess = AnimePostprocess(self.scene)
            return self.postprocess.available
        except Exception:
            logging.exception("Anime post-processing unavailable; using direct output")
            self.postprocess = None
            return False

    def initialize_hud(self):
        if self.anime_hud is not None:
            return True
        try:
            from rendering.visual_styles.anime_hud import AnimeHUD
            with preserve_vertex_array_state():
                self.anime_hud = AnimeHUD(self.scene)
            return True
        except Exception:
            logging.exception("Anime HUD unavailable; using original HUD")
            self.anime_hud = None
            return False

    def initialize_anime(self):
        """Initialize every optional layer; failures disable only that layer."""
        world = self.initialize_world()
        post = self.initialize_postprocess()
        hud = self.initialize_hud()
        return world and post and hud

    def get_shader(self, name):
        if self.active == "anime_illustration":
            if name == "world" and self.world_renderer is not None:
                return self.world_renderer.program
            if name.startswith("post/") and self.postprocess is not None:
                return self.postprocess.programs.get(name[5:])
            if name == "ui/panel" and self.anime_hud is not None:
                return self.anime_hud.program
        return self.original.get_shader(name)

    def get_texture(self, name):
        if self.active == "anime_illustration" and self.anime_hud is not None:
            if name.startswith("anime/"):
                return self.anime_hud.textures.get(name[6:])
        return self.original.get_texture(name)

    def apply_postprocess(self, framebuffer=None):
        if self.active == "anime_illustration" and self.postprocess is not None:
            return self.postprocess.apply_postprocess(framebuffer)
        return self.original.apply_postprocess(framebuffer)

    def render_scene(self, scene, dt=0.0):
        if self.active == "anime_illustration" and self.world_renderer is not None:
            return self.world_renderer.render_scene(dt)
        return self.original.render_scene(scene, dt)

    def draw_hud(self):
        if self.active == "anime_illustration" and self.anime_hud is not None:
            self.anime_hud.draw_hud()
            return True
        return self.original.draw_hud()

    def draw_modal_panel(self, win, origin_x, origin_y):
        if self.active == "anime_illustration" and self.anime_hud is not None:
            return self.anime_hud.draw_modal_panel(win, origin_x, origin_y)
        return self.original.draw_modal_panel(win, origin_x, origin_y)

    def before_flip(self):
        if self.active == "anime_illustration" and self.anime_hud is not None:
            self.anime_hud.render()
        gui = getattr(self.scene, "gui", None)
        if gui is not None and getattr(gui, "modern", False):
            gui.draw_modern_effects()
        return self.original.before_flip()

    def resize(self, width, height):
        if self.postprocess is not None:
            self.postprocess.resize(width, height)

    def set_bloom_enabled(self, enabled):
        if self.postprocess is not None:
            self.postprocess.uniforms["u_bloom_enabled"] = bool(enabled)

    def close(self):
        for resource in (self.world_renderer, self.postprocess, self.anime_hud):
            if resource is not None and hasattr(resource, "close"):
                resource.close()
        self.world_renderer = None
        self.postprocess = None
        self.anime_hud = None
