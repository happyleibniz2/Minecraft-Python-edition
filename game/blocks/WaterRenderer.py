"""Water-pass uniforms and screen-space reflection capture."""

from OpenGL.GL import *

import settings


class WaterRenderer:
    # quality level, wave amplitude, reflection strength, splash multiplier
    QUALITY_PRESETS = {
        "POTATO": (0, 0.000, 0.00, 0.35),
        "LOW": (1, 0.018, 0.12, 0.50),
        "NORMAL": (2, 0.032, 0.22, 0.75),
        "HIGH": (3, 0.046, 0.34, 1.00),
        "ULTRA": (4, 0.060, 0.45, 1.25),
        "MAX": (5, 0.076, 0.56, 1.60),
        "I PAID FOR MY GPU!!!": (6, 0.092, 0.66, 2.00),
    }

    def __init__(self, scene):
        self.scene = scene
        self.visual_style = settings.validate_water_visual_style(settings.WATER_VISUAL_STYLE)
        self.quality = settings.validate_visual_quality(settings.WATER_QUALITY)
        self.reflection_texture = 0
        self.reflection_size = (0, 0)
        self._previous_reflection_binding = 0
        self._active = False

    @property
    def preset(self):
        return self.QUALITY_PRESETS[self.quality]

    @property
    def splash_multiplier(self):
        return self.preset[3]

    def set_visual_style(self, style):
        self.visual_style = settings.validate_water_visual_style(style)
        return self.visual_style

    def set_quality(self, quality):
        self.quality = settings.validate_visual_quality(quality)
        return self.quality

    def _ensure_reflection_texture(self, width, height):
        if not self.reflection_texture:
            self.reflection_texture = int(glGenTextures(1))
        # Unit 2 is restored after every pass, so rebinding is required even
        # when the already-allocated texture has the correct dimensions.
        glBindTexture(GL_TEXTURE_2D, self.reflection_texture)
        if self.reflection_size == (width, height):
            return
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glTexImage2D(
            GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0,
            GL_RGBA, GL_UNSIGNED_BYTE, None,
        )
        self.reflection_size = (width, height)

    def begin(self, visible_chunks):
        """Capture opaque sky/terrain and enable the active water style."""
        light = getattr(self.scene, "light", None)
        has_water = any(chunk.water_batch.vertex_lists for chunk in visible_chunks)
        if (not has_water or light is None or not getattr(light, "enabled", False)
                or not getattr(light, "shader", 0)):
            return False

        style_index = {"MINECRAFT": 0, "REALISTIC": 1, "ANIME": 2}[self.visual_style]
        level, amplitude, reflection, _splash = self.preset
        reflection_captured = False
        self._active = True
        if style_index and reflection > 0.0:
            width = max(1, int(self.scene.WIDTH))
            height = max(1, int(self.scene.HEIGHT))
            previous_active = glGetIntegerv(GL_ACTIVE_TEXTURE)
            glActiveTexture(GL_TEXTURE2)
            self._previous_reflection_binding = glGetIntegerv(GL_TEXTURE_BINDING_2D)
            self._ensure_reflection_texture(width, height)
            # The opaque world and sky have already been drawn. Copying the
            # active target also works with the anime renderer's scene FBO.
            glCopyTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 0, 0, width, height)
            glActiveTexture(previous_active)
            reflection_captured = True

        light.set_water_pass(
            style_index, level, amplitude,
            reflection if reflection_captured else 0.0,
            self.reflection_size,
        )
        return True

    def end(self):
        if not self._active:
            return
        light = getattr(self.scene, "light", None)
        if light is not None and getattr(light, "shader", 0):
            light.set_water_pass(0, 0, 0.0, 0.0, (0, 0))
        glActiveTexture(GL_TEXTURE2)
        glBindTexture(GL_TEXTURE_2D, self._previous_reflection_binding)
        glActiveTexture(GL_TEXTURE0)
        self._previous_reflection_binding = 0
        self._active = False

    def close(self):
        if self.reflection_texture:
            try:
                glDeleteTextures([self.reflection_texture])
            except Exception:
                pass
        self.reflection_texture = 0
        self.reflection_size = (0, 0)
        self._active = False
