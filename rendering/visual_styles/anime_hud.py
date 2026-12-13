"""Text-free anime HUD artwork with native pyglet labels and VAO/VBO panels."""

import ctypes
import logging
import time
from pathlib import Path

import numpy as np
import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import *

from rendering.visual_styles.gl_utils import load_program, uniform_location, use_program


ROOT = Path(__file__).resolve().parents[2]
ASSET_DIR = ROOT / "assets" / "anime_illustration"
SHADER_DIR = ROOT / "shaders" / "anime_illustration" / "ui"


class AnimeHUD:
    TEXTURE_FILES = {
        "hotbar": "ui/panels/hotbar_panel.png",
        "selected": "ui/panels/selected_frame.png",
        "health_panel": "ui/panels/health_panel.png",
        "notification": "ui/panels/notification_panel.png",
        "inventory": "ui/panels/inventory_panel.png",
        "damage": "ui/panels/damage_frame.png",
        "crosshair": "ui/icons/crosshair.png",
        "interaction": "ui/icons/interaction.png",
        "heart_full": "ui/icons/heart_full.png",
        "heart_half": "ui/icons/heart_half.png",
        "heart_empty": "ui/icons/heart_empty.png",
    }

    def __init__(self, scene):
        self.scene = scene
        self.program = load_program(SHADER_DIR / "panel.vert", SHADER_DIR / "panel.frag")
        self._uniform_locations = {
            name: uniform_location(self.program, name) for name in (
                "u_resolution", "u_use_texture", "u_texture",
            )
        }
        self.textures = {}
        self.modal_image = None
        self._quads = []
        self._uploaded_quads = []
        self._load_textures()
        self.modal_image = self.textures.get("inventory")
        previous_vao = GLint()
        previous_vbo = GLint()
        glGetIntegerv(GL_VERTEX_ARRAY_BINDING, ctypes.byref(previous_vao))
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, ctypes.byref(previous_vbo))
        self._vao = GLuint()
        self._vbo = GLuint()
        glGenVertexArrays(1, self._vao)
        glGenBuffers(1, self._vbo)
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        # position.xy, uv.xy, tint.rgba, opacity -- nine floats per vertex.
        glBufferData(GL_ARRAY_BUFFER, 6 * 9 * 4, None, GL_DYNAMIC_DRAW)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 36, ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 36, ctypes.c_void_p(8))
        glEnableVertexAttribArray(2)
        glVertexAttribPointer(2, 4, GL_FLOAT, GL_FALSE, 36, ctypes.c_void_p(16))
        glEnableVertexAttribArray(3)
        glVertexAttribPointer(3, 1, GL_FLOAT, GL_FALSE, 36, ctypes.c_void_p(32))
        glBindVertexArray(previous_vao.value)
        glBindBuffer(GL_ARRAY_BUFFER, previous_vbo.value)

    def _load_textures(self):
        for name, relative in self.TEXTURE_FILES.items():
            path = ASSET_DIR / relative
            try:
                texture = pyglet.image.load(str(path)).get_texture()
                glBindTexture(texture.target, texture.id)
                glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
                glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
                glTexParameteri(texture.target, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
                glTexParameteri(texture.target, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
                self.textures[name] = texture
            except Exception:
                logging.exception("Anime HUD texture unavailable: %s", path)

    def begin_frame(self):
        self._quads.clear()

    def clear(self):
        self._quads.clear()

    def _queue(self, texture_name, x, y, width, height,
               tint=(1.0, 1.0, 1.0, 1.0), opacity=1.0):
        self._quads.append({
            "texture": self.textures.get(texture_name),
            "x": float(x), "y": float(y),
            "width": float(width), "height": float(height),
            "tint": tuple(float(value) for value in tint),
            "opacity": max(0.0, min(1.0, float(opacity))),
        })

    def draw_hud(self):
        """Queue HUD presentation from existing read-only gameplay data."""
        scene = self.scene
        gui = scene.gui
        player = scene.player
        inventory = player.inventory
        visible = scene.allowEvents.get("showCrosshair", True)

        if visible:
            self._draw_hotbar(player, inventory)
            if not player.is_spectator:
                self._draw_health(player, inventory)
            self._queue("crosshair", scene.WIDTH / 2 - 12, scene.HEIGHT / 2 - 12, 24, 24)
            if getattr(scene, "lookingAt", "Nothing") != "Nothing":
                self._queue("interaction", scene.WIDTH / 2 + 18, scene.HEIGHT / 2 - 12, 24, 24)
                gui.renderer.text(
                    scene.lookingAt, scene.WIDTH / 2 + 48, scene.HEIGHT / 2 - 5,
                    size=10, color=(160, 235, 255), shadow_color=(18, 24, 45),
                    layer=35,
                )
        self._draw_notification(gui)

    def _draw_hotbar(self, player, inventory):
        scene = self.scene
        gui = scene.gui
        original = gui.GUI_TEXTURES["inventory"]
        width = float(original.width)
        height = max(40.0, float(original.height))
        x = scene.WIDTH / 2 - width / 2
        y = 4.0
        self._queue("hotbar", x, y, width, height)
        self._queue("selected", x + 40 * inventory.activeInventory, y + 4, 40, 40)

        for slot in range(9):
            name, count = inventory.inventory[slot]
            if not name or not count:
                continue
            image = scene.inventory_textures.get(name)
            if image is not None:
                gui.renderer.image(image, x + 40 * slot + 11, y + 11, layer=22)
            gui.renderer.text(
                str(count), x + 40 * slot + 22, y + 6,
                size=10, color=(225, 248, 255), shadow_color=(18, 24, 45),
                layer=23, shadow=False,
            )

    def _draw_health(self, player, inventory):
        scene = self.scene
        original = scene.gui.GUI_TEXTURES["inventory"]
        width = 176.0
        x = scene.WIDTH / 2 - float(original.width) / 2 - 2
        y = max(48.0, float(original.height) + 14.0)
        self._queue("health_panel", x, y, width, 24)
        hp = max(0.0, float(player.hp))
        for index in range(10):
            points = hp - index * 2
            icon = "heart_full" if points >= 2 else "heart_half" if points >= 1 else "heart_empty"
            self._queue(icon, x + 4 + index * 16, y + 4, 16, 16)

    def _draw_notification(self, gui):
        remaining = gui.tooltip_until - time.monotonic()
        if remaining <= 0 or not gui.tooltip_text:
            return
        opacity = min(1.0, remaining / 0.5)
        scene = self.scene
        width = min(256.0, max(80.0, scene.WIDTH - 24.0))
        x = scene.WIDTH / 2 - width / 2
        self._queue("notification", x, 76, width, 40, opacity=opacity)
        gui.renderer.text(
            gui.tooltip_text, scene.WIDTH / 2, 92, size=12,
            color=(175, 240, 255), shadow_color=(18, 24, 45),
            anchor_x="center", opacity=opacity, layer=60,
        )

    def draw_damage_feedback(self, hurt_time):
        opacity = min(0.68, float(hurt_time) / 0.5 * 0.68)
        self._queue("damage", 0, 0, self.scene.WIDTH, self.scene.HEIGHT,
                    tint=(1.0, 0.72, 0.86, 1.0), opacity=opacity)

    def draw_modal_panel(self, win, origin_x, origin_y):
        """Replace only the modal background; slots and logic stay original."""
        if self.modal_image is None:
            return False
        self.scene.gui.renderer.image(
            self.modal_image, origin_x, origin_y,
            width=win.width, height=win.height, layer=40,
        )
        return True

    def _upload_quads(self):
        """Pack all HUD quads into one dynamic VBO in original draw order."""
        vertices = np.empty((len(self._quads) * 6, 9), dtype=np.float32)
        for index, quad in enumerate(self._quads):
            x, y = quad["x"], quad["y"]
            width, height = quad["width"], quad["height"]
            first = index * 6
            vertices[first:first + 6, :4] = (
                (x, y, 0, 0),
                (x + width, y, 1, 0),
                (x + width, y + height, 1, 1),
                (x, y, 0, 0),
                (x + width, y + height, 1, 1),
                (x, y + height, 0, 1),
            )
            vertices[first:first + 6, 4:8] = quad["tint"]
            vertices[first:first + 6, 8] = quad["opacity"]
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        glBufferData(
            GL_ARRAY_BUFFER, vertices.nbytes,
            vertices.ctypes.data_as(ctypes.c_void_p), GL_DYNAMIC_DRAW,
        )

    def _draw_consecutive_ranges(self):
        """Merge only adjacent equal-texture quads, preserving alpha order."""
        start = 0
        while start < len(self._quads):
            texture = self._quads[start]["texture"]
            end = start + 1
            while (end < len(self._quads)
                   and self._quads[end]["texture"] is texture):
                end += 1
            use_texture = texture is not None
            glUniform1i(self._uniform_locations["u_use_texture"], int(use_texture))
            if use_texture:
                glActiveTexture(GL_TEXTURE0)
                glBindTexture(texture.target, texture.id)
            glDrawArrays(GL_TRIANGLES, start * 6, (end - start) * 6)
            start = end

    def render(self):
        if not self._quads:
            return False
        depth_enabled = glIsEnabled(GL_DEPTH_TEST)
        blend_enabled = glIsEnabled(GL_BLEND)
        try:
            glDisable(GL_DEPTH_TEST)
            glDepthMask(GL_FALSE)
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            use_program(self.program)
            glUniform2f(
                self._uniform_locations["u_resolution"],
                float(self.scene.WIDTH), float(self.scene.HEIGHT),
            )
            glUniform1i(self._uniform_locations["u_texture"], 0)
            glBindVertexArray(self._vao)
            if self._quads != self._uploaded_quads:
                self._upload_quads()
                self._uploaded_quads = self._quads.copy()
            self._draw_consecutive_ranges()
        finally:
            glBindVertexArray(0)
            use_program(0)
            glDepthMask(GL_TRUE)
            if depth_enabled:
                glEnable(GL_DEPTH_TEST)
            if not blend_enabled:
                glDisable(GL_BLEND)
            self._quads.clear()
        return True

    def close(self):
        self._quads.clear()
        self._uploaded_quads.clear()
        if self._vbo.value:
            glDeleteBuffers(1, (GLuint * 1)(self._vbo.value))
        if self._vao.value:
            glDeleteVertexArrays(1, (GLuint * 1)(self._vao.value))
        self._vbo = GLuint()
        self._vao = GLuint()
        if self.program is not None:
            self.program.delete()
            self.program = None
        for texture in self.textures.values():
            texture.delete()
        self.textures.clear()
        self.modal_image = None
