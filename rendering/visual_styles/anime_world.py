"""Additive GLSL 330 material renderer for existing voxel VBO data."""

import ctypes
import logging
import weakref
from pathlib import Path

import numpy as np
import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import *

import settings
from rendering.visual_styles.gl_utils import (
    bind_group_texture,
    load_program,
    matrix_from_fixed_function,
    uniform_location,
    upload_matrix,
    use_program,
)


ROOT = Path(__file__).resolve().parents[2]
SHADER_DIR = ROOT / "shaders" / "anime_illustration"

# pyglet's core GL namespace omits these legacy matrix enum names. Their
# stable OpenGL values let the additive shader read the original camera.
GL_PROJECTION_MATRIX = 0x0BA7
GL_MODELVIEW_MATRIX = 0x0BA6

STONE, ORGANIC, METAL, CRYSTAL, WOOD, WATER = range(6)


def material_for_name(name):
    """Classify CPU block names without changing blocks or mesh attributes."""
    if name in ("water", "lava"):
        return WATER
    if name in ("diamond_ore", "emerald_ore", "glowstone", "torch"):
        return CRYSTAL
    if name in ("iron_block", "iron_ore", "gold_ore"):
        return METAL
    if name.startswith("log_") or name.startswith("planks_") or name == "crafting_table":
        return WOOD
    if (name.startswith("leaves_") or name in
            ("grass", "tall_grass", "sapling", "cactus")):
        return ORGANIC
    return STONE


class _VAOGeometry:
    """VAO/index wrapper around one existing FixedFunctionVertexList."""

    def __init__(self, vertex_list):
        previous_vao = GLint()
        previous_vbo = GLint()
        glGetIntegerv(GL_VERTEX_ARRAY_BINDING, ctypes.byref(previous_vao))
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, ctypes.byref(previous_vbo))
        self.vao = GLuint()
        self.ibo = GLuint()
        glGenVertexArrays(1, self.vao)
        glBindVertexArray(self.vao)

        self._attribute(0, vertex_list._position_vbo, vertex_list._position_size)
        if vertex_list._color_vbo:
            self._attribute(1, vertex_list._color_vbo, vertex_list._color_size)
        if vertex_list._texcoord_vbo:
            self._attribute(2, vertex_list._texcoord_vbo, vertex_list._texcoord_size)

        quad_count = vertex_list.count // 4
        base = np.arange(quad_count, dtype=np.uint32) * 4
        indices = np.empty(quad_count * 6, dtype=np.uint32)
        indices[0::6] = base
        indices[1::6] = base + 1
        indices[2::6] = base + 2
        indices[3::6] = base
        indices[4::6] = base + 2
        indices[5::6] = base + 3
        self.index_count = int(indices.size)
        glGenBuffers(1, self.ibo)
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, self.ibo)
        glBufferData(
            GL_ELEMENT_ARRAY_BUFFER, indices.nbytes,
            indices.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW,
        )
        glBindVertexArray(previous_vao.value)
        glBindBuffer(GL_ARRAY_BUFFER, previous_vbo.value)

    @staticmethod
    def _attribute(location, buffer_id, size):
        glBindBuffer(GL_ARRAY_BUFFER, buffer_id)
        glEnableVertexAttribArray(location)
        glVertexAttribPointer(location, size, GL_FLOAT, GL_FALSE, 0, None)

    def draw(self):
        glBindVertexArray(self.vao)
        glDrawElements(GL_TRIANGLES, self.index_count, GL_UNSIGNED_INT, None)

    def close(self):
        if self.ibo.value:
            glDeleteBuffers(1, (GLuint * 1)(self.ibo.value))
        if self.vao.value:
            glDeleteVertexArrays(1, (GLuint * 1)(self.vao.value))
        self.ibo = GLuint()
        self.vao = GLuint()


class AnimeWorldRenderer:
    """Render the existing chunks with wrap/rim/spec material shading."""

    DEFAULT_UNIFORMS = {
        "u_ambient_strength": 0.38,
        "u_rim_strength": 0.24,
        "u_spec_exp": 36.0,
        "u_spec_intensity": 0.20,
        "u_wrap_gamma": 1.20,
    }

    def __init__(self, scene, manager):
        self.scene = scene
        self.manager = manager
        self.program = load_program(SHADER_DIR / "world.vert", SHADER_DIR / "world.frag")
        self.uniforms = dict(self.DEFAULT_UNIFORMS)
        self._geometry = {}
        self._materials = {}
        self._debug = False
        self._build_material_map()

    def _check_gl(self, stage):
        if self._debug:
            error = glGetError()
            if error != GL_NO_ERROR:
                raise RuntimeError(f"Anime world GL error at {stage}: 0x{error:04x}")

    def _build_material_map(self):
        self._materials.clear()
        for name, faces in getattr(self.scene, "block", {}).items():
            for group in faces:
                self._materials[id(group)] = material_for_name(name)
        overlay = getattr(self.scene, "grass_side_overlay", None)
        if overlay is not None:
            self._materials[id(overlay)] = ORGANIC

    def _prune_geometry(self):
        stale = [key for key, (reference, _) in self._geometry.items() if reference() is None]
        for key in stale:
            _, geometry = self._geometry.pop(key)
            geometry.close()

    def _geometry_for(self, vertex_list):
        key = id(vertex_list)
        record = self._geometry.get(key)
        if record is not None and record[0]() is vertex_list:
            return record[1]
        if record is not None:
            record[1].close()
        geometry = _VAOGeometry(vertex_list)
        self._geometry[key] = (weakref.ref(vertex_list), geometry)
        return geometry

    def _visible_chunks(self):
        handler = self.scene.cubes
        player_pos = self.scene.player.position
        render_distance = settings.CHUNKS_RENDER_DISTANCE
        chunks = list(handler._iter_chunks_near(player_pos, render_distance))
        if not chunks:
            handler.visible_water_chunks = []
            return []
        handler.frustum.extract()
        bounds = np.asarray([handler.chunk_bounds(chunk) for chunk in chunks], dtype=np.float32)
        if settings.DISTANCE_CULLING:
            px, py, pz = player_pos
            dx = np.maximum(np.maximum(bounds[:, 0] - px, px - bounds[:, 3]), 0.0)
            dy = np.maximum(np.maximum(bounds[:, 1] - py, py - bounds[:, 4]), 0.0)
            dz = np.maximum(np.maximum(bounds[:, 2] - pz, pz - bounds[:, 5]), 0.0)
            mask = dx * dx + dy * dy + dz * dz <= render_distance * render_distance
        else:
            mask = np.ones(len(chunks), dtype=bool)
        mask &= handler.frustum.cube_in_frustum_batch(bounds)
        centers = (bounds[:, :3] + bounds[:, 3:]) * 0.5 - np.asarray(player_pos)
        distance = np.sum(centers * centers, axis=1)
        selected = np.nonzero(mask)[0]
        selected = selected[np.argsort(distance[selected], kind="stable")]
        visible = [chunks[int(index)] for index in selected]
        handler.visible_water_chunks = list(reversed(visible))
        return visible

    def _uniform1f(self, name, value):
        location = uniform_location(self.program, name)
        if location >= 0:
            glUniform1f(location, float(value))

    def _uniform1i(self, name, value):
        location = uniform_location(self.program, name)
        if location >= 0:
            glUniform1i(location, int(value))

    def _uniform3f(self, name, values):
        location = uniform_location(self.program, name)
        if location >= 0:
            glUniform3f(location, *(float(component) for component in values[:3]))

    def _begin_material_pass(self):
        scene = self.scene
        cycle = scene.dayNight
        self._check_gl("before material program")
        use_program(self.program)
        self._check_gl("bind material program")
        projection = matrix_from_fixed_function(GL_PROJECTION_MATRIX)
        self._check_gl("read projection matrix")
        upload_matrix(self.program, "u_projection", projection)
        self._check_gl("upload projection matrix")
        view = matrix_from_fixed_function(GL_MODELVIEW_MATRIX)
        self._check_gl("read view matrix")
        upload_matrix(self.program, "u_view", view)
        self._check_gl("upload view matrix")
        self._uniform3f("u_camera_position", scene.player.position)
        self._uniform3f("u_sky_color", cycle.sky_color)
        brightness = float(cycle.sky_brightness)
        self._uniform3f("u_sun_color", (
            0.06 + 0.94 * brightness,
            0.07 + 0.86 * brightness,
            0.12 + 0.72 * brightness,
        ))
        self._uniform3f("u_sun_direction", cycle.light_direction)
        self._uniform3f("u_fog_color", scene.light.fog_color)
        self._uniform1f("u_fog_start", scene.light.fog_start)
        self._uniform1f("u_fog_end", scene.light.fog_end)
        self._uniform1f("u_torch_strength", 1.0 if settings.DYNAMIC_LIGHTING else 0.0)
        self._uniform1i("texture0", 0)
        for name, value in self.uniforms.items():
            self._uniform1f(name, value)
        self._check_gl("material uniforms")

    def _draw_batch(self, batch, cutoff, alpha_scale=1.0):
        for _mode, group, vertex_list in batch._entries:
            if not bind_group_texture(group):
                continue
            material = self._materials.get(id(group), STONE)
            self._uniform1i("u_material_id", material)
            self._uniform1f("u_alpha_cutoff", cutoff)
            self._uniform1f("u_alpha_scale", alpha_scale)
            self._geometry_for(vertex_list).draw()
            self._check_gl("indexed batch draw")

    def render_chunks(self):
        self._prune_geometry()
        visible = self._visible_chunks()
        self._begin_material_pass()

        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)
        for chunk in visible:
            for _mode, group, vertex_list in chunk.batch._entries:
                if bind_group_texture(group):
                    self._uniform1i("u_material_id", self._materials.get(id(group), STONE))
                    self._uniform1f("u_alpha_cutoff", 0.01)
                    self._uniform1f("u_alpha_scale", 1.0)
                    self._geometry_for(vertex_list).draw()
                    self._check_gl("opaque indexed draw")
        for chunk in visible:
            self._draw_batch(chunk.cutout_batch, 0.5)

        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-1.0, -1.0)
        for chunk in visible:
            self._draw_batch(chunk.overlay_batch, 0.1)
        glDisable(GL_POLYGON_OFFSET_FILL)

        glDepthMask(GL_FALSE)
        for chunk in reversed(visible):
            self._draw_batch(chunk.water_batch, 0.01, alpha_scale=0.82)
        glDepthMask(GL_TRUE)
        glBindVertexArray(0)
        use_program(0)

    def render_scene(self, dt=0.0):
        """Render anime 3D, then preserve the original overlays and mod hooks."""
        scene = self.scene
        if self.manager.anime_hud is not None:
            self.manager.anime_hud.begin_frame()
        # Scene.set3d() also resets the legacy modelview matrix before the
        # existing camera controller applies its transform.
        scene.set3d()
        scene.player.updateView()

        # The original shadow pass restores FBO 0, so it runs before binding
        # the optional anime scene-color FBO.
        scene.renderShadowMap()
        self._check_gl("shadow pass")
        post = self.manager.postprocess
        post_active = bool(post is not None and post.begin())
        try:
            scene.drawAtmosphereSky()
            self._check_gl("atmosphere")
            scene.drawCelestialSky()
            self._check_gl("celestial sky")
            scene.clouds.render(scene.player, scene.dayNight)
            self._check_gl("clouds")
            self.render_chunks()

            # Existing entities, particles and mods retain their GLSL 120 path.
            scene.light.begin_render()
            try:
                for entity in scene._visible_entities():
                    entity.render(dt)
                scene.particles.drawParticles(dt)
                try:
                    scene.stuffBatch.draw()
                except pyglet.gl.lib.GLException:
                    logging.exception("GL batch draw failed in anime world pass")
                if scene.mod_loader is not None:
                    scene.mod_loader.post("render_world", scene=scene, dt=dt)
            finally:
                scene.light.end_render()
            scene.stuffBatch.reset()
        finally:
            if post_active:
                post.end()

        if scene.show_hitboxes:
            scene.drawEntityHitboxes()
        scene.set2d()
        scene.player.renderHeldItem()
        if scene.in_water:
            scene.drawWaterOverlay()
        if getattr(scene.player, "hurt_time", 0) > 0:
            if self.manager.anime_hud is not None:
                self.manager.anime_hud.draw_damage_feedback(scene.player.hurt_time)
            else:
                scene.drawDamageOverlay()
        return True

    def close(self):
        for _, geometry in self._geometry.values():
            geometry.close()
        self._geometry.clear()
        if self.program is not None:
            self.program.delete()
            self.program = None
