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
from game.blocks.MeshCompiler import CompiledMesh, CompiledRange
from game.graphics import DisposableBatch
from rendering.visual_styles.gl_utils import (
    bind_group_texture,
    load_program,
    matrix_from_fixed_function,
    uniform_location,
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
    if name in ("diamond_ore", "emerald_ore", "glowstone", "lamp", "torch"):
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
    """One VAO shared by every texture range in an interleaved chunk VBO.

    The compatibility context supports ``GL_QUADS`` with GLSL 330 shaders, so
    duplicating every quad into a private index buffer is unnecessary. Drawing
    the original ranges directly also avoids a VAO and index-buffer allocation
    for every texture in every chunk.
    """

    def __init__(self, vertex_list):
        previous_vao = GLint()
        previous_vbo = GLint()
        glGetIntegerv(GL_VERTEX_ARRAY_BINDING, ctypes.byref(previous_vao))
        glGetIntegerv(GL_ARRAY_BUFFER_BINDING, ctypes.byref(previous_vbo))
        self.vao = GLuint()
        self.interleaved = getattr(vertex_list, "_interleaved", False)
        glGenVertexArrays(1, self.vao)
        glBindVertexArray(self.vao)

        stride = vertex_list._stride if self.interleaved else 0
        # Interleaved ranges share their owner's complete VBO. The range's
        # first vertex is supplied to glDrawArrays instead of baked into a VAO.
        self._attribute(0, vertex_list._position_vbo, vertex_list._position_size,
                        stride=stride)
        if vertex_list._color_vbo:
            self._attribute(1, vertex_list._color_vbo, vertex_list._color_size,
                            stride=stride, offset=12 if self.interleaved else 0)
        if vertex_list._texcoord_vbo:
            self._attribute(2, vertex_list._texcoord_vbo, vertex_list._texcoord_size,
                            stride=stride, offset=28 if self.interleaved else 0)
        glBindVertexArray(previous_vao.value)
        glBindBuffer(GL_ARRAY_BUFFER, previous_vbo.value)

    @staticmethod
    def _attribute(location, buffer_id, size, stride=0, offset=0):
        glBindBuffer(GL_ARRAY_BUFFER, buffer_id)
        glEnableVertexAttribArray(location)
        pointer = ctypes.c_void_p(offset) if stride else None
        glVertexAttribPointer(location, size, GL_FLOAT, GL_FALSE, stride, pointer)

    def bind(self):
        glBindVertexArray(self.vao)

    def draw(self, mode, vertex_list):
        first = vertex_list.first if self.interleaved else 0
        glDrawArrays(mode, first, vertex_list.count)

    def close(self):
        if self.vao.value:
            glDeleteVertexArrays(1, (GLuint * 1)(self.vao.value))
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
        uniform_names = {
            "u_projection", "u_view", "u_camera_position", "u_sky_color",
            "u_sun_color", "u_sun_direction", "u_fog_color", "u_fog_start",
            "u_fog_end", "u_torch_strength", "u_material_id", "u_alpha_cutoff",
            "u_alpha_scale", "texture0", *self.DEFAULT_UNIFORMS,
        }
        # glGetUniformLocation is a driver query, not a cheap dictionary read.
        # Locations are constant for the lifetime of the linked program.
        self._uniform_locations = {
            name: uniform_location(self.program, name) for name in uniform_names
        }
        self._geometry = {}
        self._geometry_prune_countdown = 0
        self.merge_visible_meshes = True
        self._merge_candidate = None
        self._merge_stable_frames = 0
        self._merged_signature = None
        self._merged_batches = {}
        self._water_chunks = ()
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
        # Rebuilt meshes are replaced lazily by _geometry_for. A periodic prune
        # avoids walking every cached section again on every rendered frame.
        self._geometry_prune_countdown -= 1
        if self._geometry_prune_countdown > 0:
            return
        self._geometry_prune_countdown = 120
        stale = [key for key, (reference, _) in self._geometry.items() if reference() is None]
        for key in stale:
            _, geometry = self._geometry.pop(key)
            geometry.close()

    def _geometry_for(self, vertex_list):
        owner = getattr(vertex_list, "owner", vertex_list)
        key = id(owner)
        record = self._geometry.get(key)
        if record is not None and record[0]() is owner:
            return record[1]
        if record is not None:
            record[1].close()
        geometry = _VAOGeometry(vertex_list)
        self._geometry[key] = (weakref.ref(owner), geometry)
        return geometry

    def _visible_chunks(self):
        handler = self.scene.cubes
        visible = handler.select_visible_chunks(
            self.scene.player.position, settings.CHUNKS_RENDER_DISTANCE,
        )
        handler.visible_water_chunks = list(reversed(visible))
        return visible

    def _uniform1f(self, name, value):
        location = self._uniform_locations.get(name, -1)
        if location >= 0:
            glUniform1f(location, float(value))

    def _uniform1i(self, name, value):
        location = self._uniform_locations.get(name, -1)
        if location >= 0:
            glUniform1i(location, int(value))

    def _uniform3f(self, name, values):
        location = self._uniform_locations.get(name, -1)
        if location >= 0:
            glUniform3f(location, *(float(component) for component in values[:3]))

    def _uniform_matrix(self, name, values):
        location = self._uniform_locations.get(name, -1)
        if location >= 0:
            glUniformMatrix4fv(location, 1, GL_FALSE, values)

    def _begin_material_pass(self):
        scene = self.scene
        cycle = scene.dayNight
        self._check_gl("before material program")
        use_program(self.program)
        self._check_gl("bind material program")
        projection = matrix_from_fixed_function(GL_PROJECTION_MATRIX)
        self._check_gl("read projection matrix")
        self._uniform_matrix("u_projection", projection)
        self._check_gl("upload projection matrix")
        view = matrix_from_fixed_function(GL_MODELVIEW_MATRIX)
        self._check_gl("read view matrix")
        self._uniform_matrix("u_view", view)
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

    def _draw_entries(self, entries, cutoff, alpha_scale=1.0, group_textures=False):
        """Draw ranges while reusing texture, material and VAO state."""
        entries = list(entries)
        if group_textures:
            # Stable grouping preserves chunk order within each texture. It is
            # safe for opaque and binary-cutout passes, just like the original
            # renderer's cross-chunk texture batching.
            entries.sort(key=lambda entry: id(entry[1]))
        self._uniform1f("u_alpha_cutoff", cutoff)
        self._uniform1f("u_alpha_scale", alpha_scale)
        bound_group = object()
        active_geometry = None
        for mode, group, vertex_list in entries:
            if group is not bound_group:
                if not bind_group_texture(group):
                    continue
                bound_group = group
                self._uniform1i(
                    "u_material_id", self._materials.get(id(group), STONE)
                )
            geometry = self._geometry_for(vertex_list)
            if geometry is not active_geometry:
                geometry.bind()
                active_geometry = geometry
            geometry.draw(mode, vertex_list)
            self._check_gl("quad range draw")

    def _draw_batch(self, batch, cutoff, alpha_scale=1.0, group_textures=False):
        self._draw_entries(
            batch._entries, cutoff, alpha_scale, group_textures=group_textures,
        )

    @staticmethod
    def _mesh_signature(visible):
        # A dirty chunk still draws its last *committed* batches while the new
        # mesh is built. Its edit revision doesn't change again at the swap.
        return tuple(
            (chunk.batch, chunk.cutout_batch, chunk.overlay_batch) for chunk in visible
        )

    @staticmethod
    def _merge_pass(visible, batch_name):
        """Concatenate one visible pass into texture-grouped quad ranges."""
        entries = [
            entry for chunk in visible
            for entry in getattr(chunk, batch_name)._entries
        ]
        entries.sort(key=lambda entry: id(entry[1]))
        total = sum(entry[2].count for entry in entries)
        vertices = np.empty((total, 12), dtype=np.float32)
        ranges = []
        first = 0
        for mode, group, vertex_list in entries:
            owner = getattr(vertex_list, "owner", None)
            source = getattr(owner, "vertices", None)
            if source is None:
                return None
            count = int(vertex_list.count)
            end = first + count
            vertices[first:end] = source[
                vertex_list.first:vertex_list.first + count
            ]
            if ranges and ranges[-1].group is group and ranges[-1].mode == mode:
                previous = ranges[-1]
                ranges[-1] = CompiledRange(
                    mode, group, previous.first, previous.count + count,
                )
            else:
                ranges.append(CompiledRange(mode, group, first, count))
            first = end
        batch = DisposableBatch()
        if total:
            batch.add_compiled(CompiledMesh(vertices, tuple(ranges)))
        return batch

    def _update_merged_passes(self, visible, signature):
        if not self.merge_visible_meshes or signature == self._merged_signature:
            return
        if signature == self._merge_candidate:
            self._merge_stable_frames += 1
        else:
            self._merge_candidate = signature
            self._merge_stable_frames = 1
        if self._merge_stable_frames < 2:
            return

        # Build first, then release the previous arena. Changing cameras or
        # dirty meshes simply use the ordinary path until the set stabilizes.
        merged = {
            name: (signature, self._merge_pass(visible, name))
            for name in ("batch", "cutout_batch")
        }
        overlay_groups = {
            id(entry[1]) for chunk in visible
            for entry in chunk.overlay_batch._entries
        }
        # Reordering different translucent textures could change blending, but
        # the normal grass overlay has one texture and can be merged exactly.
        merged["overlay_batch"] = (
            signature,
            self._merge_pass(visible, "overlay_batch")
            if len(overlay_groups) <= 1 else None,
        )
        previous = self._merged_batches
        self._merged_batches = merged
        self._merged_signature = signature
        for _old_signature, batch in previous.values():
            if batch is not None:
                batch.dispose()

    def _merged_entries(self, batch_name, signature):
        if not self.merge_visible_meshes:
            return None
        record = self._merged_batches.get(batch_name)
        if record is None or record[0] != signature or record[1] is None:
            return None
        return record[1]._entries

    def render_chunks(self):
        self._prune_geometry()
        visible = self._visible_chunks()
        signature = self._mesh_signature(visible)
        self._update_merged_passes(visible, signature)
        self._begin_material_pass()

        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)
        opaque = self._merged_entries("batch", signature)
        self._draw_entries(
            opaque if opaque is not None else
            (entry for chunk in visible for entry in chunk.batch._entries),
            0.01, group_textures=opaque is None,
        )
        cutout = self._merged_entries("cutout_batch", signature)
        self._draw_entries(
            cutout if cutout is not None else
            (entry for chunk in visible for entry in chunk.cutout_batch._entries),
            0.5, group_textures=cutout is None,
        )

        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-1.0, -1.0)
        overlay = self._merged_entries("overlay_batch", signature)
        if overlay is not None:
            self._draw_entries(overlay, 0.1)
        else:
            for chunk in visible:
                self._draw_batch(chunk.overlay_batch, 0.1)
        glDisable(GL_POLYGON_OFFSET_FILL)

        # Water remains back-to-front and is submitted after the far-depth sky
        # and clouds so transparent surfaces retain their background.
        self._water_chunks = [chunk for chunk in reversed(visible) if chunk.water_batch._entries]
        glBindVertexArray(0)
        use_program(0)

    def render_water_chunks(self):
        chunks = getattr(self, "_water_chunks", ())
        if not chunks:
            return
        # The sky/cloud programs don't modify this program's world uniforms.
        use_program(self.program)
        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_FALSE)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        self._draw_entries((entry for chunk in chunks for entry in chunk.water_batch._entries),
                           0.01, alpha_scale=0.82)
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
            self.render_chunks()
            # These far-depth passes are early-Z culled by the opaque chunks.
            scene.drawSky()
            self._check_gl("atmosphere and celestial sky")
            scene.clouds.render(scene.player, scene.dayNight)
            self._check_gl("clouds")
            self.render_water_chunks()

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
        for _signature, batch in self._merged_batches.values():
            if batch is not None:
                batch.dispose()
        self._merged_batches.clear()
        self._merged_signature = None
        for _, geometry in self._geometry.values():
            geometry.close()
        self._geometry.clear()
        if self.program is not None:
            self.program.delete()
            self.program = None
