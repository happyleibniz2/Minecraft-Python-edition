"""Passive mob backed by a shared, voxel-normalized FBX asset."""

import os

import pyglet

pyglet.options["shadow_window"] = False
pyglet.options["audio"] = ("silent",)

from game.entity.PassiveMob import PassiveMob


_SHARED_RENDERER = None
_SHARED_CONTEXT = None


def get_shared_fbx_renderer():
    """Return one renderer per GL context, never one renderer per mob."""
    # Registering a factory or loading geometry on the CPU needs no display.
    from game.renderer.fbx_renderer import FBXRenderer
    global _SHARED_RENDERER, _SHARED_CONTEXT
    context = pyglet.gl.current_context
    if context is None:
        raise RuntimeError("FBX mobs require a current OpenGL context")
    if _SHARED_RENDERER is None or context is not _SHARED_CONTEXT:
        # A destroyed context owns and releases the old GPU resources.  Trying
        # to delete those numeric IDs in a new context would be invalid.
        _SHARED_RENDERER = FBXRenderer()
        _SHARED_CONTEXT = context
    return _SHARED_RENDERER


class FBXMob(PassiveMob):
    """A wandering character using one cached indexed VertexList draw."""

    TEXTURE_PATH = ""  # PassiveMob must not decode its legacy image texture.
    GROUND_OFFSET = -1.25
    WANDER_SPEED = 0.55

    def __init__(self, gl, model_path, entity_id="fbx_mob", target_height=1.8,
                 scale=1.0, renderer=None):
        self.model_path = os.fspath(model_path)
        self.entity_id = str(entity_id)
        self.target_height = float(target_height)
        self.model_scale = max(0.8, min(1.2, float(scale)))
        self.fbx_renderer = renderer
        self.asset = None
        super().__init__(gl)
        bounds = self.asset.bounding_box
        self.height = bounds[4] - bounds[1]
        horizontal_size = max(bounds[3] - bounds[0], bounds[5] - bounds[2])
        self.width = max(0.6, min(1.2, horizontal_size))

    def _load_textures(self):
        # Name retained for PassiveMob construction.  Only FBX geometry and a
        # generated in-memory placeholder are used; no image file is opened.
        if self.fbx_renderer is None:
            self.fbx_renderer = get_shared_fbx_renderer()
        self.asset = self.fbx_renderer.load(
            self.model_path,
            target_height=self.target_height,
            scale=self.model_scale,
        )

    def render(self, dt):
        if self.is_dead or self.asset is None:
            return
        self.fbx_renderer.draw_at(
            self.asset,
            self.position[0],
            self.position[1] + self.GROUND_OFFSET,
            self.position[2],
            yaw=self.rotation[1] + 180.0,
        )

    def get_visibility_bounds(self):
        """Conservative rotation-aware bounds without the legacy 3-block pad."""
        if self.asset is None:
            return super().get_visibility_bounds()
        bounds = self.asset.bounding_box
        radius_x = max(abs(bounds[0]), abs(bounds[3]))
        radius_z = max(abs(bounds[2]), abs(bounds[5]))
        radius = (radius_x * radius_x + radius_z * radius_z) ** 0.5
        x, y, z = self.position
        y += self.GROUND_OFFSET
        return (
            x - radius, y + bounds[1], z - radius,
            x + radius, y + bounds[4], z + radius,
        )

    def _draw_parts(self):
        # Required only by PassiveMob's legacy cube renderer, which is bypassed.
        return None
