"""Procedural night sky, Milky Way, and black-hole renderer.

The pass is shared by every world renderer and draws directly into the active
framebuffer. It needs no images, audio, visible window, or scene-color capture.
"""

import ctypes
import logging
import math
from pathlib import Path

import numpy as np
from OpenGL.GL import *

import settings
from game.shader_utils import compile_shader_program


class NightSky:
    QUALITY_PRESETS = {
        "POTATO": (1, 1, 8, 1),
        "LOW": (2, 2, 12, 4),
        "NORMAL": (3, 3, 20, 8),
        "HIGH": (4, 4, 32, 12),
        "ULTRA": (5, 5, 44, 16),
        "MAX": (6, 6, 60, 24),
        "I PAID FOR MY GPU!!!": (7, 7, 72, 32),
    }
    _SHADER_ROOT = Path(__file__).resolve().parents[1] / "shaders" / "night_sky"

    def __init__(self, scene):
        self.scene = scene
        self.quality = settings.validate_visual_quality(settings.SKY_QUALITY)
        self.black_hole_enabled = bool(settings.BLACK_HOLE_ENABLED)
        self.program = 0
        self.vao = 0
        self.vbo = 0
        self.uniforms = {}
        self.failed = False

    def set_quality(self, quality):
        self.quality = settings.validate_visual_quality(quality)
        return self.quality

    def set_black_hole_enabled(self, enabled):
        self.black_hole_enabled = bool(enabled)

    def initialize(self):
        if self.program:
            return True
        if self.failed:
            return False
        previous_vao = glGetIntegerv(GL_VERTEX_ARRAY_BINDING)
        previous_vbo = glGetIntegerv(GL_ARRAY_BUFFER_BINDING)
        try:
            vertex = (self._SHADER_ROOT / "fullscreen.vert").read_text(encoding="utf-8")
            fragment = (self._SHADER_ROOT / "night_sky.frag").read_text(encoding="utf-8")
            self.program = compile_shader_program(vertex, fragment)
            names = (
                "u_cameraForward", "u_cameraRight", "u_cameraUp",
                "u_horizonColor", "u_zenithColor", "u_aspectRatio",
                "u_tanHalfFov", "u_night", "u_gameTime", "u_blackHoleEnabled",
                "u_starLayers", "u_galaxyOctaves", "u_diskSteps", "u_lensSteps",
            )
            self.uniforms = {
                name: glGetUniformLocation(self.program, name) for name in names
            }
            vertices = np.array(
                [-1.0, -1.0, 0.0, 0.0,
                 3.0, -1.0, 2.0, 0.0,
                 -1.0, 3.0, 0.0, 2.0], dtype=np.float32,
            )
            self.vao = int(glGenVertexArrays(1))
            self.vbo = int(glGenBuffers(1))
            glBindVertexArray(self.vao)
            glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
            glBufferData(GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL_STATIC_DRAW)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(0))
            glEnableVertexAttribArray(1)
            glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(8))
            return True
        except Exception as error:
            logging.warning("Enhanced night sky unavailable; using legacy sky: %s", error)
            self.failed = True
            self.close()
            return False
        finally:
            glBindBuffer(GL_ARRAY_BUFFER, previous_vbo)
            glBindVertexArray(previous_vao)

    @staticmethod
    def _camera_basis(player):
        if hasattr(player, "get_camera_transform"):
            _position, pitch, yaw = player.get_camera_transform()
        else:
            pitch, yaw = player.rotation
        pitch = math.radians(pitch)
        yaw = math.radians(yaw)
        cos_pitch = math.cos(pitch)
        sin_pitch = math.sin(pitch)
        sin_yaw = math.sin(yaw)
        cos_yaw = math.cos(yaw)
        forward = (sin_yaw * cos_pitch, -sin_pitch, -cos_yaw * cos_pitch)
        right = (cos_yaw, 0.0, sin_yaw)
        up = (sin_yaw * sin_pitch, cos_pitch, -cos_yaw * sin_pitch)
        return forward, right, up

    def _uniform1f(self, name, value):
        location = self.uniforms.get(name, -1)
        if location >= 0:
            glUniform1f(location, float(value))

    def _uniform1i(self, name, value):
        location = self.uniforms.get(name, -1)
        if location >= 0:
            glUniform1i(location, int(value))

    def _uniform3f(self, name, values):
        location = self.uniforms.get(name, -1)
        if location >= 0:
            glUniform3f(location, *(float(component) for component in values))

    def render(self, player, cycle):
        light = getattr(self.scene, "light", None)
        if light is None or not getattr(light, "enabled", False):
            return False
        if not self.initialize():
            return False

        forward, right, up = self._camera_basis(player)
        star_layers, galaxy_octaves, disk_steps, lens_steps = self.QUALITY_PRESETS[self.quality]
        night = max(0.0, float(cycle.star_brightness))
        night *= 1.0 - min(1.0, float(getattr(cycle, "weather_strength", 0.0))) * 0.85
        previous_program = glGetIntegerv(GL_CURRENT_PROGRAM)
        previous_vao = glGetIntegerv(GL_VERTEX_ARRAY_BINDING)
        glPushAttrib(GL_ENABLE_BIT | GL_DEPTH_BUFFER_BIT | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT)
        try:
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            glDisable(GL_BLEND)
            glDisable(GL_CULL_FACE)
            glDisable(GL_FOG)
            glUseProgram(self.program)
            self._uniform3f("u_cameraForward", forward)
            self._uniform3f("u_cameraRight", right)
            self._uniform3f("u_cameraUp", up)
            self._uniform3f("u_horizonColor", cycle.horizon_color)
            self._uniform3f("u_zenithColor", cycle.zenith_color)
            self._uniform1f("u_aspectRatio", self.scene.WIDTH / max(1, self.scene.HEIGHT))
            self._uniform1f("u_tanHalfFov", math.tan(math.radians(self.scene.fov) / 2.0))
            self._uniform1f("u_night", night)
            self._uniform1f("u_gameTime", getattr(light, "elapsed", 0.0))
            self._uniform1f("u_blackHoleEnabled", self.black_hole_enabled)
            self._uniform1i("u_starLayers", star_layers)
            self._uniform1i("u_galaxyOctaves", galaxy_octaves)
            self._uniform1i("u_diskSteps", disk_steps)
            self._uniform1i("u_lensSteps", lens_steps)
            glBindVertexArray(self.vao)
            glDrawArrays(GL_TRIANGLES, 0, 3)
            return True
        except Exception as error:
            logging.warning("Enhanced night sky draw failed; using legacy sky: %s", error)
            self.failed = True
            return False
        finally:
            glBindVertexArray(previous_vao)
            glUseProgram(previous_program)
            glDepthMask(GL_TRUE)
            glPopAttrib()

    def close(self):
        for resource, delete in ((self.vbo, lambda value: glDeleteBuffers(1, [value])),
                                 (self.vao, lambda value: glDeleteVertexArrays(1, [value])),
                                 (self.program, glDeleteProgram)):
            if not resource:
                continue
            try:
                delete(resource)
            except Exception:
                pass
        self.vbo = 0
        self.vao = 0
        self.program = 0
        self.uniforms = {}
