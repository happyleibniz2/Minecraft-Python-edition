"""Strict OpenGL shader compilation/link verification."""

import re
from pathlib import Path

from OpenGL.GL import (
    GL_COMPILE_STATUS,
    GL_FRAGMENT_SHADER,
    GL_LINK_STATUS,
    GL_NO_ERROR,
    GL_VERTEX_SHADER,
    glDeleteShader,
    glGetError,
    glGetProgramInfoLog,
    glGetProgramiv,
    glGetShaderInfoLog,
    glGetShaderiv,
)
from OpenGL.GL.shaders import compileProgram, compileShader


_INCLUDE = re.compile(r'^[ \t]*#include[ \t]+"([^"]+)"[ \t]*$', re.MULTILINE)


def resolve_shader_includes(source, root):
    """Expand local GLSL includes with cycle and root-escape protection.

    Absolute-looking includes such as ``/pipeline_config.glsl`` are rooted at
    ``root``; other includes are relative to the file containing them.
    """
    root = Path(root).resolve()

    def expand(text, current_directory, stack):
        def replace(match):
            name = match.group(1)
            candidate = (
                root / name.lstrip("/")
                if name.startswith("/")
                else current_directory / name
            ).resolve()
            try:
                candidate.relative_to(root)
            except ValueError as error:
                raise ValueError(f"Shader include escapes {root}: {name}") from error
            if candidate in stack:
                chain = " -> ".join(path.name for path in (*stack, candidate))
                raise ValueError(f"Cyclic shader include: {chain}")
            included = candidate.read_text(encoding="utf-8")
            return expand(included, candidate.parent, (*stack, candidate))

        return _INCLUDE.sub(replace, text)

    return expand(str(source), root, ())


def compile_shader_program(vertex_source, fragment_source, include_root=None):
    """Compile/link GLSL and fail loudly on compile, link, or GL errors."""
    if include_root is not None:
        vertex_source = resolve_shader_includes(vertex_source, include_root)
        fragment_source = resolve_shader_includes(fragment_source, include_root)
    shaders = []
    try:
        vertex = compileShader(vertex_source, GL_VERTEX_SHADER)
        shaders.append(vertex)
        if not glGetShaderiv(vertex, GL_COMPILE_STATUS):
            raise RuntimeError(glGetShaderInfoLog(vertex).decode(errors="replace"))
        fragment = compileShader(fragment_source, GL_FRAGMENT_SHADER)
        shaders.append(fragment)
        if not glGetShaderiv(fragment, GL_COMPILE_STATUS):
            raise RuntimeError(glGetShaderInfoLog(fragment).decode(errors="replace"))
        program = compileProgram(vertex, fragment)
    finally:
        # Linked programs retain the shader binaries; these names are no longer
        # needed and must not accumulate across renderer reinitialization.
        for shader in shaders:
            glDeleteShader(shader)
    if not glGetProgramiv(program, GL_LINK_STATUS):
        log = glGetProgramInfoLog(program).decode(errors="replace")
        raise RuntimeError(f"Shader link failed: {log}")
    error = glGetError()
    if error != GL_NO_ERROR:
        raise RuntimeError(f"GL error 0x{error:04x} after shader program link")
    return program
