"""Shared no-visible-window, no-audio test infrastructure."""

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / ".test_deps"
OUTPUT = ROOT / "test_output"
LOG_PATH = OUTPUT / "test_log.txt"
OUTPUT.mkdir(exist_ok=True)
if DEPS.is_dir() and str(DEPS) not in sys.path:
    sys.path.insert(0, str(DEPS))
    # Child processes (for example multiplayer import-isolation checks) must
    # see the same project-local dependencies as the test interpreter.
    python_path = [str(DEPS), str(ROOT)]
    if os.environ.get("PYTHONPATH"):
        python_path.append(os.environ["PYTHONPATH"])
    os.environ["PYTHONPATH"] = os.pathsep.join(python_path)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

# ANGLE is used only to satisfy pyglet's EGL loader on platforms that support a
# desktop EGL profile.  No Qt application or window is ever constructed.
QT_BIN = DEPS / "PyQt5" / "Qt5" / "bin"
if QT_BIN.is_dir():
    os.environ["PATH"] = str(QT_BIN) + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(QT_BIN))

# This Windows installation has ANGLE's ES-only EGL, while the voxel renderer
# requires desktop compatibility GL.  Use an invisible WGL framebuffer there;
# platforms with a desktop EGL driver use pyglet's actual headless backend.
_use_egl_headless = os.name != "nt" and os.environ.get("PYGLET_HEADLESS", "true").lower() not in ("0", "false", "no")
os.environ["PYGLET_HEADLESS"] = "true" if _use_egl_headless else "false"
os.environ["PYGLET_SHADOW_WINDOW"] = "False"

import pyglet
pyglet.options["headless"] = _use_egl_headless
pyglet.options["shadow_window"] = False
pyglet.options["audio"] = ("silent",)
pyglet.options["debug_gl"] = False
pyglet.resource.path = [str(ROOT)]
pyglet.resource.reindex()

BACKEND = "pyglet EGL headless" if _use_egl_headless else "invisible offscreen WGL (EGL desktop profile unavailable)"


def log(message):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {message}"
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return line


def reset_log():
    LOG_PATH.write_text(
        f"Pyglet {pyglet.version}; backend: {BACKEND}; audio: silent/no media\n",
        encoding="utf-8",
    )


_shared_host = None


def create_host(width=320, height=240):
    """Return the session's single invisible OpenGL context.

    The game deliberately owns exactly one window/context.  Recreating it
    between test classes invalidates pyglet's texture cache and GL object IDs,
    so all GL tests share this host and resize it on demand instead.
    """
    global _shared_host
    from OpenGL.GL import glViewport

    host = _shared_host
    if host is not None and host.window is not None:
        # A focused smoke test may have owned a temporary context.  Reassert
        # the shared context and its performance contract before every fixture.
        host.window.switch_to()
        host.window.set_vsync(False)
        if host.size != (width, height):
            host.set_size(width, height)
            host.window.switch_to()
            # On invisible WGL windows the drawable does not track the logical
            # size until native events and a swap are processed.  Without this,
            # later tests render into the old, smaller framebuffer even though
            # GL_VIEWPORT and Window.width/height report the new dimensions.
            host.window.dispatch_events()
            host.window.flip()
            log(f"Resized shared invisible context to {width}x{height}")
        glViewport(0, 0, width, height)
        return host

    from game.host import PygletHost
    host = PygletHost(width, height, caption="Headless tests", vsync=False,
                      resizable=False, headless=True)
    if host.window.visible:
        host.close()
        raise AssertionError("A visible window was created during headless tests")
    host.window.switch_to()
    glViewport(0, 0, width, height)
    _shared_host = host
    log(f"Created shared invisible context {width}x{height}; backend={BACKEND}")
    return host


def shutdown():
    """Close the shared invisible context once at the end of the session."""
    global _shared_host
    host = _shared_host
    _shared_host = None
    if host is not None:
        host.close()
        log("Closed shared invisible context")


def assert_no_gl_error(stage="OpenGL operation"):
    from OpenGL.GL import GL_NO_ERROR, glGetError
    errors = []
    while True:
        error = glGetError()
        if error == GL_NO_ERROR:
            break
        errors.append(error)
    if errors:
        raise AssertionError(f"{stage}: GL errors {errors}")


def _save_color_buffer(host, filename, read_buffer):
    from OpenGL.GL import (
        GL_PACK_ALIGNMENT, GL_RGBA, GL_UNSIGNED_BYTE, GLubyte,
        glFinish, glPixelStorei, glReadBuffer, glReadPixels,
    )
    from PIL import Image
    host.window.switch_to()
    path = OUTPUT / filename
    width, height = host.size
    pixels = (GLubyte * (width * height * 4))()
    glFinish()
    glReadBuffer(read_buffer)
    glPixelStorei(GL_PACK_ALIGNMENT, 1)
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels)
    image = Image.frombytes("RGBA", (width, height), bytes(pixels))
    image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    image.save(path, format="PNG")
    if not path.is_file() or path.stat().st_size <= 100:
        raise AssertionError(f"Screenshot is empty: {path}")
    with Image.open(path) as saved:
        saved.verify()
    with Image.open(path) as saved:
        if saved.width <= 0 or saved.height <= 0:
            raise AssertionError(f"Invalid screenshot dimensions: {saved.size}")
        extrema = saved.convert("RGB").getextrema()
    log(f"Screenshot {filename}: {path.stat().st_size} bytes; extrema={extrema}")
    return path


def capture(host, filename):
    """Read the displayed front buffer after a swap and save a verified PNG."""
    from OpenGL.GL import GL_FRONT
    return _save_color_buffer(host, filename, GL_FRONT)


def capture_back(host, filename):
    """Read the just-rendered back buffer before a swap (deterministic)."""
    from OpenGL.GL import GL_BACK
    return _save_color_buffer(host, filename, GL_BACK)


def measure_frames(draw_frame, frames=100, budget_ms=33.0, synchronize_gpu=False):
    """Measure complete update/draw/flip frames with a monotonic clock.

    ``synchronize_gpu`` includes rendering work that OpenGL would otherwise
    queue asynchronously. Use it for renderer benchmarks; leaving it disabled
    retains the original update/submission timing used by older tests.
    """
    from OpenGL.GL import glFinish
    samples = []
    for _ in range(frames):
        if synchronize_gpu:
            glFinish()
        started = time.perf_counter()
        draw_frame()
        if synchronize_gpu:
            glFinish()
        samples.append(time.perf_counter() - started)
    # Do not let asynchronous GPU work leak into the next test's scene setup or
    # benchmark. The final fence remains outside the measured samples.
    glFinish()
    average_ms = sum(samples) / len(samples) * 1000
    maximum_ms = max(samples) * 1000
    log(f"Performance: {frames} frames; average={average_ms:.3f} ms; max={maximum_ms:.3f} ms; budget={budget_ms:.2f} ms")
    if average_ms >= budget_ms:
        raise AssertionError(f"Average frame time {average_ms:.3f} ms exceeds {budget_ms:.2f} ms")
    return {"average_ms": average_ms, "maximum_ms": maximum_ms, "samples": samples}
