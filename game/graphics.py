"""OpenGL compatibility geometry used by the voxel world renderer.

GUI drawing lives in :mod:`game.GUI.renderer` and uses pyglet 2.x batches.
This module deliberately does not patch pyglet textures, labels, or windows.

The world meshes use the fixed-function vertex pipeline (``gl_Vertex``,
``gl_Color``, ``gl_MultiTexCoord0``) so the GLSL 1.20 lighting shader can stay
unchanged.  Modern Windows drivers expose that pipeline through a core-like
context where client-side arrays are silently discarded, so every attribute is
uploaded to a VBO and referenced with an offset.  VBO-backed arrays work with
both the fixed-function pipeline and the compatibility shader.
"""

import ctypes
from itertools import groupby

import numpy as np
import pyglet
pyglet.options['shadow_window'] = False
from OpenGL.GL import (
    GL_ARRAY_BUFFER,
    GL_COLOR_ARRAY,
    GL_DYNAMIC_DRAW,
    GL_FALSE,
    GL_FLOAT,
    GL_STATIC_DRAW,
    GL_TEXTURE_COORD_ARRAY,
    GL_VERTEX_ARRAY,
    GL_VERTEX_ARRAY_BINDING,
    glBindBuffer,
    glBindVertexArray,
    glBufferData,
    glBufferSubData,
    glColorPointer,
    glDeleteBuffers,
    glDeleteVertexArrays,
    glDisableClientState,
    glDisableVertexAttribArray,
    glDrawArrays,
    glEnableClientState,
    glEnableVertexAttribArray,
    glGenBuffers,
    glGenVertexArrays,
    glGetIntegerv,
    glIsVertexArray,
    glTexCoordPointer,
    glVertexAttribPointer,
    glVertexPointer,
)
from OpenGL.raw.GL.VERSION.GL_1_4 import glMultiDrawArrays


def _float_data(values, expected):
    data = np.asarray(values, dtype=np.float32)
    if data.size != expected:
        raise ValueError(f"vertex data has {data.size} floats, expected {expected}")
    return np.ascontiguousarray(data)


def _parse_format(fmt):
    """Parse the world renderer's compact vertex attribute notation."""
    base = fmt.split("/", 1)[0]
    if "g" in base:
        location, rest = base.split("g", 1)
        if not location.isdigit() or not rest.endswith("f") or not rest[:-1].isdigit():
            raise ValueError(f"unsupported vertex format: {fmt!r}")
        return "generic", int(location), int(rest[:-1])
    if (len(base) < 3 or base[0] not in "vct"
            or base[-1] != "f" or not base[1:-1].isdigit()):
        raise ValueError(f"unsupported vertex format: {fmt!r}")
    return {"v": "position", "c": "color", "t": "texcoord"}[base[0]], int(base[1:-1])


def _upload(data):
    """Upload a float array to a new static VBO and return its id."""
    buffer_id = int(glGenBuffers(1))
    glBindBuffer(GL_ARRAY_BUFFER, buffer_id)
    glBufferData(GL_ARRAY_BUFFER, data.nbytes, data, GL_STATIC_DRAW)
    glBindBuffer(GL_ARRAY_BUFFER, 0)
    return buffer_id


def _update(buffer_id, data):
    glBindBuffer(GL_ARRAY_BUFFER, buffer_id)
    glBufferSubData(GL_ARRAY_BUFFER, 0, data.nbytes, data)
    glBindBuffer(GL_ARRAY_BUFFER, 0)


class FixedFunctionVertexList:
    """VBO-backed vertex list feeding the fixed-function world pipeline."""

    def __init__(self, count, *attributes):
        self.count = int(count)
        self._position = None
        self._position_size = 0
        self._position_vbo = 0
        self._color = None
        self._color_size = 0
        self._color_vbo = 0
        self._texcoord = None
        self._texcoord_size = 0
        self._texcoord_vbo = 0
        self._generic = []
        for fmt, values in attributes:
            parsed = _parse_format(fmt)
            kind = parsed[0]
            if kind == "position":
                self._position_size = parsed[1]
                self._position = _float_data(values, self.count * self._position_size)
                self._position_vbo = _upload(self._position)
            elif kind == "color":
                self._color_size = parsed[1]
                self._color = _float_data(values, self.count * self._color_size)
                self._color_vbo = _upload(self._color)
            elif kind == "texcoord":
                self._texcoord_size = parsed[1]
                self._texcoord = _float_data(values, self.count * self._texcoord_size)
                self._texcoord_vbo = _upload(self._texcoord)
            else:
                _, location, size = parsed
                data = _float_data(values, self.count * size)
                self._generic.append((location, size, data, _upload(data)))

    @property
    def colors(self):
        return self._color

    @colors.setter
    def colors(self, values):
        if self._color is None:
            raise AttributeError("vertex list has no color attribute")
        data = _float_data(values, self.count * self._color_size)
        self._color = data
        _update(self._color_vbo, data)

    def draw(self, mode):
        if self._position_vbo == 0:
            return
        enabled = []
        generic_locations = []
        try:
            glBindBuffer(GL_ARRAY_BUFFER, self._position_vbo)
            glEnableClientState(GL_VERTEX_ARRAY)
            enabled.append(GL_VERTEX_ARRAY)
            glVertexPointer(self._position_size, GL_FLOAT, 0, None)

            if self._color_vbo:
                glBindBuffer(GL_ARRAY_BUFFER, self._color_vbo)
                glEnableClientState(GL_COLOR_ARRAY)
                enabled.append(GL_COLOR_ARRAY)
                glColorPointer(self._color_size, GL_FLOAT, 0, None)

            if self._texcoord_vbo:
                glBindBuffer(GL_ARRAY_BUFFER, self._texcoord_vbo)
                glEnableClientState(GL_TEXTURE_COORD_ARRAY)
                enabled.append(GL_TEXTURE_COORD_ARRAY)
                glTexCoordPointer(self._texcoord_size, GL_FLOAT, 0, None)

            for location, size, _data, buffer_id in self._generic:
                glBindBuffer(GL_ARRAY_BUFFER, buffer_id)
                glEnableVertexAttribArray(location)
                generic_locations.append(location)
                glVertexAttribPointer(location, size, GL_FLOAT, GL_FALSE, 0, None)

            glDrawArrays(mode, 0, self.count)
        finally:
            for location in generic_locations:
                glDisableVertexAttribArray(location)
            for state in enabled:
                glDisableClientState(state)
            glBindBuffer(GL_ARRAY_BUFFER, 0)

    def delete(self):
        buffers = [self._position_vbo, self._color_vbo, self._texcoord_vbo]
        buffers.extend(entry[3] for entry in self._generic)
        live = [buffer_id for buffer_id in buffers if buffer_id]
        if live:
            try:
                glDeleteBuffers(len(live), live)
            except Exception:
                # The context may already be gone during interpreter shutdown.
                pass
        self._position = None
        self._position_vbo = 0
        self._color = None
        self._color_vbo = 0
        self._texcoord = None
        self._texcoord_vbo = 0
        self._generic = []


class InterleavedVertexList:
    """One VBO owning position/color/UV/sway rows for a compiled chunk pass."""

    STRIDE = 12 * 4
    POSITION_OFFSET = 0
    COLOR_OFFSET = 3 * 4
    TEXCOORD_OFFSET = 7 * 4
    SWAY_OFFSET = 11 * 4

    def __init__(self, vertices):
        self.vertices = np.ascontiguousarray(vertices, dtype=np.float32)
        if self.vertices.ndim != 2 or self.vertices.shape[1] != 12:
            raise ValueError("interleaved mesh must have shape (vertices, 12)")
        self.count = int(self.vertices.shape[0])
        self.buffer_id = _upload(self.vertices) if self.count else 0
        self._vaos = {}

    def view(self, first, count, sway_location=None):
        return InterleavedVertexRange(self, first, count, sway_location)

    def draw(self, mode, first=0, count=None, sway_location=None):
        if not self.buffer_id:
            return
        count = self.count - first if count is None else int(count)
        if count <= 0:
            return
        if glBindVertexArray:
            previous = glGetIntegerv(GL_VERTEX_ARRAY_BINDING)
            try:
                self.bind_layout(sway_location)
                glDrawArrays(mode, first, count)
            finally:
                _restore_vertex_array(previous)
            return
        try:
            self._set_pointers(sway_location)
            glDrawArrays(mode, first, count)
        finally:
            if sway_location is not None:
                glDisableVertexAttribArray(sway_location)
            for state in (GL_VERTEX_ARRAY, GL_COLOR_ARRAY, GL_TEXTURE_COORD_ARRAY):
                glDisableClientState(state)

    def bind_layout(self, sway_location):
        """Bind immutable attribute pointers; caller restores its VAO."""
        vao = self._vaos.get(sway_location)
        if vao is None:
            vao = int(glGenVertexArrays(1))
            glBindVertexArray(vao)
            try:
                self._set_pointers(sway_location)
            except Exception:
                glDeleteVertexArrays(1, [vao])
                raise
            self._vaos[sway_location] = vao
        else:
            glBindVertexArray(vao)

    def _set_pointers(self, sway_location):
        glBindBuffer(GL_ARRAY_BUFFER, self.buffer_id)
        try:
            glEnableClientState(GL_VERTEX_ARRAY)
            glEnableClientState(GL_COLOR_ARRAY)
            glEnableClientState(GL_TEXTURE_COORD_ARRAY)
            glVertexPointer(3, GL_FLOAT, self.STRIDE, ctypes.c_void_p(self.POSITION_OFFSET))
            glColorPointer(4, GL_FLOAT, self.STRIDE, ctypes.c_void_p(self.COLOR_OFFSET))
            glTexCoordPointer(4, GL_FLOAT, self.STRIDE, ctypes.c_void_p(self.TEXCOORD_OFFSET))
            if sway_location is not None:
                glEnableVertexAttribArray(sway_location)
                glVertexAttribPointer(
                    sway_location, 1, GL_FLOAT, GL_FALSE, self.STRIDE,
                    ctypes.c_void_p(self.SWAY_OFFSET),
                )
        finally:
            glBindBuffer(GL_ARRAY_BUFFER, 0)

    def delete(self):
        if self._vaos:
            glDeleteVertexArrays(len(self._vaos), list(self._vaos.values()))
            self._vaos.clear()
        if self.buffer_id:
            try:
                glDeleteBuffers(1, [self.buffer_id])
            except Exception:
                pass
        self.buffer_id = 0
        self.vertices = None
        self.count = 0


class InterleavedVertexRange:
    """A lightweight texture range view sharing its owner's single VBO."""

    _interleaved = True
    _position_size = 3
    _color_size = 4
    _texcoord_size = 4
    _generic = []

    def __init__(self, owner, first, count, sway_location=None):
        self.owner = owner
        self.first = int(first)
        self.count = int(count)
        self.sway_location = sway_location
        self._stride = owner.STRIDE
        self._base_offset = self.first * owner.STRIDE

    @property
    def _position_vbo(self):
        return self.owner.buffer_id

    @property
    def _color_vbo(self):
        return self.owner.buffer_id

    @property
    def _texcoord_vbo(self):
        return self.owner.buffer_id

    def draw(self, mode):
        self.owner.draw(mode, self.first, self.count, self.sway_location)

    def delete(self):
        # The owning DisposableBatch deletes the shared VBO exactly once.
        self.count = 0


class _ChunkBufferPage(InterleavedVertexList):
    """One fixed-size GPU buffer shared by independently rebuilt sections."""

    def __init__(self, capacity):
        from pyglet.graphics.allocation import Allocator
        self.allocator = Allocator(capacity)
        self.count = capacity
        self.vertices = None
        self._vaos = {}
        self.buffer_id = int(glGenBuffers(1))
        glBindBuffer(GL_ARRAY_BUFFER, self.buffer_id)
        try:
            glBufferData(GL_ARRAY_BUFFER, capacity * self.STRIDE, None, GL_DYNAMIC_DRAW)
        except Exception:
            self.delete()
            raise
        finally:
            glBindBuffer(GL_ARRAY_BUFFER, 0)


class ChunkBufferPool:
    """Publish a new range before releasing a section's last valid range."""

    def __init__(self):
        self.pages = []

    def upload(self, vertices):
        from pyglet.graphics.allocation import AllocatorMemoryException
        count = len(vertices)
        for page in self.pages:
            try:
                first = page.allocator.alloc(count)
                break
            except AllocatorMemoryException:
                continue
        else:
            page = _ChunkBufferPage(max(131072, count))
            self.pages.append(page)
            first = page.allocator.alloc(count)
        glBindBuffer(GL_ARRAY_BUFFER, page.buffer_id)
        try:
            glBufferSubData(GL_ARRAY_BUFFER, first * page.STRIDE, vertices.nbytes, vertices)
        except Exception:
            self.release(page, first, count)
            raise
        finally:
            glBindBuffer(GL_ARRAY_BUFFER, 0)
        return page, first

    def release(self, page, first, count):
        page.allocator.dealloc(first, count)
        if not page.allocator.starts:
            self.pages.remove(page)
            page.delete()


def _range_state(entry):
    mode, group, view = entry
    return mode, id(group), view.owner, view.sway_location


def draw_runs(entries):
    """Keep draw order; only adjacent ranges with identical GL state combine."""
    for _, run in groupby(entries, key=_range_state):
        yield list(run)


def submit_run(run):
    mode, _, view = run[0]
    if len(run) == 1:
        glDrawArrays(mode, view.first, view.count)
    else:
        firsts = (ctypes.c_int * len(run))(*(entry[2].first for entry in run))
        counts = (ctypes.c_int * len(run))(*(entry[2].count for entry in run))
        glMultiDrawArrays(mode, firsts, counts, len(run))


def _restore_vertex_array(previous):
    # Pyglet can finalize a retired UI batch's VAO while Python is assembling
    # draw ranges (e.g. on a shader toggle). A deleted name cannot be rebound.
    glBindVertexArray(previous if previous and glIsVertexArray(previous) else 0)


def draw_vertices(mode, vertices, components=3):
    count = len(vertices) // components
    vertex_list = FixedFunctionVertexList(count, (f"v{components}f", vertices))
    try:
        vertex_list.draw(mode)
    finally:
        # Deletion is safe after submission: GL retains the buffer until pending
        # commands finish. The block-selection outline uses this every frame.
        vertex_list.delete()


class DisposableBatch:
    """Small fixed-function batch retaining the world's existing API."""

    def __init__(self, pool=None):
        self.vertex_lists = []
        self._entries = []
        self._owners = []
        self._pool = pool
        self._regions = []

    def add(self, count, mode, group, *attributes):
        vertex_list = FixedFunctionVertexList(count, *attributes)
        self.vertex_lists.append(vertex_list)
        self._entries.append((mode, group, vertex_list))
        return vertex_list

    def add_compiled(self, mesh):
        """Add one compiled pass; texture ranges share exactly one VBO."""
        if self._pool is None:
            owner = InterleavedVertexList(mesh.vertices)
            self._owners.append(owner)
            first = 0
        else:
            owner, first = self._pool.upload(mesh.vertices)
            self._regions.append((owner, first, mesh.vertex_count))
        for draw_range in mesh.ranges:
            vertex_list = owner.view(
                first + draw_range.first, draw_range.count, draw_range.sway_location,
            )
            self.vertex_lists.append(vertex_list)
            self._entries.append((draw_range.mode, draw_range.group, vertex_list))
        return owner

    def draw(self):
        from OpenGL.GL import glEnable
        for mode, group, vertex_list in self._entries:
            if group is not None:
                group.set_state()
                texture = getattr(group, "texture", None)
                if texture is not None:
                    glEnable(texture.target)
            try:
                vertex_list.draw(mode)
            finally:
                if group is not None:
                    group.unset_state()

    def reset(self):
        lists, self.vertex_lists = self.vertex_lists, []
        owners, self._owners = self._owners, []
        self._entries = []
        for vertex_list in lists:
            vertex_list.delete()
        for owner in owners:
            owner.delete()
        for region in self._regions:
            self._pool.release(*region)
        self._regions.clear()

    def dispose(self):
        self.reset()


def draw_batches_by_texture(batches, sort_textures=True):
    """Draw many chunk batches with one texture state change per group.

    Stable sorting retains front-to-back chunk order inside each texture. Water
    disables sorting to retain its global back-to-front order.
    """
    entries = [entry for batch in batches for entry in batch._entries]
    if not entries:
        return 0
    if sort_textures:
        entries.sort(key=lambda entry: id(entry[1]))
    # Compiled chunk passes contain only texture groups and immutable ranges.
    # Save the incoming VAO once for the pass, rather than once per texture
    # range. Mixed/custom batches retain their usual vertex list semantics.
    compiled = all(isinstance(entry[2], InterleavedVertexRange) for entry in entries) and bool(glBindVertexArray)
    previous = glGetIntegerv(GL_VERTEX_ARRAY_BINDING) if compiled else None
    try:
        return _draw_texture_ranges(entries, compiled)
    finally:
        if compiled:
            _restore_vertex_array(previous)


def _draw_texture_ranges(entries, compiled):
    from OpenGL.GL import glEnable
    draw_calls = 0
    for _, group_entries in groupby(entries, key=lambda entry: id(entry[1])):
        group_entries = list(group_entries)
        group = group_entries[0][1]
        if group is not None:
            group.set_state()
            texture = getattr(group, "texture", None)
            if texture is not None:
                glEnable(texture.target)
        try:
            if compiled:
                for run in draw_runs(group_entries):
                    view = run[0][2]
                    view.owner.bind_layout(view.sway_location)
                    submit_run(run)
                    draw_calls += 1
            else:
                for mode, _, vertex_list in group_entries:
                    vertex_list.draw(mode)
                    draw_calls += 1
        finally:
            if group is not None:
                group.unset_state()
    return draw_calls
