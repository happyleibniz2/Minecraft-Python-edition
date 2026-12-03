"""Optional bloom + color grading for the anime visual style only."""

import logging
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


ROOT = Path(__file__).resolve().parents[2]
POST_DIR = ROOT / "shaders" / "anime_illustration" / "post"


class AnimePostprocess:
    """One scene FBO, half-res extract/blur, and one composite pass."""

    DEFAULT_UNIFORMS = {
        "u_bloom_threshold": 1.0,
        "u_bloom_radius": 1.25,
        "u_bloom_intensity": 0.35,
        "u_exposure": 1.0,
        "u_contrast": 1.0,
        "u_saturation": 1.0,
        "u_temperature": 0.0,
        "u_tint": 0.0,
    }

    def __init__(self, scene):
        self.scene = scene
        self.uniforms = dict(self.DEFAULT_UNIFORMS)
        self.uniforms["u_bloom_enabled"] = bool(settings.ANIME_BLOOM)
        self.programs = {}
        self.available = False
        self.scene_fbo = 0
        self.size = (0, 0)
        self._active = False
        self._scene_texture = 0
        self._depth_rbo = 0
        self._half_fbos = []
        self._half_textures = []
        self._black_texture = 0
        self._black_image = None
        self._geometry = None
        try:
            vertex = POST_DIR / "fullscreen.vert"
            for name in ("bloom_extract", "bloom_blur", "composite"):
                self.programs[name] = load_program(
                    vertex, POST_DIR / f"{name}.frag"
                )
            self._geometry = create_fullscreen_triangle()
            self._create_black_texture()
            self.available = True
        except Exception:
            logging.exception("Anime post shaders unavailable; direct scene output retained")
            self.close()

    def _create_black_texture(self):
        # Keep the pyglet image/texture owner alive for as long as its raw GL
        # id is bound by the composite pass.
        self._black_image = pyglet.image.ImageData(1, 1, "RGBA", b"\x00\x00\x00\xff")
        self._black_texture = self._black_image.get_texture().id

    def _bloom_required(self):
        return bool(
            self.uniforms["u_bloom_enabled"]
            and self.uniforms["u_bloom_threshold"] < 900.0
            and self.uniforms["u_bloom_intensity"] > 0.0
        )

    def _grading_required(self):
        return any(
            self.uniforms[name] != identity
            for name, identity in (
                ("u_exposure", 1.0),
                ("u_contrast", 1.0),
                ("u_saturation", 1.0),
                ("u_temperature", 0.0),
                ("u_tint", 0.0),
            )
        )

    def required(self):
        return self._bloom_required() or self._grading_required()

    def begin(self):
        """Bind the anime scene target, or return False for direct rendering."""
        if not self.available or not self.required():
            return False
        width = max(1, int(self.scene.WIDTH))
        height = max(1, int(self.scene.HEIGHT))
        if (width, height) != self.size or not self.scene_fbo:
            self.resize(width, height)
        if not self._allocate(width, height):
            return False
        glBindFramebuffer(GL_FRAMEBUFFER, self.scene_fbo)
        glViewport(0, 0, width, height)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self._active = True
        return True

    def end(self):
        if not self._active:
            return False
        self._active = False
        width, height = self.size
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glViewport(0, 0, width, height)
        if not self.available or len(self.programs) != 3:
            self._blit_fallback()
            return False

        depth_enabled = glIsEnabled(GL_DEPTH_TEST)
        blend_enabled = glIsEnabled(GL_BLEND)
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        glDepthMask(GL_FALSE)
        try:
            bloom_required = self._bloom_required()
            if bloom_required:
                half_width = max(1, width // 2)
                half_height = max(1, height // 2)
                self._bind_target(self._half_fbos[0], half_width, half_height)
                use_program(self.programs["bloom_extract"])
                self._texture(self._scene_texture, unit=0)
                self._uniform1i(self.programs["bloom_extract"], "u_scene", 0)
                self._uniform1f(
                    self.programs["bloom_extract"], "u_bloom_threshold",
                    self.uniforms["u_bloom_threshold"],
                )
                self._draw_fullscreen()

                self._bind_target(self._half_fbos[1], half_width, half_height)
                use_program(self.programs["bloom_blur"])
                self._texture(self._half_textures[0], unit=0)
                self._uniform1i(self.programs["bloom_blur"], "u_image", 0)
                self._uniform2f(self.programs["bloom_blur"], "u_direction", (1.0 / half_width, 0.0))
                self._uniform1f(self.programs["bloom_blur"], "u_bloom_radius", self.uniforms["u_bloom_radius"])
                self._draw_fullscreen()

                self._bind_target(self._half_fbos[0], half_width, half_height)
                self._texture(self._half_textures[1], unit=0)
                self._uniform2f(self.programs["bloom_blur"], "u_direction", (0.0, 1.0 / half_height))
                self._draw_fullscreen()

            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glViewport(0, 0, width, height)
            program = self.programs["composite"]
            use_program(program)
            self._texture(self._scene_texture, unit=0)
            self._texture(
                self._half_textures[0] if bloom_required else self._black_texture,
                unit=1,
            )
            self._uniform1i(program, "u_scene", 0)
            self._uniform1i(program, "u_bloom", 1)
            for name in (
                "u_bloom_intensity", "u_exposure", "u_contrast",
                "u_saturation", "u_temperature", "u_tint",
            ):
                value = self.uniforms[name]
                if name == "u_bloom_intensity" and not bloom_required:
                    value = 0.0
                self._uniform1f(program, name, value)
            self._draw_fullscreen()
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

    def apply_postprocess(self, framebuffer=None):
        """StyleManager API: finish a frame begun with begin()."""
        return self.end()

    def _blit_fallback(self):
        try:
            width, height = self.size
            glBindFramebuffer(GL_READ_FRAMEBUFFER, self.scene_fbo)
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0)
            glBlitFramebuffer(
                0, 0, width, height, 0, 0, width, height,
                GL_COLOR_BUFFER_BIT, GL_NEAREST,
            )
        except Exception:
            logging.exception("Could not blit anime scene fallback")
        finally:
            glBindFramebuffer(GL_READ_FRAMEBUFFER, 0)
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0)

    def _bind_target(self, fbo, width, height):
        glBindFramebuffer(GL_FRAMEBUFFER, fbo)
        glViewport(0, 0, width, height)

    @staticmethod
    def _texture(texture_id, unit=0):
        glActiveTexture(GL_TEXTURE0 + unit)
        glBindTexture(GL_TEXTURE_2D, texture_id)

    @staticmethod
    def _draw_fullscreen_static(geometry):
        glBindVertexArray(geometry["vao"])
        glDrawArrays(geometry["mode"], 0, geometry["count"])

    def _draw_fullscreen(self):
        self._draw_fullscreen_static(self._geometry)

    @staticmethod
    def _uniform1f(program, name, value):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform1f(location, float(value))

    @staticmethod
    def _uniform1i(program, name, value):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform1i(location, int(value))

    @staticmethod
    def _uniform2f(program, name, values):
        location = uniform_location(program, name)
        if location >= 0:
            glUniform2f(location, float(values[0]), float(values[1]))

    def _color_target(self, width, height, with_depth=False):
        fbo = GLuint()
        texture = GLuint()
        glGenFramebuffers(1, fbo)
        glGenTextures(1, texture)
        glBindTexture(GL_TEXTURE_2D, texture)
        glTexImage2D(
            GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0,
            GL_RGBA, GL_UNSIGNED_BYTE, None,
        )
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glBindFramebuffer(GL_FRAMEBUFFER, fbo)
        glFramebufferTexture2D(
            GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0
        )
        depth = GLuint()
        if with_depth:
            glGenRenderbuffers(1, depth)
            glBindRenderbuffer(GL_RENDERBUFFER, depth)
            glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT24, width, height)
            glFramebufferRenderbuffer(
                GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, depth
            )
        complete = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        if not complete:
            raise RuntimeError("Anime scene/post framebuffer is incomplete")
        return fbo.value, texture.value, depth.value

    def _allocate(self, width, height):
        if self.scene_fbo and self.size == (width, height):
            return True
        self._release_targets()
        try:
            self.scene_fbo, self._scene_texture, self._depth_rbo = self._color_target(
                width, height, with_depth=True
            )
            for _ in range(2):
                fbo, texture, _ = self._color_target(
                    max(1, width // 2), max(1, height // 2)
                )
                self._half_fbos.append(fbo)
                self._half_textures.append(texture)
            self.size = (width, height)
            return True
        except Exception:
            logging.exception("Anime FBO allocation failed; direct scene output retained")
            self._release_targets()
            self.size = (width, height)
            return False

    def _release_targets(self):
        fbos = ([self.scene_fbo] if self.scene_fbo else []) + list(self._half_fbos)
        textures = ([self._scene_texture] if self._scene_texture else []) + list(self._half_textures)
        if fbos:
            glDeleteFramebuffers(len(fbos), (GLuint * len(fbos))(*fbos))
        if textures:
            glDeleteTextures(len(textures), (GLuint * len(textures))(*textures))
        if self._depth_rbo:
            glDeleteRenderbuffers(1, (GLuint * 1)(self._depth_rbo))
        self.scene_fbo = 0
        self._scene_texture = 0
        self._depth_rbo = 0
        self._half_fbos = []
        self._half_textures = []

    def resize(self, width, height):
        """on_resize hook: targets are recreated lazily at the new size."""
        self._release_targets()
        self.size = (int(width), int(height))

    def close(self):
        self._active = False
        self._release_targets()
        if self._black_texture:
            glDeleteTextures(1, (GLuint * 1)(self._black_texture))
            self._black_texture = 0
        self._black_image = None
        delete_fullscreen_triangle(self._geometry)
        self._geometry = None
        for program in self.programs.values():
            program.delete()
        self.programs.clear()
        self.available = False
