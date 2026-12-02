"""Strict OpenGL shader compilation/link verification."""

from OpenGL.GL import (
    GL_COMPILE_STATUS,
    GL_FRAGMENT_SHADER,
    GL_LINK_STATUS,
    GL_NO_ERROR,
    GL_VERTEX_SHADER,
    glGetError,
    glGetProgramInfoLog,
    glGetProgramiv,
    glGetShaderInfoLog,
    glGetShaderiv,
)
from OpenGL.GL.shaders import compileProgram, compileShader


def compile_shader_program(vertex_source, fragment_source):
    """Compile/link GLSL and fail loudly on compile, link, or GL errors."""
    vertex = compileShader(vertex_source, GL_VERTEX_SHADER)
    if not glGetShaderiv(vertex, GL_COMPILE_STATUS):
        raise RuntimeError(glGetShaderInfoLog(vertex).decode(errors="replace"))
    fragment = compileShader(fragment_source, GL_FRAGMENT_SHADER)
    if not glGetShaderiv(fragment, GL_COMPILE_STATUS):
        raise RuntimeError(glGetShaderInfoLog(fragment).decode(errors="replace"))
    program = compileProgram(vertex, fragment)
    if not glGetProgramiv(program, GL_LINK_STATUS):
        log = glGetProgramInfoLog(program).decode(errors="replace")
        raise RuntimeError(f"Shader link failed: {log}")
    error = glGetError()
    if error != GL_NO_ERROR:
        raise RuntimeError(f"GL error 0x{error:04x} after shader program link")
    return program
