"""Stylized anime sky + cloud renderer for the ``anime_illustration`` style.

One far-depth full-screen pass replaces both the realistic atmosphere dome and
the volumetric clouds: a vivid cel-banded gradient, a warm glowing sun (or a
pale moon and twinkling stars at night) and soft puffy cumulus that drift
overhead.  Modeled on :class:`rendering.night_sky.NightSky`; every failure path
returns ``False`` so the caller falls back to the original sky and clouds.
"""

import ctypes
import logging
import math
from pathlib import Path

import numpy as np
from OpenGL.GL import *

from game.shader_utils import compile_shader_program


class AnimeSkyRenderer:
    SHADER_ROOT = Path(__file__).resolve().parents[2] / "shaders" / "anime_illustration"

    # Vivid daytime palette; the shader darkens and shifts these at night.
    DAY_ZENITH = (0.13, 0.42, 0.95)
    DAY_HORIZON = (0.62, 0.85, 1.00)
    TWILIGHT = (1.00, 0.52, 0.34)
    SUN = (1.00, 0.96, 0.85)

    def __init__(self, scene):
        self.scene = scene
        self.program = 0
        self.vao = 0
        self.vbo = 0
        self.uniforms = {}
        self.failed = False

    def initialize(self):
        """Compile the sky program and build the full-screen triangle once."""
        if self.program:
            return True
        if self.failed:
            return False
        previous_vao = glGetIntegerv(GL_VERTEX_ARRAY_BINDING)
        previous_vbo = glGetIntegerv(GL_ARRAY_BUFFER_BINDING)
        try:
            vertex = (self.SHADER_ROOT / "sky.vert").read_text(encoding="utf-8")
            fragment = (self.SHADER_ROOT / "sky.frag").read_text(encoding="utf-8")
            self.program = compile_shader_program(vertex, fragment)
            names = (
                "u_cameraForward", "u_cameraRight", "u_cameraUp",
                "u_cameraPosition", "u_aspectRatio", "u_tanHalfFov",
                "u_sunDirection", "u_daylight", "u_night", "u_gameTime",
                "u_weather", "u_dayZenith", "u_dayHorizon", "u_twilightColor",
                "u_sunColor", "u_wind",
            )
            self.uniforms = {
                name: glGetUniformLocation(self.program, name) for name in names
            }
            vertices = np.array([
                -1.0, -1.0, 0.0, 0.0,
                 3.0, -1.0, 2.0, 0.0,
                -1.0,  3.0, 0.0, 2.0,
            ], dtype=np.float32)
            self.vao = int(glGenVertexArrays(1))
            self.vbo = int(glGenBuffers(1))
            glBindVertexArray(self.vao)
            glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
            glBufferData(GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL_STATIC_DRAW)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(0))
            glEnableVertexAttribArray(1)
            glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(8))
            glBindVertexArray(0)
            return True
        except Exception as error:
            logging.warning("Anime sky unavailable; using original sky: %s", error)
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

    def _uniform3f(self, name, values):
        location = self.uniforms.get(name, -1)
        if location >= 0:
            glUniform3f(location, *(float(component) for component in values))

    def _uniform2f(self, name, values):
        location = self.uniforms.get(name, -1)
        if location >= 0:
            glUniform2f(location, *(float(component) for component in values))

    def render(self, player, cycle):
        """Draw the anime sky + clouds. Returns ``False`` to use the originals."""
        if not self.initialize():
            return False
        forward, right, up = self._camera_basis(player)
        daylight = (float(cycle.sky_brightness) - 0.12) / 0.88
        daylight = max(0.0, min(1.0, daylight))
        night = max(0.0, min(1.0, float(cycle.star_brightness)))
        weather = max(0.0, min(1.0, float(getattr(cycle, "weather_strength", 0.0))))
        light = getattr(self.scene, "light", None)
        game_time = float(getattr(light, "elapsed", 0.0)) if light is not None else 0.0

        previous_program = glGetIntegerv(GL_CURRENT_PROGRAM)
        previous_vao = glGetIntegerv(GL_VERTEX_ARRAY_BINDING)
        glPushAttrib(GL_ENABLE_BIT | GL_DEPTH_BUFFER_BIT
                     | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT)
        try:
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            glDisable(GL_BLEND)
            glDisable(GL_CULL_FACE)
            glDisable(GL_FOG)
            glDisable(GL_TEXTURE_2D)
            glUseProgram(self.program)
            self._uniform3f("u_cameraForward", forward)
            self._uniform3f("u_cameraRight", right)
            self._uniform3f("u_cameraUp", up)
            self._uniform3f("u_cameraPosition", player.position)
            self._uniform1f("u_aspectRatio", self.scene.WIDTH / max(1, self.scene.HEIGHT))
            self._uniform1f("u_tanHalfFov", math.tan(math.radians(self.scene.fov) / 2.0))
            self._uniform3f("u_sunDirection", cycle.light_direction)
            self._uniform1f("u_daylight", daylight)
            self._uniform1f("u_night", night)
            self._uniform1f("u_gameTime", game_time)
            self._uniform1f("u_weather", weather)
            # The shared breeze advects the cloud layers; fall back to a still
            # atmosphere when no scene wind state is present.
            atmosphere = getattr(self.scene, "atmosphere", None)
            drift = atmosphere.cloud_drift() if atmosphere is not None else (0.0, 0.0)
            self._uniform2f("u_wind", drift)
            self._uniform3f("u_dayZenith", self.DAY_ZENITH)
            self._uniform3f("u_dayHorizon", self.DAY_HORIZON)
            self._uniform3f("u_twilightColor", self.TWILIGHT)
            self._uniform3f("u_sunColor", self.SUN)
            glBindVertexArray(self.vao)
            glDrawArrays(GL_TRIANGLES, 0, 3)
            glBindVertexArray(0)
            return True
        except Exception as error:
            logging.warning("Anime sky draw failed; using original sky: %s", error)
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