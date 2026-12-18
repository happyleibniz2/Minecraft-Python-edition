import time

import numpy as np
from OpenGL.GL import *
from functions import cube_vertices
from game.graphics import DisposableBatch
from game.blocks.MeshCompiler import compile_chunk_builders
from game.Lighting.SectionLighting import BLOCK_EMISSION

# Bit i corresponds to the existing texture/vertex face index i.
_VISIBLE_FACES = [tuple(i for i in range(6) if mask & (1 << i)) for mask in range(64)]
_QUAD_UV = ('t2f', (0, 0, 1, 0, 1, 1, 0, 1))
_CUSTOM_SHAPES = {'torch', 'lever', 'button', 'wire', 'tall_grass'}

class RenderChunk:
    FACE_DIRECTIONS = (
        (-1, 0, 0, 0), (1, 0, 0, 1),
        (0, -1, 0, 2), (0, 1, 0, 3),
        (0, 0, -1, 4), (0, 0, 1, 5),
    )

    def __init__(self, cx, cy, cz, size, gl):
        self.cx, self.cy, self.cz = cx, cy, cz
        self.size = size  # (wx, wy, wz) in blocks
        self.gl = gl
        self.cubes = {}          # world pos -> Cube
        self._detail_cubes = {}  # insertion order matters for blended geometry
        self.block_slots = np.full((size[1], size[2], size[0]), None, dtype=object)
        # A compact, save-specific palette mirrors membership. Relighting or
        # rebuilding the mesh must not invalidate an unchanged disk snapshot.
        self._save_ids = {'': 0}
        self._save_codes = np.zeros(self.block_slots.shape, dtype='<u2')
        self._frozen_blocks = None
        self.opaque = np.zeros(self.block_slots.shape, dtype=bool)
        self.emission = np.zeros(self.block_slots.shape, dtype=np.uint8)
        self.batch = DisposableBatch()
        self.cutout_batch = DisposableBatch()
        self.water_batch = DisposableBatch()
        self.overlay_batch = DisposableBatch()
        self.dirty = True
        self.vertex_count = 0
        self.revision = 0
        self._rebuild_items = None
        self._rebuild_index = 0
        self._rebuild_revision = 0
        self.rebuild_restarts = 0
        self._build_batches = None
        self._builders = None

    def _slot_index(self, pos):
        return (pos[1] - self.cy * self.size[1],
                pos[2] - self.cz * self.size[2],
                pos[0] - self.cx * self.size[0])

    def set_cube(self, pos, cube, mark=True):
        self.cubes[pos] = cube
        slot = self._slot_index(pos)
        self.block_slots[slot] = cube
        self._save_codes[slot] = self._save_ids.setdefault(cube.name, len(self._save_ids))
        self._frozen_blocks = None
        solid = getattr(cube, 'type', 'solid') == 'solid'
        self.opaque[slot] = solid
        if not solid or cube.name in _CUSTOM_SHAPES:
            self._detail_cubes[pos] = cube
        else:
            self._detail_cubes.pop(pos, None)
        self.emission[slot] = BLOCK_EMISSION.get(cube.name, 0)
        if mark:
            self.mark_dirty()

    def add_cube(self, pos, cube):
        self.set_cube(pos, cube)

    def remove_cube(self, pos):
        if pos in self.cubes:
            del self.cubes[pos]
            self._detail_cubes.pop(pos, None)
            slot = self._slot_index(pos)
            self.block_slots[slot] = None
            self._save_codes[slot] = 0
            self._frozen_blocks = None
            self.opaque[slot] = False
            self.emission[slot] = 0
            self.mark_dirty()

    def freeze_blocks(self):
        if self._frozen_blocks is None:
            self._frozen_blocks = (tuple(self._save_ids), self._save_codes.tobytes())
        return self._frozen_blocks

    def mark_dirty(self):
        self.revision += 1
        if self.dirty:
            # Dirty portal boundaries already fail open until the mesh commits.
            return
        self.dirty = True
        handler = getattr(self.gl, "cubes", None)
        if handler is not None:
            handler._dirty_chunks.add(self)
            handler.visibility_changed(self)

    def rebuild(self):
        """Synchronously rebuild this chunk, primarily for loading/tests."""
        self._start_rebuild()
        while not self.rebuild_step(max(1, len(self._rebuild_items)), time_budget=0):
            pass

    def rebuild_step(self, cube_budget=256, time_budget=0):
        """Advance meshing without monopolizing an entire render frame."""
        if (self._rebuild_items is not None
                and self.revision != self._rebuild_revision):
            self.rebuild_restarts += 1
            self._rebuild_items = None
            self._build_batches = None
            self._builders = None
        if self._rebuild_items is None:
            self._start_rebuild()

        end = min(self._rebuild_index + cube_budget, len(self._rebuild_items))
        global_cubes = self.gl.cubes.cubes
        handler = self.gl.cubes
        deadline = time.perf_counter() + time_budget if time_budget > 0 else None

        start = self._rebuild_index
        actual_end = start
        for index in range(start, end):
            cube, mask = self._rebuild_items[index]
            pos = cube.p
            if cube.name in ("torch", "lever", "button"):
                self._add_torch(cube, handler)
            elif cube.name == "wire":
                self._add_wire(cube, handler)
            elif cube.name == "tall_grass":
                self._add_cross_plant(cube, handler)
            else:
                vertices = None
                for fi in _VISIBLE_FACES[mask]:
                    if cube.type != 'solid':
                        dx, dy, dz, _ = self.FACE_DIRECTIONS[fi]
                        neighbor = global_cubes.get((pos[0] + dx, pos[1] + dy, pos[2] + dz))
                        if not handler.should_render_face(cube, neighbor, fi):
                            continue
                    if cube.name == "water":
                        face_vertices = handler.get_face_vertices(cube, fi)
                    else:
                        if vertices is None:
                            vertices = cube_vertices(pos)
                        face_vertices = vertices[fi]
                    self._add_face(cube, fi, handler, face_vertices)
            actual_end = index + 1
            if (deadline is not None and (actual_end - start) % 8 == 0
                    and time.perf_counter() >= deadline):
                break
        self._rebuild_index = actual_end

        if actual_end < len(self._rebuild_items):
            return False

        if self.revision != self._rebuild_revision:
            self.rebuild_restarts += 1
            # Keep the last valid GPU batches when the snapshot changes during
            # meshing. A fresh rebuild starts on the next frame.
            self._rebuild_items = None
            self._build_batches = None
            self._builders = None
            return True

        try:
            self.vertex_count = self._flush_builders()
        except Exception:
            for batch in self._build_batches:
                batch.dispose()
            self._build_batches = self._rebuild_items = self._builders = None
            raise
        previous_batches = (
            self.batch, self.cutout_batch, self.water_batch, self.overlay_batch,
        )
        self.batch, self.cutout_batch, self.water_batch, self.overlay_batch = self._build_batches
        self.dirty = False
        handler = getattr(self.gl, "cubes", None)
        if handler is not None:
            handler._dirty_chunks.discard(self)
            handler.visibility_changed(self)
        self.rebuild_restarts = 0
        self._rebuild_items = None
        self._build_batches = None
        self._builders = None
        for batch in previous_batches:
            batch.dispose()
        return True

    def _start_rebuild(self):
        # Determine all six opaque neighbors in bulk, including the adjoining
        # section faces. The mesh revision guards this snapshot between slices.
        solid = self.opaque
        open_cells = np.ones(tuple(length + 2 for length in solid.shape), dtype=np.uint8)
        open_cells[1:-1, 1:-1, 1:-1] = ~solid
        for dx, dy, dz, fi in self.FACE_DIRECTIONS:
            neighbor = self.gl.cubes.render_chunks.get((self.cx + dx, self.cy + dy, self.cz + dz))
            if neighbor is not None:
                axis = (2, 2, 0, 0, 1, 1)[fi]  # y, z, x storage
                border = [slice(1, -1)] * 3
                border[axis] = -1 if fi % 2 else 0
                open_cells[tuple(border)] = ~neighbor.opaque.take(0 if fi % 2 else -1, axis=axis)
        masks = (open_cells[1:-1, 1:-1, :-2] | (open_cells[1:-1, 1:-1, 2:] << 1)
                 | (open_cells[:-2, 1:-1, 1:-1] << 2) | (open_cells[2:, 1:-1, 1:-1] << 3)
                 | (open_cells[1:-1, :-2, 1:-1] << 4) | (open_cells[1:-1, 2:, 1:-1] << 5))
        visible = solid & (masks != 0)
        self._rebuild_items = list(zip(self.block_slots[visible], masks[visible].tolist()))
        for p, cube in self._detail_cubes.items():
            slot = self._slot_index(p)
            if not visible[slot]:
                # Special shapes render even when enclosed. Water/cutouts
                # retain the insertion order of their original blended pass.
                self._rebuild_items.append((cube, int(masks[slot])))
        self._rebuild_index = 0
        self._rebuild_revision = self.revision
        self._build_batches = tuple(DisposableBatch(self.gl.cubes.mesh_buffers) for _ in range(4))
        self._builders = {}
        light = getattr(self.gl, 'light', None)
        self._bake_light = getattr(light, 'bake_chunk_lighting', None)
        if self._bake_light and light.lightSources:
            # The legacy radial torch contribution is sampled at the exact
            # floating-point vertex, not the voxel center.
            self._bake_light = None

    def _texcoords(self, handler, vertices, cube):
        if self._bake_light:
            return _QUAD_UV
        return handler.get_light_coordinates(vertices, cube)

    def _add_face(self, cube, face_index, handler, face_vertices):
        """Add a single face quad to the batch."""
        tex_group = handler.get_face_texture(cube, face_index)

        if cube.name == "water":
            clr = handler.get_water_face_color(cube.p, face_index)
        else:
            if face_index == 3:   # top
                clr = handler.top_color
                shade = 1.0
            elif face_index == 2: # bottom
                clr = handler.bottom_color
                shade = 0.5
            elif face_index in (0, 4):  # left or back
                clr = handler.ns_color
                shade = 0.8
            else:  # right or front
                clr = handler.ew_color
                shade = 0.6

            tinted = handler.get_block_face_color(cube, face_index, shade)
            if tinted is not None:
                clr = tinted

        tex_coords = _QUAD_UV if cube.name == "water" else self._texcoords(handler, face_vertices, cube)
        if cube.name == "water":
            batch = self._build_batches[2]
        elif cube.type == "alpha":
            batch = self._build_batches[1]
        else:
            batch = self._build_batches[0]
        sway = handler.get_sway_attribute(face_vertices, cube)
        self._queue_quad(batch, tex_group, face_vertices, tex_coords, clr, sway)

        # Only grass sides can request the extra overlay pass.
        if cube.name != 'grass' or face_index in (2, 3):
            return
        overlay = handler.get_grass_overlay(cube, face_index, shade)
        if overlay is not None:
            overlay_group, overlay_color = overlay
            self._queue_quad(
                self._build_batches[3], overlay_group, face_vertices,
                tex_coords, overlay_color, sway,
            )

    def _add_torch(self, cube, handler):
        """Render a standing torch as two crossed transparent planes."""
        x, y, z = cube.p
        bottom = y - 0.5
        top = bottom + 0.625
        half_width = 0.32
        quads = (
            (x - half_width, bottom, z - half_width,
             x + half_width, bottom, z + half_width,
             x + half_width, top, z + half_width,
             x - half_width, top, z - half_width),
            (x - half_width, bottom, z + half_width,
             x + half_width, bottom, z - half_width,
             x + half_width, top, z - half_width,
             x - half_width, top, z + half_width),
        )
        texture = handler.get_face_texture(cube, 3)
        for vertices in quads:
            self._queue_quad(
                self._build_batches[1], texture, vertices,
                self._texcoords(handler, vertices, cube), handler.top_color,
            )

    def _add_wire(self, cube, handler):
        """Render wire as a flat textured quad just above its support block."""
        x, y, z = cube.p
        height = y - 0.49
        vertices = (
            x - 0.5, height, z - 0.5, x + 0.5, height, z - 0.5,
            x + 0.5, height, z + 0.5, x - 0.5, height, z + 0.5,
        )
        self._queue_quad(
            self._build_batches[1], handler.get_face_texture(cube, 3), vertices,
            self._texcoords(handler, vertices, cube), handler.top_color,
        )

    def _add_cross_plant(self, cube, handler):
        """Render Minecraft short grass as two crossed full-height planes."""
        x, y, z = cube.p
        bottom, top = y - 0.5, y + 0.5
        half = 0.5
        quads = (
            (x - half, bottom, z - half, x + half, bottom, z + half,
             x + half, top, z + half, x - half, top, z - half),
            (x - half, bottom, z + half, x + half, bottom, z - half,
             x + half, top, z - half, x - half, top, z + half),
        )
        texture = handler.get_face_texture(cube, 3)
        color = handler.get_block_face_color(cube, 3, 1.0) or handler.top_color
        for vertices in quads:
            sway = handler.get_sway_attribute(vertices, cube)
            self._queue_quad(
                self._build_batches[1], texture, vertices,
                self._texcoords(handler, vertices, cube), color, sway,
            )

    def _queue_quad(self, batch, texture, vertices, tex_coords, color, sway=None):
        """Aggregate equal render state into one large static vertex list."""
        sway_format = sway[0] if sway is not None else None
        key = (batch, texture, tex_coords[0], color[0], sway_format)
        builder = self._builders.get(key)
        if builder is None:
            builder = self._builders[key] = {
                "batch": batch,
                "texture": texture,
                "vertices": [],
                "tex_format": tex_coords[0],
                "tex_coords": [],
                "color_format": color[0],
                "colors": [],
                "sway_format": sway_format,
                "sway": [],
            }
        builder["vertices"].extend(vertices)
        builder["tex_coords"].extend(tex_coords[1])
        builder["colors"].extend(color[1])
        if sway is not None:
            builder["sway"].extend(sway[1])

    def _flush_builders(self):
        vertex_count = 0
        compiled = compile_chunk_builders(self._builders)
        for batch, mesh in compiled.items():
            if self._bake_light and batch is not self._build_batches[2]:
                self._bake_light(mesh.vertices)
            batch.add_compiled(mesh)
            vertex_count += mesh.vertex_count
        return vertex_count

    def render_opaque(self):
        if self.batch.vertex_lists:
            self.batch.draw()

    def render_cutout(self):
        if self.cutout_batch.vertex_lists:
            self.cutout_batch.draw()

    def render_shadow(self):
        if self.batch.vertex_lists:
            self.batch.draw()
        if self.cutout_batch.vertex_lists:
            self.cutout_batch.draw()

    def render_overlay(self):
        if self.overlay_batch.vertex_lists:
            self.overlay_batch.draw()

    def render_water(self):
        if self.water_batch.vertex_lists:
            self.water_batch.draw()

    def close(self):
        batches = (self.batch, self.cutout_batch, self.water_batch, self.overlay_batch)
        if self._build_batches is not None:
            batches += tuple(self._build_batches)
        for batch in batches:
            batch.dispose()
        self.block_slots.fill(None)
        self._frozen_blocks = None
        self._save_codes.fill(0)
        self._save_ids = {'': 0}
        self.opaque.fill(False)
        self.emission.fill(0)
        self.cubes.clear()
        self._detail_cubes.clear()
        self._rebuild_items = None
        self._builders = None
        self._build_batches = None
        self.vertex_count = 0
