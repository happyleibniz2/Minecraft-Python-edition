"""Additive GLSL 330 material renderer for existing voxel VBO data."""

import ctypes
import logging
import weakref
from pathlib import Path

import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import *

import settings
from game.graphics import InterleavedVertexRange, draw_runs, submit_run
from rendering.visual_styles.anime_sky import AnimeSkyRenderer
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
            "u_alpha_scale", "texture0", "movingLightCount", "movingLights[0]", *self.DEFAULT_UNIFORMS,
        }
        # glGetUniformLocation is a driver query, not a cheap dictionary read.
        # Locations are constant for the lifetime of the linked program.
        self._uniform_locations = {
            name: uniform_location(self.program, name) for name in uniform_names
        }
        self._geometry = {}
        self._geometry_prune_countdown = 0
        self.merge_visible_meshes = True
        self._water_chunks = ()
        self._materials = {}
        self._debug = False
        # Stylized sky + clouds; lazily compiled on first draw and skipped in
        # favour of the original sky whenever the shader is unavailable.
        self.anime_sky = AnimeSkyRenderer(scene)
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
        sources=getattr(getattr(scene,'moving_lights',None),'sources',()) if settings.DYNAMIC_LIGHTING else ()
        self._uniform1i('movingLightCount',len(sources))
        if sources:
            values=(GLfloat*(len(sources)*4))(*(v for source in sources for v in source))
            glUniform4fv(self._uniform_locations['movingLights[0]'],len(sources),values)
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
        combine = self.merge_visible_meshes and all(isinstance(e[2], InterleavedVertexRange) for e in entries)
        runs = draw_runs(entries) if combine else ((entry,) for entry in entries)
        for run in runs:
            mode, group, vertex_list = run[0]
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
            if len(run) == 1:
                geometry.draw(mode, vertex_list)
            else:
                submit_run(run)
            self._check_gl("quad range draw")

    def render_chunks(self):
        self._prune_geometry()
        visible = self._visible_chunks()
        self._begin_material_pass()

        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)
        self._draw_entries(
            (entry for chunk in visible for entry in chunk.batch._entries),
            0.01, group_textures=True,
        )
        self._draw_entries(
            (entry for chunk in visible for entry in chunk.cutout_batch._entries),
            0.5, group_textures=True,
        )

        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-1.0, -1.0)
        self._draw_entries((entry for chunk in visible for entry in chunk.overlay_batch._entries), 0.1)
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
            if scene.mod_loader is not None: scene.mod_loader.post('distant_terrain',scene=scene,dt=dt)
            # These far-depth passes are early-Z culled by the opaque chunks.
            # The anime sky draws the stylized sky *and* clouds in one pass; if
            # its shader is unavailable we fall back to the original atmosphere
            # dome, celestial bodies and volumetric clouds.
            sky_drew = self.anime_sky.render(scene.player, scene.dayNight)
            self._check_gl("anime sky")
            if not sky_drew:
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
                if scene.player.cameraType!=1:
                    scene.render_third_person_player(dt)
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
        if scene.mod_loader is not None:
            scene.mod_loader.post("render_hud", scene=scene, dt=dt)
        return True

    def close(self):
        for _, geometry in self._geometry.values():
            geometry.close()
        self._geometry.clear()
        if self.anime_sky is not None:
            self.anime_sky.close()
        if self.program is not None:
            self.program.delete()
            self.program = None
