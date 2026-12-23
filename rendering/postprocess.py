"""Style-independent post-processing for the original (default) render path.

The anime style ships its own bloom/grading pipeline; this module gives the
default style the same FBO-composited treatment plus the atmospheric effects
the video settings expose: bloom, time-of-day colour grading, vignette,
screen-space god rays, depth of field, ambient occlusion and underwater
absorption.  Every effect is a 0..1 strength derived from a quality step, so
"OFF" collapses to a single texture fetch.

The pipeline degrades gracefully: if a GL 3.3 context, the shaders or the
framebuffer are unavailable, ``begin()`` returns False and ``Scene.draw`` falls
back to rendering straight to the screen exactly as before.
"""

import logging
import math
from pathlib import Path

import pyglet
pyglet.options["shadow_window"] = False

from pyglet.gl import *

import settings
from rendering.visual_styles.gl_utils import (
    create_fullscreen_triangle,
    delete_fullscreen_triangle,
    load_program,
    uniform_location,
    use_program,
)

ROOT = Path(__file__).resolve().parents[1]
POST_DIR = ROOT / "shaders" / "postprocess"


class PostProcess:
    """One scene FBO (colour + depth), a bloom chain and a composite pass."""

    def __init__(self, scene):
        self.scene = scene
        self.programs = {}
        self.available = False
        self._load_failed = False
        self.scene_fbo = 0
        self.scene_texture = 0
        self.depth_texture = 0
        self.size = (0, 0)
        self._active = False
        self._half_fbos = []
        self._half_textures = []
        self._geometry = None
        self.sun_uv = (0.5, 1.0)
        self.sun_visible = 0.0
        # Shaders compile lazily on the first begin(): the scene is constructed
        # before the GL context is guaranteed current during startup.

    def _ensure_loaded(self):
        """Compile the post-process programs once, on first use."""
        if self.available or self._load_failed:
            return self.available
        try:
            vertex = POST_DIR / "fullscreen.vert"
            for name in ("bloom_extract", "blur", "composite"):
                self.programs[name] = load_program(
                    vertex, POST_DIR / f"{name}.frag")
            self._geometry = create_fullscreen_triangle()
            self.available = True
        except Exception:
            logging.exception("Post-process shaders unavailable; direct output retained")
            self._load_failed = True
            self.close()
        return self.available

    # ------------------------------------------------------------------ state
    def _strengths(self):
        """Resolve the current quality settings into 0..1 shader strengths."""
        return {
            "bloom": settings.effect_strength(settings.FX_BLOOM, 0.2, 0.4, 0.65),
            "godray": settings.effect_strength(settings.FX_GOD_RAYS, 0.25, 0.5, 0.8),
            "vignette": settings.effect_strength(settings.FX_VIGNETTE, 0.2, 0.4, 0.6),
            "grading": settings.effect_strength(settings.FX_COLOR_GRADING, 0.5, 0.8, 1.0),
            "dof": settings.effect_strength(settings.FX_DEPTH_OF_FIELD, 0.3, 0.6, 1.0),
            "ao": settings.effect_strength(settings.FX_AMBIENT_OCCLUSION, 0.3, 0.6, 1.0),
            "underwater": settings.effect_strength(settings.FX_UNDERWATER, 0.4, 0.7, 1.0),
        }

    def required(self):
        return any(value > 0.0 for value in self._strengths().values())

    # ------------------------------------------------------------- resources
    def _color_target(self, width, height):
        """A single RGBA color target (used for the half-res bloom chain)."""
        fbo = GLuint()
        texture = GLuint()
        glGenFramebuffers(1, fbo)
        glGenTextures(1, texture)
        glBindTexture(GL_TEXTURE_2D, texture)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0,
                     GL_RGBA, GL_UNSIGNED_BYTE, None)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glBindFramebuffer(GL_FRAMEBUFFER, fbo)
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                               GL_TEXTURE_2D, texture, 0)
        complete = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        if not complete:
            raise RuntimeError("post-process color framebuffer incomplete")
        return fbo.value, texture.value

    def _scene_target(self, width, height):
        """The scene FBO: a separate RGBA color texture and a sampleable depth
        texture, so the composite can read linear depth for DoF/AO/god rays."""
        fbo = GLuint()
        color = GLuint()
        depth = GLuint()
        glGenFramebuffers(1, fbo)
        glGenTextures(1, color)
        glGenTextures(1, depth)
        glBindTexture(GL_TEXTURE_2D, color)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0,
                     GL_RGBA, GL_UNSIGNED_BYTE, None)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glBindTexture(GL_TEXTURE_2D, depth)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT24, width, height, 0,
                     GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, None)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glBindFramebuffer(GL_FRAMEBUFFER, fbo)
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                               GL_TEXTURE_2D, color, 0)
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT,
                               GL_TEXTURE_2D, depth, 0)
        complete = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        if not complete:
            raise RuntimeError("post-process scene framebuffer incomplete")
        return fbo.value, color.value, depth.value

    def _allocate(self, width, height):
        if self.scene_fbo and self.size == (width, height):
            return True
        self._release()
        try:
            self.scene_fbo, self.scene_texture, self.depth_texture = \
                self._scene_target(width, height)
            for _ in range(2):
                fbo, texture = self._color_target(max(1, width // 2),
                                                  max(1, height // 2))
                self._half_fbos.append(fbo)
                self._half_textures.append(texture)
            self.size = (width, height)
            return True
        except Exception:
            logging.exception("post-process FBO allocation failed; direct output retained")
            self._release()
            self.size = (width, height)
            return False

    def _release(self):
        fbos = ([self.scene_fbo] if self.scene_fbo else []) + list(self._half_fbos)
        textures = ([t for t in (self.scene_texture, self.depth_texture) if t]
                    + list(self._half_textures))
        if fbos:
            glDeleteFramebuffers(len(fbos), (GLuint * len(fbos))(*fbos))
        if textures:
            glDeleteTextures(len(textures), (GLuint * len(textures))(*textures))
        self.scene_fbo = 0
        self.scene_texture = 0
        self.depth_texture = 0
        self._half_fbos = []
        self._half_textures = []

    def resize(self, width, height):
        self._release()
        self.size = (int(width), int(height))

    def close(self):
        self._active = False
        self._release()
        delete_fullscreen_triangle(self._geometry)
        self._geometry = None
        for program in self.programs.values():
            try:
                program.delete()
            except Exception:
                pass
        self.programs.clear()
        self.available = False

    # ------------------------------------------------------------------ passes
    def begin(self):
        """Bind the scene FBO, or return False to render straight to screen."""
        if not self.required():
            return False
        if not self._ensure_loaded():
            return False
        width = max(1, int(self.scene.WIDTH))
        height = max(1, int(self.scene.HEIGHT))
        if (width, height) != self.size or not self.scene_fbo:
            self.resize(width, height)
        if not self._allocate(width, height):
            return False
        glBindFramebuffer(GL_FRAMEBUFFER, self.scene_fbo)
        glViewport(0, 0, width, height)
        glClearColor(0, 0, 0, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self._active = True
        return True

    def end(self):
        """Resolve the scene FBO to the screen through bloom + composite."""
        if not self._active:
            return False
        self._active = False
        width, height = self.size
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glViewport(0, 0, width, height)
        if not self.available or len(self.programs) != 3:
            self._blit_fallback()
            return False
        strengths = self._strengths()
        depth_enabled = glIsEnabled(GL_DEPTH_TEST)
        blend_enabled = glIsEnabled(GL_BLEND)
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        glDepthMask(GL_FALSE)
        try:
            self._resolve_sun()
            self._bloom_chain(width, height, strengths["bloom"])
            self._composite(width, height, strengths)
        finally:
            glBindVertexArray(0)
            use_program(0)
            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glActiveTexture(GL_TEXTURE0)
            glDepthMask(GL_TRUE)
            if depth_enabled:
                glEnable(GL_DEPTH_TEST)
            if blend_enabled:
                glEnable(GL_BLEND)
        return True

    def _bloom_chain(self, width, height, intensity):
        if intensity <= 0.0 or len(self._half_fbos) < 2:
            return
        half_w = max(1, width // 2)
        half_h = max(1, height // 2)
        extract = self.programs["bloom_extract"]
        self._bind(self._half_fbos[0], half_w, half_h)
        use_program(extract)
        self._texture(self.scene_texture, 0)
        self._u1i(extract, "u_scene", 0)
        self._u1f(extract, "u_threshold", 0.65)
        self._draw()

        blur = self.programs["blur"]
        self._bind(self._half_fbos[1], half_w, half_h)
        use_program(blur)
        self._texture(self._half_textures[0], 0)
        self._u1i(blur, "u_image", 0)
        self._u2f(blur, "u_direction", (1.0 / half_w, 0.0))
        self._u1f(blur, "u_radius", 1.0)
        self._draw()

        self._bind(self._half_fbos[0], half_w, half_h)
        self._texture(self._half_textures[1], 0)
        self._u2f(blur, "u_direction", (0.0, 1.0 / half_h))
        self._u1f(blur, "u_radius", 1.0)
        self._draw()

    def _composite(self, width, height, strengths):
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glViewport(0, 0, width, height)
        program = self.programs["composite"]
        use_program(program)
        self._texture(self.scene_texture, 0)
        bloom_used = strengths["bloom"] > 0.0 and len(self._half_textures) >= 1
        self._texture(self._half_textures[0] if bloom_used else self.scene_texture, 1)
        self._texture(self.depth_texture, 2)
        self._u1i(program, "u_scene", 0)
        self._u1i(program, "u_bloom", 1)
        self._u1i(program, "u_depth", 2)
        self._u1f(program, "u_bloom_intensity", strengths["bloom"] if bloom_used else 0.0)
        grading = self._grading()
        self._u1f(program, "u_exposure", grading["exposure"])
        self._u1f(program, "u_contrast", grading["contrast"])
        self._u1f(program, "u_saturation", grading["saturation"])
        self._u3f(program, "u_grade_tint", grading["tint"])
        self._u1f(program, "u_vignette", strengths["vignette"])
        self._u1f(program, "u_godray_strength", strengths["godray"])
        self._u2f(program, "u_sun_uv", self.sun_uv)
        self._u1f(program, "u_sun_visible", self.sun_visible)
        self._u1f(program, "u_dof_strength", strengths["dof"])
        self._u1f(program, "u_dof_focus", grading["dof_focus"])
        self._u1f(program, "u_dof_range", grading["dof_range"])
        self._u1f(program, "u_ao_strength", strengths["ao"])
        self._u1f(program, "u_ao_radius", 3.0)
        self._u2f(program, "u_resolution", (float(width), float(height)))
        near = float(getattr(self.scene, "NEAR_PLANE", 0.25))
        far = float(getattr(self.scene, "far_plane", 256.0)) or 256.0
        self._u1f(program, "u_near", near)
        self._u1f(program, "u_far", far)
        self._u1f(program, "u_underwater", 1.0 if getattr(self.scene, "in_water", False) else 0.0)
        self._u3f(program, "u_underwater_color", self._underwater_color())
        self._u1f(program, "u_underwater_strength", strengths["underwater"])
        self._draw()

    # ---------------------------------------------------------------- helpers
    def _grading(self):
        """Time-of-day exposure/contrast/saturation/tint from the day cycle."""
        cycle = getattr(self.scene, "dayNight", None)
        strength = settings.effect_strength(settings.FX_COLOR_GRADING, 0.5, 0.8, 1.0)
        exposure, contrast, saturation = 1.0, 1.0, 1.0
        tint = (1.0, 1.0, 1.0)
        dof_focus, dof_range = 24.0, 40.0
        if cycle is not None:
            try:
                sun_height = math.sin(float(getattr(cycle, "sun_angle", 0.0)))
            except Exception:
                sun_height = 1.0
            daylight = max(0.0, min(1.0, (sun_height + 0.12) / 0.30))
            warm = (1.06, 0.97, 0.88)
            cool = (0.90, 0.95, 1.06)
            dusk = max(0.0, 1.0 - abs(sun_height) / 0.35)
            if sun_height < 0:
                base = cool
            else:
                base = tuple(warm[i] + (1.0 - warm[i]) * daylight for i in range(3))
            tint = tuple(1.0 + (base[i] - 1.0) * (0.4 + 0.6 * dusk) for i in range(3))
            exposure = 1.0 - 0.06 * (1.0 - daylight)
            saturation = 1.0 + 0.06 * dusk
        if strength <= 0.0:
            return {"exposure": exposure, "contrast": contrast, "saturation": saturation,
                    "tint": (1.0, 1.0, 1.0), "dof_focus": dof_focus, "dof_range": dof_range}
        return {
            "exposure": 1.0 + (exposure - 1.0) * strength,
            "contrast": 1.0 + (contrast - 1.0) * strength,
            "saturation": 1.0 + (saturation - 1.0) * strength,
            "tint": tuple(1.0 + (tint[i] - 1.0) * strength for i in range(3)),
            "dof_focus": dof_focus, "dof_range": dof_range,
        }

    def _underwater_color(self):
        cubes = getattr(self.scene, "cubes", None)
        player = getattr(self.scene, "player", None)
        position = getattr(player, "position", None)
        getter = getattr(cubes, "get_water_color", None)
        if callable(getter) and position is not None:
            try:
                from functions import roundPos
                color = getter(roundPos(position))
                return (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0)
            except Exception:
                pass
        return (0.1, 0.3, 0.5)

    def _resolve_sun(self):
        """Project the light direction to screen space for the god-ray centre.

        Uses the player's sight vector and FOV with plain trigonometry instead
        of ``glGetFloatv(GL_MODELVIEW)``, which faults on this context. Pure
        math also keeps the whole pass free of sticky GL errors.
        """
        self.sun_visible = 0.0
        scene = self.scene
        cycle = getattr(scene, "dayNight", None)
        if cycle is None:
            return
        direction = getattr(cycle, "light_direction", None)
        player = getattr(scene, "player", None)
        sight = getattr(player, "get_sight_vector", None)
        if not direction or not callable(sight):
            return
        try:
            brightness = float(getattr(cycle, "sky_brightness", 1.0))
            daylight = max(0.0, min(1.0, (brightness - 0.25) / 0.6))
            if daylight <= 0.0:
                return  # night: no sun shafts
            fx, fy, fz = (float(v) for v in sight())
            flen = math.sqrt(fx * fx + fy * fy + fz * fz) or 1.0
            fx, fy, fz = fx / flen, fy / flen, fz / flen
            # Camera basis: right = normalize(cross(forward, world_up)).
            rx, rz = -fz, fx
            rlen = math.sqrt(rx * rx + rz * rz)
            if rlen < 1e-4:
                return  # looking straight up/down
            rx, rz = rx / rlen, rz / rlen
            ux, uy, uz = -rz * fy, rz * fx - rx * fz, rx * fy
            sx, sy, sz = (float(v) for v in direction[:3])
            slen = math.sqrt(sx * sx + sy * sy + sz * sz) or 1.0
            sx, sy, sz = sx / slen, sy / slen, sz / slen
            depth = sx * fx + sy * fy + sz * fz
            if depth <= 0.05:
                return  # sun behind the camera
            fov = float(getattr(scene, "fov", 70.0)) or 70.0
            aspect = float(scene.WIDTH) / max(1.0, float(scene.HEIGHT))
            tan_y = math.tan(math.radians(fov) * 0.5)
            tan_x = tan_y * aspect
            ndc_x = (sx * rx + sz * rz) / (depth * tan_x)
            ndc_y = (sx * ux + sy * uy + sz * uz) / (depth * tan_y)
            self.sun_uv = (ndc_x * 0.5 + 0.5, ndc_y * 0.5 + 0.5)
            on_screen = (-0.35 <= self.sun_uv[0] <= 1.35
                         and -0.35 <= self.sun_uv[1] <= 1.35)
            self.sun_visible = daylight * (1.0 if on_screen else 0.25)
        except Exception:
            self.sun_visible = 0.0

    def _blit_fallback(self):
        try:
            width, height = self.size
            glBindFramebuffer(GL_READ_FRAMEBUFFER, self.scene_fbo)
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0)
            glBlitFramebuffer(0, 0, width, height, 0, 0, width, height,
                              GL_COLOR_BUFFER_BIT, GL_NEAREST)
        except Exception:
            logging.exception("post-process fallback blit failed")
        finally:
            glBindFramebuffer(GL_READ_FRAMEBUFFER, 0)
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0)

    def _bind(self, fbo, width, height):
        glBindFramebuffer(GL_FRAMEBUFFER, fbo)
        glViewport(0, 0, width, height)

    @staticmethod
    def _texture(texture_id, unit):
        glActiveTexture(GL_TEXTURE0 + unit)
        glBindTexture(GL_TEXTURE_2D, texture_id)

    def _draw(self):
        glBindVertexArray(self._geometry["vao"])
        glDrawArrays(self._geometry["mode"], 0, self._geometry["count"])

    @staticmethod
    def _u1f(program, name, value):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform1f(location, float(value))

    @staticmethod
    def _u1i(program, name, value):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform1i(location, int(value))

    @staticmethod
    def _u2f(program, name, values):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform2f(location, float(values[0]), float(values[1]))

    @staticmethod
    def _u3f(program, name, values):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform3f(location, float(values[0]), float(values[1]), float(values[2]))


__all__ = ["PostProcess"]