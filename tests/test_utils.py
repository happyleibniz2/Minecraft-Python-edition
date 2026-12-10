"""Reusable Phase 1 headless helpers, implemented with pyglet 2.x GL only."""

import ctypes
import os
import time
from pathlib import Path

import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import (
    GL_LINK_STATUS,
    GL_NO_ERROR,
    GL_TRUE,
    GLint,
    glGetError,
    glGetProgramiv,
    glIsProgram,
)
from PIL import Image

from tests import headless


def create_hidden_window(width=160, height=120):
    """Create an invisible window requesting a GL 3.3-capable context.

    EGL headless is used where pyglet supports desktop GL through it. This
    Windows host exposes only ES through ANGLE, so it uses the project's
    established invisible-WGL fallback instead. The driver selects the final
    profile; requesting 3.3 does not promise a core profile.
    """
    pyglet.options["headless"] = os.name != "nt"
    pyglet.options["shadow_window"] = False
    pyglet.options["audio"] = ("silent",)
    config = pyglet.gl.Config(
        major_version=3,
        minor_version=3,
        double_buffer=True,
        depth_size=24,
    )
    window = pyglet.window.Window(
        width=int(width),
        height=int(height),
        caption="Phase 1 headless smoke",
        config=config,
        visible=False,
        resizable=False,
        vsync=False,
    )
    if window.visible:
        window.close()
        raise AssertionError("A visible window was created during headless tests")
    window.switch_to()
    return window


def restore_context(context):
    """Restore a context that was current before a temporary test window."""
    if context is not None and getattr(pyglet.gl, "current_context", None) is not context:
        context.set_current()


def capture_screenshot(window, path: str) -> None:
    """Save the back buffer without initializing Pyglet's global buffer manager."""
    from OpenGL.GL import (
        GL_BACK, GL_PACK_ALIGNMENT, GL_RGBA, GL_UNSIGNED_BYTE, GLubyte,
        glPixelStorei, glReadBuffer, glReadPixels,
    )

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    window.switch_to()
    pyglet.gl.glFinish()
    width, height = int(window.width), int(window.height)
    pixels = (GLubyte * (width * height * 4))()
    glReadBuffer(GL_BACK)
    glPixelStorei(GL_PACK_ALIGNMENT, 1)
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels)
    image = Image.frombytes("RGBA", (width, height), bytes(pixels))
    image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(destination, format="PNG")

    if not destination.is_file() or destination.stat().st_size == 0:
        raise AssertionError(f"Screenshot is empty: {destination}")
    with Image.open(destination) as saved:
        saved.verify()
    with Image.open(destination) as saved:
        if saved.width <= 0 or saved.height <= 0:
            raise AssertionError(f"Invalid screenshot dimensions: {saved.size}")
        extrema = saved.convert("RGB").getextrema()
    headless.log(
        f"Screenshot {destination}: {destination.stat().st_size} bytes; extrema={extrema}"
    )


def measure_frame_time(window, n_frames: int = 100) -> float:
    """Measure clear/dispatch/flip frames and return average milliseconds."""
    frames = int(n_frames)
    if frames <= 0:
        raise ValueError("n_frames must be positive")
    window.switch_to()
    samples = []
    for _ in range(frames):
        started = time.perf_counter()
        window.dispatch_events()
        pyglet.clock.tick()
        window.clear()
        window.flip()
        samples.append(time.perf_counter() - started)
    pyglet.gl.glFinish()
    average_ms = sum(samples) / len(samples) * 1000.0
    maximum_ms = max(samples) * 1000.0
    headless.log(
        f"Frame timer: {frames} frames; average={average_ms:.3f} ms; "
        f"max={maximum_ms:.3f} ms; budget=33.00 ms"
    )
    return average_ms


def verify_shader_compiled(shader_program) -> bool:
    """Return True for a valid linked program with no pending GL error."""
    program_id = getattr(shader_program, "id", shader_program)
    try:
        program_id = int(program_id)
    except (TypeError, ValueError):
        return False
    if program_id <= 0 or not glIsProgram(program_id):
        return False
    linked = GLint()
    glGetProgramiv(program_id, GL_LINK_STATUS, ctypes.byref(linked))
    if linked.value != GL_TRUE:
        return False
    clean = True
    while glGetError() != GL_NO_ERROR:
        clean = False
    return clean


def compare_screenshots(path_a: str, path_b: str) -> bool:
    """Compare two PNGs exactly by dimensions and RGBA pixel values."""
    with Image.open(path_a) as image_a, Image.open(path_b) as image_b:
        rgba_a = image_a.convert("RGBA")
        rgba_b = image_b.convert("RGBA")
        return rgba_a.size == rgba_b.size and rgba_a.tobytes() == rgba_b.tobytes()
