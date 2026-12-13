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

import numpy as np
from OpenGL.GL import (
    GL_ARRAY_BUFFER,
    GL_COLOR_ARRAY,
    GL_FALSE,
    GL_FLOAT,
    GL_STATIC_DRAW,
    GL_TEXTURE_COORD_ARRAY,
    GL_VERTEX_ARRAY,
    glBindBuffer,
    glBufferData,
    glBufferSubData,
    glColorPointer,
    glDeleteBuffers,
    glDisableClientState,
    glDisableVertexAttribArray,
    glDrawArrays,
    glEnableClientState,
    glEnableVertexAttribArray,
    glGenBuffers,
    glTexCoordPointer,
    glVertexAttribPointer,
    glVertexPointer,
)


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

    def view(self, first, count, sway_location=None):
        return InterleavedVertexRange(self, first, count, sway_location)

    def draw(self, mode, first=0, count=None, sway_location=None):
        if not self.buffer_id:
            return
        count = self.count - first if count is None else int(count)
        if count <= 0:
            return
        base = int(first) * self.STRIDE
        enabled = []
        try:
            glBindBuffer(GL_ARRAY_BUFFER, self.buffer_id)
            glEnableClientState(GL_VERTEX_ARRAY)
            glEnableClientState(GL_COLOR_ARRAY)
            glEnableClientState(GL_TEXTURE_COORD_ARRAY)
            enabled.extend((GL_VERTEX_ARRAY, GL_COLOR_ARRAY, GL_TEXTURE_COORD_ARRAY))
            glVertexPointer(3, GL_FLOAT, self.STRIDE,
                            ctypes.c_void_p(base + self.POSITION_OFFSET))
            glColorPointer(4, GL_FLOAT, self.STRIDE,
                           ctypes.c_void_p(base + self.COLOR_OFFSET))
            glTexCoordPointer(4, GL_FLOAT, self.STRIDE,
                              ctypes.c_void_p(base + self.TEXCOORD_OFFSET))
            if sway_location is not None:
                glEnableVertexAttribArray(sway_location)
                glVertexAttribPointer(
                    sway_location, 1, GL_FLOAT, GL_FALSE, self.STRIDE,
                    ctypes.c_void_p(base + self.SWAY_OFFSET),
                )
            glDrawArrays(mode, 0, count)
        finally:
            if sway_location is not None:
                glDisableVertexAttribArray(sway_location)
            for state in enabled:
                glDisableClientState(state)
            glBindBuffer(GL_ARRAY_BUFFER, 0)

    def delete(self):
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

    def __init__(self):
        self.vertex_lists = []
        self._entries = []
        self._owners = []

    def add(self, count, mode, group, *attributes):
        vertex_list = FixedFunctionVertexList(count, *attributes)
        self.vertex_lists.append(vertex_list)
        self._entries.append((mode, group, vertex_list))
        return vertex_list

    def add_compiled(self, mesh):
        """Add one compiled pass; texture ranges share exactly one VBO."""
        owner = InterleavedVertexList(mesh.vertices)
        self._owners.append(owner)
        for draw_range in mesh.ranges:
            vertex_list = owner.view(
                draw_range.first, draw_range.count, draw_range.sway_location,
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

    def dispose(self):
        self.reset()


def draw_batches_by_texture(batches):
    """Draw many chunk batches with one texture state change per group.

    Stable sorting retains front-to-back chunk order inside each texture. Water
    deliberately does not use this helper because it needs global back-to-front
    chunk ordering instead.
    """
    entries = [entry for batch in batches for entry in batch._entries]
    entries.sort(key=lambda entry: id(entry[1]))
    from OpenGL.GL import glEnable
    index = 0
    draw_calls = 0
    while index < len(entries):
        group = entries[index][1]
        if group is not None:
            group.set_state()
            texture = getattr(group, "texture", None)
            if texture is not None:
                glEnable(texture.target)
        try:
            while index < len(entries) and entries[index][1] is group:
                mode, _group, vertex_list = entries[index]
                vertex_list.draw(mode)
                draw_calls += 1
                index += 1
        finally:
            if group is not None:
                group.unset_state()
    return draw_calls
