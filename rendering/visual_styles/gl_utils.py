"""Small pyglet 2.x GL helpers shared only by additive visual styles."""

import ctypes
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import (
    GL_ARRAY_BUFFER,
    GL_ARRAY_BUFFER_BINDING,
    GL_ELEMENT_ARRAY_BUFFER,
    GL_FALSE,
    GL_FLOAT,
    GL_LINK_STATUS,
    GL_NO_ERROR,
    GL_STATIC_DRAW,
    GL_TEXTURE0,
    GL_TRIANGLES,
    GL_TRUE,
    GL_VERTEX_ARRAY_BINDING,
    GLint,
    GLuint,
    glActiveTexture,
    glBindBuffer,
    glBindTexture,
    glBindVertexArray,
    glBufferData,
    glDeleteBuffers,
    glDeleteVertexArrays,
    glEnableVertexAttribArray,
    glGenBuffers,
    glGenVertexArrays,
    glGetError,
    glGetIntegerv,
    glGetProgramiv,
    glGetUniformLocation,
    glUniformMatrix4fv,
    glUseProgram,
    glVertexAttribPointer,
)
from pyglet.graphics.shader import Shader, ShaderProgram


def load_program(vertex_path, fragment_path):
    """Compile/link GLSL with pyglet and reject link or subsequent GL errors."""
    while glGetError() != GL_NO_ERROR:
        pass
    vertex = Shader(Path(vertex_path).read_text(encoding="utf-8"), "vertex")
    fragment = Shader(Path(fragment_path).read_text(encoding="utf-8"), "fragment")
    program = ShaderProgram(vertex, fragment)
    linked = GLint()
    glGetProgramiv(program.id, GL_LINK_STATUS, ctypes.byref(linked))
    if linked.value != GL_TRUE:
        raise RuntimeError(f"Shader link failed: {vertex_path} + {fragment_path}")
    errors = []
    while True:
        error = glGetError()
        if error == GL_NO_ERROR:
            break
        errors.append(error)
    if errors:
        raise RuntimeError(f"GL errors after shader link: {errors}")
    return program


def uniform_location(program, name):
    return glGetUniformLocation(program.id, name.encode("ascii"))


def use_program(program):
    glUseProgram(program.id if hasattr(program, "id") else int(program or 0))


def matrix_from_fixed_function(which):
    """Copy a legacy matrix without changing it, for the additive GLSL path."""
    from pyglet.gl import GLfloat, glGetFloatv

    values = (GLfloat * 16)()
    glGetFloatv(which, values)
    return values


def upload_matrix(program, name, values):
    location = uniform_location(program, name)
    if location >= 0:
        glUniformMatrix4fv(location, 1, GL_FALSE, values)


@contextmanager
def preserve_vertex_array_state():
    """Isolate optional resource creation from the compatibility renderer."""
    previous_vao = GLint()
    previous_vbo = GLint()
    glGetIntegerv(GL_VERTEX_ARRAY_BINDING, ctypes.byref(previous_vao))
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, ctypes.byref(previous_vbo))
    try:
        yield
    finally:
        glBindVertexArray(previous_vao.value)
        glBindBuffer(GL_ARRAY_BUFFER, previous_vbo.value)


def create_fullscreen_triangle():
    """Return a VAO/VBO full-screen triangle with position and UV attributes."""
    vertices = np.array(
        [-1.0, -1.0, 0.0, 0.0,
          3.0, -1.0, 2.0, 0.0,
         -1.0,  3.0, 0.0, 2.0],
        dtype=np.float32,
    )
    previous_vao = GLint()
    previous_vbo = GLint()
    glGetIntegerv(GL_VERTEX_ARRAY_BINDING, ctypes.byref(previous_vao))
    glGetIntegerv(GL_ARRAY_BUFFER_BINDING, ctypes.byref(previous_vbo))
    vao = GLuint()
    vbo = GLuint()
    glGenVertexArrays(1, vao)
    glGenBuffers(1, vbo)
    glBindVertexArray(vao)
    glBindBuffer(GL_ARRAY_BUFFER, vbo)
    glBufferData(
        GL_ARRAY_BUFFER, vertices.nbytes,
        vertices.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW,
    )
    glEnableVertexAttribArray(0)
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(0))
    glEnableVertexAttribArray(1)
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, ctypes.c_void_p(8))
    glBindVertexArray(previous_vao.value)
    glBindBuffer(GL_ARRAY_BUFFER, previous_vbo.value)
    return {"vao": vao.value, "vbo": vbo.value, "count": 3, "mode": GL_TRIANGLES}


def delete_fullscreen_triangle(geometry):
    if not geometry:
        return
    if geometry.get("vbo"):
        glDeleteBuffers(1, (GLuint * 1)(geometry["vbo"]))
    if geometry.get("vao"):
        glDeleteVertexArrays(1, (GLuint * 1)(geometry["vao"]))
    geometry.clear()


def bind_group_texture(group):
    """Bind an existing static or animated TextureGroup to texture unit zero."""
    glActiveTexture(GL_TEXTURE0)
    if group is None:
        return False
    # AnimatedTextureGroup owns frame selection in set_state(). Static pyglet
    # TextureGroups expose .texture and need no frame-clock duplication here.
    if hasattr(group, "frames"):
        group.set_state()
        return True
    texture = getattr(group, "texture", group)
    target = getattr(texture, "target", None)
    texture_id = getattr(texture, "id", None)
    if target is None or texture_id is None:
        return False
    glBindTexture(target, texture_id)
    return True
