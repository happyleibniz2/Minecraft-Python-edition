import heapq
import math
import time
from collections import deque
from itertools import islice

import numpy as np
from OpenGL.GL import *
from functions import roundPos, cube_vertices, adjacent
from game.blocks.Cube import Cube
from game.blocks.RenderChunk import RenderChunk
from game.blocks.FluidState import SOURCE_WATER, water_face_vertices, water_state
from game.blocks.WaterRenderer import WaterRenderer
from game.Frustum import Frustum
from game.graphics import ChunkBufferPool, draw_batches_by_texture
from game.blocks.ChunkVisibility import ChunkVisibilityGraph
from game.blocks.BlockUpdates import BlockUpdateScheduler
from game.blocks.Redstone import (
    RedstoneSimulator, default_block_state, is_solid as redstone_is_solid,
    is_tracked as is_redstone_tracked,
)
from game.world.Biomes import Biomes, getBiomeByTemp
from game.world.BiomeColors import BiomeColorProvider, is_tinted
from game.world.gen_worker import block_entries
import settings  # for DISTANCE_CULLING and CHUNK_RENDER_DISTANCE


class CubeHandler:
    top_color = ('c3f', (1.0,) * 12)
    ns_color = ('c3f', (0.8,) * 12)
    ew_color = ('c3f', (0.6,) * 12)
    bottom_color = ('c3f', (0.5,) * 12)

    def __init__(self, batch, block, opaque, alpha_textures, gl):
        self.block = block
        self.alpha_textures = alpha_textures
        if not hasattr(gl, 'face_tiles'):
            gl.face_tiles = {}
        self.face_tiles = gl.face_tiles
        self.gl = gl

        self.cubes = {}          # world pos -> Cube
        self.collidable = {}     # solid cubes for collision
        self.fluids = {}
        self.fluid_queue = deque()
        self.fluid_pending = set()
        self.fluid_accumulator = 0.0
        self.block_updates = BlockUpdateScheduler()
        self.block_updates.register_handler("block_change", self._apply_scheduled_block_change)
        # Sparse interactive state avoids adding a dictionary to every terrain
        # Cube. Derived redstone levels are rebuilt from authoritative sources.
        self.block_states = {}
        self._redstone_positions = set()
        self.redstone = RedstoneSimulator(self)
        self.redstone_accumulator = 0.0
        self._piston_moving = False
        self.water_tint_cache = {}
        self.biome_cache = {}
        self.sky_heights = {}  # (x, z) -> highest opaque block Y for direct sky
        self.visible_water_chunks = []
        self.water_renderer = WaterRenderer(gl)
        self.biome_colors = BiomeColorProvider()
        self.block_tint_cache = {}
        # Bulk terrain/save insertion coalesces expensive 16^3 lighting
        # snapshots.  The generator flushes this set once per batch.
        self._pending_lighting_sections = {}  # FIFO, deduplicated across insert slices

        # Render chunks
        self.render_chunks = {}
        self.mesh_buffers = ChunkBufferPool()
        # Incremented whenever chunk membership, dirtiness or mesh content may
        # have changed. Visibility can then reuse its sync/BFS results safely.
        self.mesh_revision = 0
        self._visibility_changes = set()
        self._dirty_chunks = set()
        self._visible_selection_key = None
        self._visible_selection = []
        self._nearby_key = None
        # (cx, cz) -> set of cy. Replaces the linear dict scans in render /
        # rebuild_dirty_chunks / chunks_within_distance / render_shadow.
        self._chunks_by_column = {}
        self.RENDER_CHUNK_SIZE = (16, 8, 16)
        self.max_rebuilds_per_frame = 3
        self.rebuild_cube_budget = 512
        self.rebuild_time_budget = 0.0015

        # Conservative AABB frustum culling and revision-cached section portals.
        self.frustum = Frustum()
        self.visibility_graph = ChunkVisibilityGraph()

    def _note_sky_block_added(self, position, cube):
        if cube.type != "solid":
            return
        column = (position[0], position[2])
        if position[1] > self.sky_heights.get(column, settings.WORLD_MIN_Y - 1):
            self.sky_heights[column] = position[1]

    def _note_sky_block_removed(self, position, cube):
        if cube.type != "solid" or self.sky_heights.get((position[0], position[2])) != position[1]:
            return
        column = (position[0], position[2])
        for y in range(position[1] - 1, settings.WORLD_MIN_Y - 1, -1):
            if (position[0], y, position[2]) in self.collidable:
                self.sky_heights[column] = y
                break
        else:
            self.sky_heights.pop(column, None)

    def _invalidate_lighting(self, position):
        light = getattr(self.gl, "light", None)
        if light is not None and hasattr(light, "invalidate_block"):
            light.invalidate_block(position)

    def _get_chunk_key(self, pos):
        x, y, z = pos
        cx = x // self.RENDER_CHUNK_SIZE[0]
        cy = y // self.RENDER_CHUNK_SIZE[1]
        cz = z // self.RENDER_CHUNK_SIZE[2]
        return (cx, cy, cz)

    def _get_or_create_chunk(self, chunk_key):
        chunk = self.render_chunks.get(chunk_key)
        if chunk is not None:
            return chunk
        chunk = RenderChunk(
            chunk_key[0], chunk_key[1], chunk_key[2],
            self.RENDER_CHUNK_SIZE, self.gl,
        )
        self.render_chunks[chunk_key] = chunk
        self._nearby_key = None
        self._dirty_chunks.add(chunk)
        self.visibility_changed(chunk)
        column_key = (chunk_key[0], chunk_key[2])
        column = self._chunks_by_column.get(column_key)
        if column is None:
            self._chunks_by_column[column_key] = {chunk_key[1]}
        else:
            column.add(chunk_key[1])
        return chunk

    def visibility_changed(self, chunk):
        self._visibility_changes.add((chunk.cx, chunk.cy, chunk.cz))
        self.mesh_revision += 1

    def _iter_chunks_near(self, center, radius):
        """Yield populated chunks whose column lies inside the radius box.

        Cost scales with the number of loaded chunks inside the box, not with
        the size of ``render_chunks``. The extra ``+1`` on each end provides a
        small safety margin so that chunks whose AABB grazes the radius but
        whose center sits just outside are not culled by the coarse filter.
        """
        sx, _, sz = self.RENDER_CHUNK_SIZE
        cx0 = int((center[0] - radius) // sx) - 1
        cx1 = int((center[0] + radius) // sx) + 2
        cz0 = int((center[2] - radius) // sz) - 1
        cz1 = int((center[2] + radius) // sz) + 2
        by_column = self._chunks_by_column
        render_chunks = self.render_chunks
        for cx in range(cx0, cx1):
            for cz in range(cz0, cz1):
                column = by_column.get((cx, cz))
                if not column:
                    continue
                for cy in column:
                    chunk = render_chunks.get((cx, cy, cz))
                    if chunk is not None:
                        yield chunk

    def hitTest(self, p, vec, dist=4, include_fluids=False):
        m = 8
        x, y, z = p
        dx, dy, dz = vec
        dx /= m
        dy /= m
        dz /= m
        cubes = self.cubes
        fluids = self.fluids
        prev = None
        # Inline the rounding instead of calling roundPos(): this runs up to
        # dist*8 times per pick-block raycast, several times per frame, and
        # building a temporary tuple only to unpack it again was pure waste.
        for i in range(dist * m):
            key = (round(x), round(y), round(z))
            if key in cubes and (include_fluids or key not in fluids):
                return key, prev
            prev = key
            x += dx
            y += dy
            z += dz
        return None, None

    def first_committed_solid_on_segment(self, start, end, clearance=0.1):
        """Return the first rendered opaque voxel crossed by an exact DDA."""
        delta = tuple(end[index] - start[index] for index in range(3))
        length = sum(value * value for value in delta) ** 0.5
        if length <= 1e-9:
            return None, None
        stop_t = max(0.0, 1.0 - clearance / length)
        cell = [math.floor(start[index] + 0.5) for index in range(3)]
        end_cell = [math.floor(end[index] + 0.5) for index in range(3)]
        steps = [1 if value > 0 else -1 if value < 0 else 0 for value in delta]
        t_max = []
        t_delta = []
        for axis, value in enumerate(delta):
            if value > 0:
                boundary = cell[axis] + 0.5
                t_max.append((boundary - start[axis]) / value)
                t_delta.append(1.0 / value)
            elif value < 0:
                boundary = cell[axis] - 0.5
                t_max.append((boundary - start[axis]) / value)
                t_delta.append(-1.0 / value)
            else:
                t_max.append(float("inf"))
                t_delta.append(float("inf"))

        max_steps = sum(abs(end_cell[index] - cell[index]) for index in range(3)) + 3
        for _ in range(max_steps):
            crossing = min(t_max)
            if crossing >= stop_t:
                break
            for axis in range(3):
                if abs(t_max[axis] - crossing) <= 1e-10:
                    cell[axis] += steps[axis]
                    t_max[axis] += t_delta[axis]
            position = tuple(cell)
            cube = self.cubes.get(position)
            if cube is None or cube.type != "solid":
                continue
            chunk = self.render_chunks.get(self._get_chunk_key(position))
            if chunk is not None and not chunk.dirty:
                return position, crossing * length
        return None, None

    REPLACEABLE = ("water", "lava", "tall_grass")

    def queue_block_change(self, position, name=None, priority=10, delay=0):
        return self.block_updates.schedule(
            tuple(position), "block_change", priority, delay, name,
        )

    def _apply_scheduled_block_change(self, position, name):
        if name is None:
            self.remove(position)
        else:
            self.add(position, name, now=True)

    def process_block_updates(self, max_updates=256, time_budget=0.002):
        return self.block_updates.process(
            max_updates=max_updates, time_budget=time_budget,
        )

    def _notify_logic_change(self, position, name):
        self.block_updates.notify_neighbors(position, name, kind="logic", priority=0)
        self.redstone.invalidate(position)

    # ------------------------------------------------------------------
    # Redstone / sparse block state adapter
    # ------------------------------------------------------------------
    def name_at(self, position):
        cube = self.cubes.get(tuple(position))
        return cube.name if cube is not None else None

    def state_at(self, position):
        return self.block_states.get(tuple(position), {})

    def redstone_positions(self):
        return frozenset(self._redstone_positions)

    def _refresh_redstone_collision(self, position):
        cube = self.cubes.get(position)
        if cube is None:
            self.collidable.pop(position, None)
        elif redstone_is_solid(cube.name, self.state_at(position)):
            self.collidable[position] = cube
        else:
            self.collidable.pop(position, None)

    def set_redstone_state(self, position, **values):
        position = tuple(position)
        if position not in self.cubes:
            return False
        state = self.block_states.setdefault(position, {})
        state.update(values)
        self._refresh_redstone_collision(position)
        chunk = self.render_chunks.get(self._get_chunk_key(position))
        if chunk is not None:
            chunk.mark_dirty()
        self._invalidate_lighting(position)
        self.redstone.invalidate(position)
        return True

    def restore_block_states(self, states):
        """Restore validated primitive state after all saved blocks exist."""
        self.block_states = {}
        self._redstone_positions.clear()
        for position, cube in self.cubes.items():
            state = default_block_state(cube.name)
            saved = states.get(position)
            if saved is None and states:
                saved = states.get(str(position))
            if isinstance(saved, dict):
                state.update(saved)
            # Ordinary terrain has no state.  Keeping an empty dictionary for
            # every stone/dirt cube wastes substantial memory on large saves.
            if state:
                self.block_states[position] = state
            if is_redstone_tracked(cube.name):
                self._redstone_positions.add(position)
            if redstone_is_solid(cube.name, state):
                self.collidable[position] = cube
            else:
                self.collidable.pop(position, None)
        for chunk in self.render_chunks.values():
            chunk.mark_dirty()
        self.redstone.invalidate()

    def interact_redstone(self, position):
        return self.redstone.interact(tuple(position))

    def apply_redstone_transaction(self, remove=(), moves=(), additions=None):
        """Atomically apply piston edits after the simulator validates them."""
        remove = {tuple(position) for position in remove}
        moves = [(tuple(source), tuple(target)) for source, target in moves]
        additions = {tuple(position): name
                     for position, name in (additions or {}).items()}
        sources = {source for source, _target in moves}
        occupied = set(self.cubes) - sources - remove
        if any(target in occupied for _source, target in moves):
            return False
        if any(position in occupied and position not in sources
               for position in additions):
            return False
        snapshots = {
            source: (self.cubes[source].name, dict(self.state_at(source)))
            for source, _target in moves if source in self.cubes
        }
        self._piston_moving = True
        try:
            for position in remove | sources:
                if position in self.cubes:
                    self.remove(position)
            for source, target in moves:
                name, state = snapshots[source]
                if not self.add(target, name, now=True):
                    return False
                self.block_states[target].update(state)
                self._refresh_redstone_collision(target)
            for position, name in additions.items():
                if not self.add(position, name, now=True):
                    return False
        finally:
            self._piston_moving = False
        self.redstone.invalidate()
        return True

    def update_redstone(self, dt):
        self.redstone_accumulator = min(0.25, self.redstone_accumulator + max(0.0, dt))
        ticks = 0
        while self.redstone_accumulator >= 0.05 and ticks < 5:
            self.redstone_accumulator -= 0.05
            self.redstone.tick()
            ticks += 1
        return ticks

    def apply_block_batch(self, changes):
        """Apply one coalesced last-write-wins block transaction."""
        coalesced = {}
        for position, name in changes:
            coalesced[tuple(position)] = name
        applied = 0
        for position, name in coalesced.items():
            if name is None:
                if position in self.cubes and self.cubes[position].name != "bedrock":
                    self.remove(position)
                    applied += 1
            elif self.add(position, name, now=True):
                applied += 1
        return applied

    def add(self, p, t, now=False, fluid_level=0, fluid_source=None, fluid_falling=False):
        p = tuple(p)
        if t in ("torch", "tall_grass", "wire", "lever", "button") and \
                (p[0], p[1] - 1, p[2]) not in self.collidable:
            return False
        if p in self.cubes:
            if t == "water" and self.cubes[p].name == "water":
                source = fluid_level == 0 and not fluid_falling if fluid_source is None else fluid_source
                self._set_water_state(p, water_state(fluid_level, source, fluid_falling))
                return True
            if self.cubes[p].name not in self.REPLACEABLE:
                return False
            self._clear_fluid(p)
        cube = self.cubes[p] = Cube(t, p, self.block[t],
                                    self.block_render_type(t, self.alpha_textures))
        state = default_block_state(t)
        if state:
            self.block_states[p] = state
        if is_redstone_tracked(t):
            self._redstone_positions.add(p)

        if redstone_is_solid(cube.name, state):
            self.collidable[p] = cube
        elif cube.name == "water":
            source = fluid_level == 0 and not fluid_falling if fluid_source is None else fluid_source
            self.fluids[p] = water_state(fluid_level, source, fluid_falling)

        self._note_sky_block_added(p, cube)
        chunk_key = self._get_chunk_key(p)
        self._get_or_create_chunk(chunk_key).add_cube(p, cube)

        self._mark_boundary_chunks_dirty(p, chunk_key, t)

        if t == "water" and now:
            self._schedule_fluid(p)
        if now:
            self._schedule_adjacent_water(p)
        if t == "torch" and getattr(self.gl, "light", None) is not None:
            self.gl.light.addLightSource(*p)
        self._invalidate_lighting(p)
        mod_loader = getattr(self.gl, "mod_loader", None)
        if mod_loader is not None:
            mod_loader.post("block_added", scene=self.gl, position=p, block=cube)
            specific = f"block_added:{t}"
            if getattr(getattr(mod_loader, 'events', None), 'listeners', {}).get(specific):
                mod_loader.post(specific, scene=self.gl, position=p, block=cube)
        self._notify_logic_change(p, t)
        return True

    def add_generated_chunk(self, origin, block_array, palette, min_y,
                            defer_lighting=False):
        """Bulk-insert a compact ``uint8`` chunk volume."""
        return self.add_generated_blocks(
            block_entries(origin, block_array, palette, min_y), defer_lighting=defer_lighting,
        )

    def add_generated_blocks(self, blocks, fluid_data=None, block_states=None,
                             defer_lighting=False):
        """Bulk-insert generated or restored blocks without per-block snapshots.

        ``blocks`` may be a mapping or an iterable of ``(position, name)``
        pairs.  Terrain generation and save restoration both use this path:
        render chunks are dirtied once and lighting snapshots can be coalesced
        across the whole batch instead of rebuilt for every individual cube.
        """
        entries = blocks.items() if hasattr(blocks, "items") else blocks
        size_chunk_x, size_chunk_y, size_chunk_z = self.RENDER_CHUNK_SIZE
        cubes = self.cubes
        collidable = self.collidable
        fluids = self.fluids
        block_table = self.block
        alpha_textures = self.alpha_textures
        render_chunks = self.render_chunks
        world_blocks = getattr(getattr(self.gl, "worldGen", None), "blocks", None)
        light = getattr(self.gl, "light", None)

        mod_loader = getattr(self.gl, "mod_loader", None)
        listeners = getattr(getattr(mod_loader, "events", None), "listeners", None)
        notify = bool(listeners and listeners.get("block_added"))
        specific_events = {event[12:]: event for event, callbacks in (listeners or {}).items()
                           if callbacks and event.startswith('block_added:')}
        added_cubes = [] if notify or specific_events else None

        dirty = set()
        lighting_dirty = set()
        # A terrain slice contains many repetitions of a handful of materials.
        # Cache only within this batch: mod textures/types may change later.
        materials = {}
        added = 0
        for position, name in entries:
            if name == "air":
                continue
            p = tuple(position)
            if p in cubes:
                continue

            material = materials.get(name)
            if material is None:
                defaults = default_block_state(name)
                # Preserve the ID of an unavailable add-on's saved block. Only
                # its appearance falls back; loading later with the add-on
                # enabled recovers the original block and its custom state.
                texture = (block_table.get(name, block_table.get('debug', (None,)*6))
                           if block_states is not None else block_table[name])
                material = materials[name] = (texture, self.block_render_type(name, alpha_textures),
                                               defaults, is_redstone_tracked(name), redstone_is_solid(name, defaults))
            texture, render_type, defaults, tracked, solid = material
            cube = Cube(name, p, texture, render_type)
            cubes[p] = cube
            state = defaults.copy() if defaults else None
            if block_states:
                saved_state = block_states.get(p)
                if saved_state is None:
                    saved_state = block_states.get(str(p))
                if isinstance(saved_state, dict):
                    if state is None:
                        state = {}
                    state.update(saved_state)
                    solid = redstone_is_solid(name, state)
            if state:
                self.block_states[p] = state
            if tracked:
                self._redstone_positions.add(p)
            if solid:
                collidable[p] = cube
            elif name == "water":
                level, source, falling = (
                    fluid_data.get(p, (0, True, False))
                    if fluid_data is not None else (0, True, False)
                )
                if source is None:
                    source = level == 0 and not falling
                fluids[p] = SOURCE_WATER if source and level == 0 and not falling else water_state(level, source, falling)

            self._note_sky_block_added(p, cube)
            # Generated/saved positions are integer voxel coordinates, for
            # which section_key(p) is exactly p // 16.  Avoid three float
            # conversions and a Python function call for every terrain block.
            lighting_dirty.add((p[0] // 16, p[1] // 16, p[2] // 16))
            chunk_key = (p[0] // size_chunk_x, p[1] // size_chunk_y,
                         p[2] // size_chunk_z)
            chunk = render_chunks.get(chunk_key)
            if chunk is None:
                chunk = self._get_or_create_chunk(chunk_key)
            chunk.set_cube(p, cube, mark=False)
            dirty.add(chunk_key)
            self._add_boundary_keys(dirty, p, chunk_key)
            if name in self.face_tiles:
                self._add_ctm_boundaries(dirty, p)

            if world_blocks is not None:
                world_blocks[p] = name
            if name == "torch" and light is not None and hasattr(light, "addLightSource"):
                light.addLightSource(*p)
            if notify or name in specific_events:
                added_cubes.append((p, cube))
            added += 1

        # A chunk's boundary faces are visible/invisible depending on its
        # neighbours, so previously meshed neighbours must be rebuilt too.
        for chunk_key in dirty:
            chunk = render_chunks.get(chunk_key)
            if chunk is not None:
                chunk.mark_dirty()

        self._pending_lighting_sections.update(dict.fromkeys(lighting_dirty))
        if not defer_lighting:
            self.flush_generated_lighting()

        if added_cubes:
            for position, cube in added_cubes:
                if notify:
                    mod_loader.post("block_added", scene=self.gl, position=position, block=cube)
                specific = specific_events.get(cube.name)
                if specific:
                    mod_loader.post(specific, scene=self.gl, position=position, block=cube)
        if added:
            self.redstone.invalidate()
        return added

    def flush_generated_lighting(self, max_sections=None):
        """Invalidate each section touched by bulk insertion at most once."""
        if not self._pending_lighting_sections:
            return 0
        limit = None if max_sections is None else max(0, int(max_sections))
        keys = list(islice(self._pending_lighting_sections, limit))
        light = getattr(self.gl, "light", None)
        if light is None or not hasattr(light, "invalidate_section"):
            for key in keys:
                del self._pending_lighting_sections[key]
            return 0
        for key in keys:
            light.invalidate_section(key)
            del self._pending_lighting_sections[key]
        return len(keys)

    def remove(self, p):
        if p not in self.cubes:
            return
        if self.cubes[p].name == "bedrock":
            return
        was_water = p in self.fluids and self.cubes[p].name == "water"
        if p in self.fluids:
            self.fluids.pop(p)
        cube = self.cubes.pop(p)
        removed_state = self.block_states.pop(p, None)
        if cube.name=='chest' and removed_state and 'chest_items' in removed_state:
            modal=getattr(self.gl,'active_modal',None)
            if getattr(getattr(modal,'slot_owner',None),'position',None)==p: modal.destroyWindow()
            for stack in removed_state['chest_items'].values():
                if stack[0] and stack[1]: self.gl.player.inventory.drop_or_recover(stack,p)
        self._redstone_positions.discard(p)
        if p in self.collidable:
            del self.collidable[p]
        self._note_sky_block_removed(p, cube)
        if cube.name == "torch" and getattr(self.gl, "light", None) is not None:
            self.gl.light.removeLightSource(*p)

        # Clear the chunk's emission/opacity arrays BEFORE invalidating the
        # lighting section: the snapshot provider reads those arrays, so
        # invalidating first re-seeds the removed torch's emission and its
        # light can never be deleted.
        chunk_key = self._get_chunk_key(p)
        chunk = self.render_chunks.get(chunk_key)
        if chunk is not None:
            chunk.remove_cube(p)

        self._invalidate_lighting(p)

        self._mark_boundary_chunks_dirty(p, chunk_key, cube.name)
        if was_water or cube.name != "water":
            self._schedule_adjacent_water(p)
        mod_loader = getattr(self.gl, "mod_loader", None)
        if mod_loader is not None:
            mod_loader.post("block_removed", scene=self.gl, position=p, block=cube)
            specific = f'block_removed:{cube.name}'
            if getattr(getattr(mod_loader, 'events', None), 'listeners', {}).get(specific):
                mod_loader.post(specific, scene=self.gl, position=p, block=cube)
            if removed_state is not None:
                mod_loader.post(
                    "block_state_removed", scene=self.gl, position=p,
                    block=cube, state=removed_state,
                )
        self._notify_logic_change(p, None)

        # Attachments break when their supporting block disappears. Piston
        # transactions already validate every destination and skip this cascade.
        above = (p[0], p[1] + 1, p[2])
        above_cube = self.cubes.get(above)
        attachments = ("torch", "tall_grass", "wire", "lever", "button")
        if (not self._piston_moving and above_cube is not None
                and above_cube.name in attachments and p not in self.collidable):
            unsupported = above_cube.name
            self.remove(above)
            if unsupported != "tall_grass":
                dropped = getattr(self.gl, "droppedBlock", None)
                if dropped is not None:
                    dropped.addBlock(above, unsupported)

    def _clear_fluid(self, p):
        self.fluids.pop(p, None)
        self.cubes.pop(p, None)
        chunk = self.render_chunks.get(self._get_chunk_key(p))
        if chunk is not None:
            chunk.remove_cube(p)

    def place_water_source(self, p):
        if p in self.cubes and self.cubes[p].name != "water":
            return False
        state = SOURCE_WATER
        if p in self.cubes:
            self._set_water_state(p, state)
        elif not self.add(p, "water", now=True, fluid_source=True):
            return False
        self._schedule_fluid(p)
        self._schedule_adjacent_water(p)
        return True

    def pickup_water_source(self, p):
        """Remove one source for a bucket; flowing water is not collectible."""
        state = self.fluids.get(p)
        if state is None or not state.source:
            return False
        self.remove(p)
        return p not in self.fluids

    def update_fluids(self, dt):
        if not self.fluid_queue:
            self.fluid_accumulator = 0
            return
        self.fluid_accumulator = min(self.fluid_accumulator + dt, 1.0)
        while self.fluid_accumulator >= 0.25:
            self.fluid_accumulator -= 0.25
            updates = min(len(self.fluid_queue), 128)
            for _ in range(updates):
                p = self.fluid_queue.popleft()
                self.fluid_pending.discard(p)
                self._update_water(p)

    def _update_water(self, p):
        state = self.fluids.get(p)
        if state is None or self.cubes.get(p, None) is None or self.cubes[p].name != "water":
            return

        if not state.source:
            incoming = self._incoming_water_state(p, state)
            if incoming is None:
                self.remove(p)
                return
            if incoming != state:
                self._set_water_state(p, incoming)
                state = incoming

        x, y, z = p
        below = (x, y - 1, z)
        can_fall = self._can_water_enter(below)
        if can_fall:
            self._flow_water_into(below, water_state(state.level, False, True))

        if can_fall:
            return

        if state.source or state.falling or state.level < 7:
            next_level = 1 if state.source or state.falling else state.level + 1
            if next_level <= 7:
                for dx, dz in self._preferred_flow_directions(p):
                    self._flow_water_into((x + dx, y, z + dz), water_state(next_level, False, False))

    def _preferred_flow_directions(self, p, max_distance=4):
        weights = {}
        for direction in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            dx, dz = direction
            target = (p[0] + dx, p[1], p[2] + dz)
            if not self._can_water_enter(target):
                continue
            weights[direction] = self._flow_weight(target, max_distance)
        if not weights:
            return ()
        lowest = min(weights.values())
        return tuple(direction for direction, weight in weights.items() if weight == lowest)

    def _flow_weight(self, start, max_distance):
        if self._can_water_enter((start[0], start[1] - 1, start[2])):
            return 0

        visited = {start}
        frontier = [start]
        for distance in range(1, max_distance + 1):
            next_frontier = []
            for position in frontier:
                for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    neighbour = (position[0] + dx, position[1], position[2] + dz)
                    if neighbour in visited or not self._can_water_enter(neighbour):
                        continue
                    if self._can_water_enter((neighbour[0], neighbour[1] - 1, neighbour[2])):
                        return distance
                    visited.add(neighbour)
                    next_frontier.append(neighbour)
            frontier = next_frontier
            if not frontier:
                break
        return 1000

    def _incoming_water_state(self, p, current=None):
        x, y, z = p
        above = self.fluids.get((x, y + 1, z))
        if above is not None:
            return water_state(above.level, False, True)

        neighbours = [
            self.fluids.get((x - 1, y, z)), self.fluids.get((x + 1, y, z)),
            self.fluids.get((x, y, z - 1)), self.fluids.get((x, y, z + 1)),
        ]
        source_count = sum(1 for state in neighbours if state is not None and state.source)
        below = (x, y - 1, z)
        supported = below in self.collidable or bool(self.fluids.get(below, None) and self.fluids[below].source)
        if source_count >= 2 and supported:
            return SOURCE_WATER

        levels = []
        for state in neighbours:
            if state is None:
                continue
            if state.source or state.falling:
                levels.append(1)
                continue
            # Flow must descend from a strictly fuller horizontal neighbour.
            # Accepting an equal or weaker neighbour let two orphaned cells
            # sustain each other forever after their source was collected.
            if current is not None and not current.falling and state.level >= current.level:
                continue
            if state.level < 7:
                levels.append(state.level + 1)
        if not levels:
            return None
        return water_state(min(levels), False, False)

    def _flow_water_into(self, p, state):
        if p in self.cubes and self.cubes[p].name != "water":
            return
        existing = self.fluids.get(p)
        if existing is not None:
            if existing.source or (existing.falling and not state.falling):
                return
            if existing.falling == state.falling and existing.level <= state.level:
                return
            self._set_water_state(p, state)
        else:
            self.add(
                p,
                "water",
                fluid_level=state.level,
                fluid_source=state.source,
                fluid_falling=state.falling,
            )
        self._schedule_fluid(p)
        self._schedule_adjacent_water(p)

    def _can_water_enter(self, p):
        return p not in self.cubes or self.cubes[p].name == "water"

    def _set_water_state(self, p, state):
        state = water_state(state.level, state.source, state.falling)
        if self.fluids.get(p) == state:
            return
        self.fluids[p] = state
        self._mark_block_dirty(p)
        self._schedule_fluid(p)

    def _schedule_fluid(self, p):
        if p not in self.fluid_pending:
            self.fluid_pending.add(p)
            self.fluid_queue.append(p)

    def _schedule_adjacent_water(self, p):
        for neighbour in adjacent(*p):
            if neighbour in self.fluids and self.cubes[neighbour].name == "water":
                self._schedule_fluid(neighbour)

    def _mark_block_dirty(self, p):
        positions = (p,) + tuple(adjacent(*p))
        for position in positions:
            chunk = self.render_chunks.get(self._get_chunk_key(position))
            if chunk is not None:
                chunk.mark_dirty()

    def get_water_height(self, p):
        state = self.fluids.get(p)
        if state is None:
            return 0
        x, y, z = p
        if state.falling or (x, y + 1, z) in self.fluids:
            return 1.0
        return max(1 / 9, (8 - state.level) / 9)

    def should_render_face(self, cube, neighbour, face_index):
        if neighbour is None:
            return True
        if cube.name != "water":
            if cube.type in ("alpha", "blend") and neighbour.name == cube.name:
                return False
            return neighbour.type in ('alpha', 'blend')
        if neighbour.name != "water":
            return neighbour.type in ('alpha', 'blend')
        if face_index in (2, 3):
            return False
        return self.get_water_height(neighbour.p) < self.get_water_height(cube.p)

    @staticmethod
    def block_render_type(name, alpha_textures):
        if name in alpha_textures:
            return "alpha"
        if name in ("water", "lava"):
            return "blend"
        return "solid"

    def get_face_vertices(self, cube, face_index):
        if cube.name != "water":
            return cube_vertices(cube.p)[face_index]
        height = self.get_water_height(cube.p)
        lower_height = 0
        dx, dy, dz, _ = RenderChunk.FACE_DIRECTIONS[face_index]
        neighbour = (cube.p[0] + dx, cube.p[1] + dy, cube.p[2] + dz)
        if face_index not in (2, 3) and neighbour in self.fluids:
            lower_height = min(height, self.get_water_height(neighbour))
        # Pass gameTime for wave animation
        gameTime = getattr(getattr(self.gl, 'light', None), 'elapsed', 0.0)
        return water_face_vertices(cube.p, face_index, height, lower_height, gameTime)

    def get_face_texture(self, cube, face_index):
        rule = self.face_tiles.get(cube.name)
        if rule is not None:
            return rule.select(self.cubes, cube, face_index)
        if cube.name == "water" and face_index == 3:
            state = self.fluids.get(cube.p)
            if state is not None and not state.source and not state.falling:
                return self.gl.texture["water_flow"]
        return cube.t[face_index]

    def get_light_coordinates(self, face_vertices, cube=None):
        light = getattr(self.gl, "light", None)
        if light is None:
            return 't2f', (0, 0, 1, 0, 1, 1, 0, 1)
        return light.texture_coordinates(face_vertices, cube)

    def get_sway_attribute(self, face_vertices, cube):
        light = getattr(self.gl, "light", None)
        if light is None:
            return None
        return light.sway_attribute(face_vertices, cube)

    def get_water_color(self, p, fog=False):
        x, _, z = p
        seed = getattr(self.gl.worldGen, "seed", None)
        cache = self.water_tint_cache if not fog else None
        key = (seed, x, z)
        if cache is not None and key in cache:
            return cache[key]

        colors = []
        radius = 1 if not fog else 0
        for offset_x in range(-radius, radius + 1):
            for offset_z in range(-radius, radius + 1):
                biome = self._get_biome(x + offset_x, z + offset_z)
                pack=getattr(self.gl,'__dict__',{}).get('biome_surface_pack')
                tint=pack.color(biome.biome,'water_fog' if fog else 'water',self.biome_colors) if pack else None
                colors.append(tint or (biome.getWaterFogColor() if fog else biome.getWaterColor()))
        color = tuple(sum(sample[i] for sample in colors) // len(colors) for i in range(3))
        if cache is not None:
            cache[key] = color
        return color

    def _get_biome(self, x, z):
        seed = getattr(self.gl.worldGen, "seed", None)
        key = (seed, x, z)
        if key not in self.biome_cache:
            sample_biome = getattr(self.gl.worldGen, "sample_biome", None)
            if sample_biome is not None:
                biome_name = sample_biome(x, z)
            else:
                biome_name = getBiomeByTemp(self.gl.worldGen.perlinBiomes(x, z) * 3)
            self.biome_cache[key] = Biomes(biome_name)
        return self.biome_cache[key]

    # Minecraft tints only the grass top face; sides and bottom keep dirt tones.
    TINTED_FACES = {
        "grass": (3,),
    }

    def get_block_face_color(self, cube, face_index, shade):
        """Biome-tinted vertex colour for a face, or ``None`` when untinted."""
        if not is_tinted(cube.name):
            return None

        tinted_faces = self.TINTED_FACES.get(cube.name)
        if tinted_faces is not None and face_index not in tinted_faces:
            return None

        x, _, z = cube.p
        biome = self._get_biome(x, z).biome
        key = (cube.name, biome, shade)
        color = self.block_tint_cache.get(key)
        if color is None:
            multiplier = self.biome_colors.block_multiplier(cube.name, biome)
            pack=getattr(self.gl,'__dict__',{}).get('biome_surface_pack')
            if pack and cube.name=='grass':
                rgb=pack.color(biome,'grass',self.biome_colors)
                if rgb: multiplier=tuple(c/255 for c in rgb)
            if multiplier is None:
                return None
            color = self.block_tint_cache[key] = ('c3f', tuple(c * shade for c in multiplier) * 4)
        return color

    def get_grass_overlay(self, cube, face_index, shade):
        """Tinted side overlay for the 1.20.1 grass block, or ``None``."""
        if cube.name != "grass" or face_index in (2, 3):
            return None

        overlay = getattr(self.gl, "grass_side_overlay", None)
        if overlay is None:
            return None

        x, _, z = cube.p
        biome = self._get_biome(x, z).biome
        key = ("grass_overlay", biome, shade)
        color = self.block_tint_cache.get(key)
        if color is None:
            multiplier = self.biome_colors.grass_overlay_multiplier(biome)
            pack=getattr(self.gl,'__dict__',{}).get('biome_surface_pack')
            if pack:
                rgb=pack.color(biome,'grass',self.biome_colors)
                if rgb: multiplier=tuple(c/255 for c in rgb)
            color = self.block_tint_cache[key] = ('c3f', tuple(c * shade for c in multiplier) * 4)
        return overlay, color

    def get_water_face_color(self, p, face_index):
        shade = 1.0 if face_index == 3 else 0.5 if face_index == 2 else 0.8 if face_index in (0, 4) else 0.6
        color = self.get_water_color(p)
        rgb = tuple(component / 255 * shade for component in color)
        return 'c3f', rgb * 4

    def get_water_current(self, p):
        x, y, z = roundPos(p)
        if (x, y, z) not in self.fluids and (x, y - 1, z) in self.fluids:
            y -= 1
        state = self.fluids.get((x, y, z))
        if state is None or state.source:
            return 0.0, 0.0

        flow_x = 0.0
        flow_z = 0.0
        for dx, dz in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            neighbour = self.fluids.get((x + dx, y, z + dz))
            if neighbour is not None:
                difference = neighbour.level - state.level
            elif (x + dx, y, z + dz) not in self.cubes:
                difference = 1
            else:
                continue
            if difference > 0:
                flow_x += dx * difference
                flow_z += dz * difference
        length = (flow_x * flow_x + flow_z * flow_z) ** 0.5
        if not length:
            return 0.0, 0.0
        return flow_x / length, flow_z / length

    def _add_boundary_keys(self, neighbours, p, chunk_key):
        sx, sy, sz = self.RENDER_CHUNK_SIZE
        cx, cy, cz = chunk_key
        x, y, z = p[0] % sx, p[1] % sy, p[2] % sz
        if x == 0:
            neighbours.add((cx - 1, cy, cz))
        if x == sx - 1:
            neighbours.add((cx + 1, cy, cz))
        if y == 0:
            neighbours.add((cx, cy - 1, cz))
        if y == sy - 1:
            neighbours.add((cx, cy + 1, cz))
        if z == 0:
            neighbours.add((cx, cy, cz - 1))
        if z == sz - 1:
            neighbours.add((cx, cy, cz + 1))

    def _add_ctm_boundaries(self, neighbours, p):
        # A diagonal neighbor on the same face can change the corner tile in
        # a different section, even when its six cardinal neighbors don't.
        x, y, z = p
        neighbours.update(self._get_chunk_key((x+dx,y+dy,z+dz)) for dx in (-1,0,1)
                          for dy in (-1,0,1) for dz in (-1,0,1) if not (dx and dy and dz))

    def _mark_boundary_chunks_dirty(self, p, chunk_key, name=None):
        """Only adjacent render chunks can change when a boundary block changes."""
        neighbours = set()
        self._add_boundary_keys(neighbours, p, chunk_key)
        if name in self.face_tiles:
            self._add_ctm_boundaries(neighbours, p)
        for key in neighbours:
            chunk = self.render_chunks.get(key)
            if chunk is not None:
                chunk.mark_dirty()

    def updateCube(self, cube, customColor=None):
        # No‑op – we use chunk rebuilds
        pass

    def show(self, v, t, i, clrC=None):
        return None

    def remesh_all_chunks(self):
        """Force every loaded section to rebuild its mesh.

        Used when a mesh-affecting option (e.g. baked ambient occlusion)
        changes: sections inside the render distance re-mesh immediately and
        sections outside stay dirty until they re-enter it.
        """
        for chunk in self.render_chunks.values():
            chunk.mark_dirty()

    def rebuild_dirty_chunks(self, player_pos, render_distance=None,
                             max_rebuilds=None, cube_budget=None, time_budget=None):
        if render_distance is None:
            render_distance = settings.CHUNKS_RENDER_DISTANCE
        if max_rebuilds is None:
            max_rebuilds = self.max_rebuilds_per_frame
        if cube_budget is None:
            cube_budget = self.rebuild_cube_budget
        if time_budget is None:
            time_budget = self.rebuild_time_budget

        if not self._dirty_chunks or max_rebuilds <= 0:
            return
        sx, _, sz = self.RENDER_CHUNK_SIZE
        cx0 = int((player_pos[0] - render_distance) // sx) - 1
        cx1 = int((player_pos[0] + render_distance) // sx) + 2
        cz0 = int((player_pos[2] - render_distance) // sz) - 1
        cz1 = int((player_pos[2] + render_distance) // sz) + 2
        dirty = [
            chunk for chunk in self._dirty_chunks
            if chunk.dirty and cx0 <= chunk.cx < cx1 and cz0 <= chunk.cz < cz1
        ]
        if not dirty:
            return

        px, py, pz = player_pos

        def priority(chunk):
            # Section-center distance is sufficient for scheduling and avoids
            # constructing six AABB values for every dirty chunk every frame.
            dx = (chunk.cx + 0.5) * sx - px
            dy = (chunk.cy + 0.5) * self.RENDER_CHUNK_SIZE[1] - py
            dz = (chunk.cz + 0.5) * sz - pz
            return (chunk._rebuild_items is None, dx * dx + dy * dy + dz * dz)

        # Sorting thousands of dirty sections used to consume the entire mesh
        # deadline before even one section could finish, starving reconstruction.
        # Select only the few sections that can actually be advanced.
        work = heapq.nsmallest(max_rebuilds, dirty, key=priority)
        deadline = time.perf_counter() + time_budget if time_budget > 0 else None
        for chunk in work:
            adaptive_budget = cube_budget * min(4, 1 << chunk.rebuild_restarts)
            if deadline is None:
                remaining = 0
            else:
                remaining = max(0.0, deadline - time.perf_counter())
                if remaining <= 0.0:
                    break
            chunk.rebuild_step(adaptive_budget, remaining)

    def chunks_within_distance(self, player_pos, render_distance=None):
        """Return the exact render-section set eligible for player updates."""
        if render_distance is None:
            render_distance = settings.CHUNKS_RENDER_DISTANCE
        if not settings.DISTANCE_CULLING:
            return list(self.render_chunks.values())

        distance_squared = render_distance * render_distance
        return [
            chunk for chunk in self._iter_chunks_near(player_pos, render_distance)
            if self.chunk_distance_squared(chunk, player_pos) <= distance_squared
        ]

    def chunk_bounds(self, chunk):
        x0 = chunk.cx * self.RENDER_CHUNK_SIZE[0] - 0.5
        y0 = chunk.cy * self.RENDER_CHUNK_SIZE[1] - 0.5
        z0 = chunk.cz * self.RENDER_CHUNK_SIZE[2] - 0.5
        return (x0, y0, z0,
                x0 + self.RENDER_CHUNK_SIZE[0],
                y0 + self.RENDER_CHUNK_SIZE[1],
                z0 + self.RENDER_CHUNK_SIZE[2])

    def chunk_distance_squared(self, chunk, player_pos):
        x0, y0, z0, x1, y1, z1 = self.chunk_bounds(chunk)
        dx = max(x0 - player_pos[0], 0.0, player_pos[0] - x1)
        dy = max(y0 - player_pos[1], 0.0, player_pos[1] - y1)
        dz = max(z0 - player_pos[2], 0.0, player_pos[2] - z1)
        return dx * dx + dy * dy + dz * dz

    def _nearby_bounds(self, position, radius):
        # A camera turn, sub-block movement, or a relight doesn't move any
        # section AABB. Cache the coarse query used by both camera and shadows.
        sx, _, sz = self.RENDER_CHUNK_SIZE
        key = ((position[0] - radius) // sx, (position[0] + radius) // sx,
               (position[2] - radius) // sz, (position[2] + radius) // sz)
        if key != getattr(self, '_nearby_key', None):
            chunks = list(self._iter_chunks_near(position, radius))
            bounds = np.array([self.chunk_bounds(c) for c in chunks], dtype=np.float32).reshape(-1, 6)
            centers = (bounds[:, :3] + bounds[:, 3:]) * 0.5
            self._nearby_data = chunks, bounds, centers
            self._nearby_key = key
        return self._nearby_data

    def select_visible_chunks(self, player_pos, render_distance=None,
                              extract_frustum=True, occlusion=True):
        """Shared NumPy distance/frustum/occlusion selection for every renderer."""
        if render_distance is None:
            render_distance = settings.CHUNKS_RENDER_DISTANCE
        if extract_frustum:
            self.frustum.extract()
        selection_key = (
            tuple(player_pos), float(render_distance), bool(extract_frustum),
            bool(occlusion), bool(settings.DISTANCE_CULLING),
            bool(getattr(settings, "CHUNK_OCCLUSION", True)),
            getattr(self, "mesh_revision", None), self.frustum.planes.tobytes(),
        )
        if selection_key == getattr(self, "_visible_selection_key", None):
            return list(self._visible_selection)
        chunks, bounds, centers = self._nearby_bounds(player_pos, render_distance)
        if not chunks:
            return []

        count = len(chunks)

        px, py, pz = player_pos
        if settings.DISTANCE_CULLING:
            dx = np.maximum(np.maximum(bounds[:, 0] - px, px - bounds[:, 3]), 0.0)
            dy = np.maximum(np.maximum(bounds[:, 1] - py, py - bounds[:, 4]), 0.0)
            dz = np.maximum(np.maximum(bounds[:, 2] - pz, pz - bounds[:, 5]), 0.0)
            distance_squared = dx * dx + dy * dy + dz * dz
            mask = distance_squared <= render_distance * render_distance
        else:
            mask = np.ones(count, dtype=bool)
        mask &= self.frustum.sections_in_frustum(centers, self.RENDER_CHUNK_SIZE)
        if not np.any(mask):
            return []

        selected = np.nonzero(mask)[0]
        delta = centers[selected] - np.asarray(player_pos, dtype=np.float32)
        selected = selected[np.argsort(np.einsum('ij,ij->i', delta, delta), kind='stable')]
        visible = [chunks[int(index)] for index in selected]

        graph = getattr(self, "visibility_graph", None)
        if (occlusion and graph is not None and settings.CHUNK_OCCLUSION
                and graph.camera_key(player_pos, self.RENDER_CHUNK_SIZE) in self.render_chunks):
            keys = graph.visible_keys(
                player_pos, visible, self.render_chunks, self.RENDER_CHUNK_SIZE,
                revision=self.mesh_revision, changed=self._visibility_changes,
            )
            self._visibility_changes.clear()
            if keys is not None:
                visible = [chunk for chunk in visible
                           if (chunk.cx, chunk.cy, chunk.cz) in keys]
        self._visible_selection_key = selection_key
        self._visible_selection = list(visible)
        return visible

    @staticmethod
    def _draw_chunk_pass(visible, batch_name, method_name):
        if all(hasattr(chunk, batch_name) for chunk in visible):
            draw_batches_by_texture([getattr(chunk, batch_name) for chunk in visible])
        else:
            # Lightweight visibility-test doubles and external custom chunks can
            # retain their original immediate-render contract.
            for chunk in visible:
                getattr(chunk, method_name)()

    def render(self, player_pos, render_distance=None):
        visible = self.select_visible_chunks(player_pos, render_distance)
        if not visible:
            self.visible_water_chunks = []
            return

        # Explicit state changes are substantially cheaper than
        # glPushAttrib/glPopAttrib, which can force a driver round-trip.
        glDisable(GL_BLEND)
        glDepthMask(GL_TRUE)
        glEnable(GL_DEPTH_TEST)
        self._draw_chunk_pass(visible, "batch", "render_opaque")

        # Binary foliage/plant cutouts write depth only for genuinely opaque
        # texels. Keeping blending off prevents partial mip alpha from hiding
        # terrain behind leaves.
        glDisable(GL_BLEND)
        glEnable(GL_ALPHA_TEST)
        glAlphaFunc(GL_GREATER, 0.5)
        self._draw_chunk_pass(visible, "cutout_batch", "render_cutout")

        # tinted grass side overlays: alpha cut-outs sitting on the dirt sides
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-1.0, -1.0)
        self._draw_chunk_pass(visible, "overlay_batch", "render_overlay")
        glDisable(GL_POLYGON_OFFSET_FILL)

        self.visible_water_chunks = list(reversed(visible))

    def render_shadow(self, center, radius):
        """Render only geometry intersecting the actual light frustum."""
        chunks, _, centers = self._nearby_bounds(center, radius)
        if not chunks:
            return
        # begin_shadow_pass has just installed the orthographic light matrices.
        # Extracting them here rejects off-map work before any draw submission.
        self.frustum.extract()
        mask = self.frustum.sections_in_frustum(centers, self.RENDER_CHUNK_SIZE)
        visible = [chunk for chunk, keep in zip(chunks, mask) if keep]
        if all(hasattr(chunk, "batch") and hasattr(chunk, "cutout_batch")
               for chunk in visible):
            draw_batches_by_texture([chunk.batch for chunk in visible])
            draw_batches_by_texture([chunk.cutout_batch for chunk in visible])
        else:
            for chunk in visible:
                chunk.render_shadow()

    def set_water_visuals(self, style=None, quality=None):
        if style is not None:
            self.water_renderer.set_visual_style(style)
        if quality is not None:
            self.water_renderer.set_quality(quality)

    def render_water(self):
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDepthMask(GL_FALSE)
        self.water_renderer.begin(self.visible_water_chunks)
        try:
            draw_batches_by_texture((chunk.water_batch for chunk in self.visible_water_chunks),
                                    sort_textures=False)
        finally:
            self.water_renderer.end()
            glDepthMask(GL_TRUE)

    def close(self):
        self.water_renderer.close()
        for chunk in self.render_chunks.values():
            chunk.close()
        self.render_chunks.clear()
        self._nearby_key = self._nearby_data = None
        self._visible_selection_key = None
        self._visible_selection.clear()
        self._chunks_by_column.clear()
        self._dirty_chunks.clear()
        self._visibility_changes.clear()
        self.mesh_revision += 1
        self.cubes.clear()
        self.collidable.clear()
        self.block_states.clear()
        self._redstone_positions.clear()
        self.redstone_accumulator = 0.0
        self.fluids.clear()
        self.fluid_queue.clear()
        self.fluid_pending.clear()
        self.block_updates.clear()
        self.sky_heights.clear()
        self._pending_lighting_sections.clear()
        self.visible_water_chunks = []
