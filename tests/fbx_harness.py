"""Strict no-Pyglet-window/no-audio FBX render verification.

Run directly with ``python tests/fbx_harness.py``.  Windows lacks a usable EGL
surfaceless desktop driver on this machine, so an invisible native WGL surface
is used explicitly while ``pyglet.options['headless']`` remains True.  No
``pyglet.window.Window``, GUI element, external image, or audio device is made.
"""

import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
QT_BIN = ROOT / ".test_deps" / "PyQt5" / "Qt5" / "bin"
if QT_BIN.is_dir():
    os.environ["PATH"] = str(QT_BIN) + os.pathsep + os.environ.get("PATH", "")

import numpy as np
import pyglet

_ORIGINAL_HEADLESS = pyglet.options["headless"]
pyglet.options["shadow_window"] = False
# Select the native desktop backend before importing GL on Windows. The
# framebuffer below is supplied explicitly; loading Pyglet's EGL backend
# here would require EGL just to run a WGL test in a fresh process.
pyglet.options["headless"] = os.name != "nt"
pyglet.options["audio"] = ("silent",)
pyglet.options["debug_gl"] = False

import pyglet.gl
if os.name == "nt":
    import pyglet.window  # bind Win32 types with the shadow window disabled
from OpenGL.GL import (
    GL_BACK,
    GL_COLOR_BUFFER_BIT,
    GL_CULL_FACE,
    GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST,
    GL_LESS,
    GL_MODELVIEW,
    GL_NO_ERROR,
    GL_PROJECTION,
    GL_RGB,
    GL_UNSIGNED_BYTE,
    glClear,
    glClearColor,
    glDepthFunc,
    glDisable,
    glEnable,
    glFinish,
    glGetError,
    glIsProgram,
    glLoadIdentity,
    glMatrixMode,
    glReadBuffer,
    glReadPixels,
    glViewport,
)
from OpenGL.GLU import gluLookAt, gluPerspective

from game.renderer.fbx_renderer import FBXRenderer

pyglet.options["headless"] = _ORIGINAL_HEADLESS


class _InvisibleWGLContext:
    """A native, never-shown framebuffer surface, not a Pyglet window."""

    def __init__(self, width=64, height=64):
        if os.name != "nt":
            raise RuntimeError("This explicit WGL fallback requires Windows")
        self.width = int(width)
        self.height = int(height)
        self.previous_context = pyglet.gl.current_context
        self.hwnd = None
        self.hdc = None
        self.context = None
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._set_prototypes()
        from pyglet.display.win32 import Win32Canvas, Win32Display
        from pyglet.gl.win32 import Win32Config, Win32Context

        self.hwnd = self.user32.CreateWindowExW(
            0, "STATIC", "fbx-offscreen", 0x80000000,
            0, 0, self.width, self.height,
            None, None, None, None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hdc = self.user32.GetDC(self.hwnd)
        if not self.hdc:
            raise ctypes.WinError(ctypes.get_last_error())
        display = Win32Display()
        canvas = Win32Canvas(display, self.hwnd, self.hdc)
        template = Win32Config(double_buffer=True, depth_size=24)
        configs = template.match(canvas)
        errors = []
        for config in configs:
            try:
                # The FBX shader uses GLSL 330 *and* reads the fixed-function
                # camera matrices used by the game. A versioned ARB request
                # can silently select a core-only profile if another test
                # already created a context. Use the compatibility WGL path.
                context = Win32Context(config, None)
                context.attach(canvas)
                context.set_current()
                self.context = context
                break
            except Exception as error:
                errors.append(str(error))
        if self.context is None:
            raise RuntimeError("No offscreen OpenGL 3.3 context: " + "; ".join(errors))
        glViewport(0, 0, self.width, self.height)

    def _set_prototypes(self):
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        self.user32.GetDC.restype = wintypes.HDC
        self.user32.GetDC.argtypes = [wintypes.HWND]
        self.user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.user32.DestroyWindow.argtypes = [wintypes.HWND]
        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user32.IsWindowVisible.restype = wintypes.BOOL

    @property
    def visible(self):
        return bool(self.hwnd and self.user32.IsWindowVisible(self.hwnd))

    def close(self):
        if self.previous_context is not None and self.previous_context is not self.context:
            self.previous_context.set_current()
        if self.context is not None:
            self.context.destroy()
            self.context = None
        if self.hwnd and self.hdc:
            self.user32.ReleaseDC(self.hwnd, self.hdc)
            self.hdc = None
        if self.hwnd:
            self.user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def _reject_external_image(*args, **kwargs):
    raise AssertionError("External images/textures are forbidden in the FBX harness")


def run_fbx_headless_test(model_path=None):
    """Load, scale, place and render one FBX; return machine-checkable stats."""
    pyglet.options["headless"] = True
    pyglet.options["shadow_window"] = False
    pyglet.options["audio"] = ("silent",)
    if model_path is None:
        model_path = (
            ROOT / "mods" / "GenshinCharacters" / "assets" / "Characters"
            / "Aether" / "Default" / "Avatar_Boy_Sword_PlayerBoy.fbx"
        )
    model_path = Path(model_path).resolve()
    if not model_path.is_file():
        raise FileNotFoundError(model_path)

    original_load = pyglet.image.load
    windows_before = set(pyglet.app.windows)
    original_resource_image = pyglet.resource.image
    original_resource_texture = pyglet.resource.texture
    pyglet.image.load = _reject_external_image
    pyglet.resource.image = _reject_external_image
    pyglet.resource.texture = _reject_external_image
    context = None
    renderer = None
    try:
        context = _InvisibleWGLContext(64, 64)
        if context.visible:
            raise AssertionError("The native offscreen surface became visible")
        renderer = FBXRenderer(texture_resolution=4)
        if not glIsProgram(renderer.program.id):
            raise AssertionError("FBX shader did not link")

        started = time.perf_counter()
        asset = renderer.load(model_path, target_height=1.8, scale=1.0)
        load_ms = (time.perf_counter() - started) * 1000
        if renderer.load(model_path, target_height=1.8, scale=1.0) is not asset:
            raise AssertionError("FBX GPU cache did not reuse the character batch")

        from game.entity.FBXMob import FBXMob
        scene = SimpleNamespace(allowEvents={}, stuffBatch=None)
        mob = FBXMob(
            scene, model_path=model_path, entity_id="genshin_aether",
            target_height=1.8, renderer=renderer,
        )
        if mob.asset is not asset:
            raise AssertionError("Mob did not share the cached FBX asset")
        original_group = renderer.texture_group
        original_list = asset.vertex_list
        renderer.set_texture_resolution(8)
        if renderer.texture_group is not original_group or asset.vertex_list is not original_list:
            raise AssertionError("Texture toggle unnecessarily rebuilt the mesh batch")
        if renderer.texture.width != 8 or renderer.texture.height != 8:
            raise AssertionError("Texture resolution toggle did not resize the placeholder")
        renderer.set_texture_resolution(4)
        mob.position = [0.0, 1.25, 0.0]
        mob.rotation = [0.0, 0.0, 0.0]

        bounds = asset.bounding_box
        if asset.vertex_count <= 0 or asset.index_count <= 0:
            raise AssertionError("FBX produced empty geometry")
        if asset.vertex_list.count != asset.vertex_count:
            raise AssertionError("Pyglet VertexList count does not match source geometry")
        if asset.index_count % 3:
            raise AssertionError("FBX geometry is not triangular")
        if not all(math.isfinite(value) for value in bounds):
            raise AssertionError("FBX bounding box is not finite")
        if not math.isclose(bounds[4] - bounds[1], 1.8, abs_tol=0.0001):
            raise AssertionError(f"Unexpected normalized height: {bounds}")
        placement = (4.0, 5.0, 6.0)
        placed_bounds = asset.world_bounds(placement)
        for index in range(6):
            expected = bounds[index] + placement[index % 3]
            if not math.isclose(placed_bounds[index], expected, abs_tol=1e-6):
                raise AssertionError("FBX placement did not translate the bounding box")

        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LESS)
        glDisable(GL_CULL_FACE)
        glClearColor(0.09, 0.11, 0.14, 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        gluPerspective(55.0, 1.0, 0.05, 100.0)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        gluLookAt(2.4, 1.65, 3.2, 0.0, 0.9, 0.0, 0.0, 1.0, 0.0)

        started = time.perf_counter()
        mob.render(0.0)
        glFinish()
        frame_ms = (time.perf_counter() - started) * 1000
        errors = []
        while True:
            error = glGetError()
            if error == GL_NO_ERROR:
                break
            errors.append(error)
        if errors:
            raise AssertionError(f"FBX frame produced OpenGL errors: {errors}")

        # Pixel verification stays in memory; no screenshot/image file is made.
        glReadBuffer(GL_BACK)
        raw = glReadPixels(0, 0, 64, 64, GL_RGB, GL_UNSIGNED_BYTE)
        pixels = np.frombuffer(raw, dtype=np.uint8).reshape(64, 64, 3)
        background = np.asarray([round(255 * value) for value in (0.09, 0.11, 0.14)])
        changed = np.abs(pixels.astype(np.int16) - background).max(axis=2) > 2
        changed_pixels = int(changed.sum())
        if changed_pixels < 20:
            raise AssertionError("The FBX frame appears blank")
        if set(pyglet.app.windows) - windows_before:
            raise AssertionError("The FBX fixture created a Pyglet window")

        stats = {
            "model": str(model_path),
            "vertex_count": asset.vertex_count,
            "source_vertex_count": asset.source_vertex_count,
            "index_count": asset.index_count,
            "triangle_count": asset.triangle_count,
            "bounding_box": bounds,
            "placed_bounding_box": placed_bounds,
            "mesh_count": asset.mesh_count,
            "skipped_helper_meshes": asset.skipped_helper_meshes,
            "normalization_scale": asset.normalization_scale,
            "texture_resolution": renderer.texture_resolution,
            "changed_pixels": changed_pixels,
            "load_ms": load_ms,
            "frame_ms": frame_ms,
            "headless": pyglet.options["headless"],
            "audio": pyglet.options["audio"],
            "external_image_loads": 0,
            "pyglet_windows": 0,
        }
        print(f"FBX model: {model_path}")
        print(
            f"FBX meshes: {asset.mesh_count}; helper meshes skipped: "
            f"{asset.skipped_helper_meshes}"
        )
        print(
            f"FBX vertex count: {asset.vertex_count} "
            f"(source: {asset.source_vertex_count}); indices: {asset.index_count}; "
            f"triangles: {asset.triangle_count}"
        )
        print(f"FBX bounding box: {bounds}")
        print(f"FBX placed bounding box: {placed_bounds}")
        print(
            f"FBX normalization scale: {asset.normalization_scale:.6f}; "
            f"placeholder: {renderer.texture_resolution}x{renderer.texture_resolution}"
        )
        print(
            f"FBX headless frame: {changed_pixels} changed pixels; "
            f"load={load_ms:.2f} ms; draw+finish={frame_ms:.2f} ms"
        )
        print(
            f"Headless={stats['headless']}; audio={stats['audio']}; "
            "external image loads=0; Pyglet windows=0"
        )
        return stats
    finally:
        if renderer is not None:
            renderer.close()
        if context is not None:
            context.close()
        pyglet.image.load = original_load
        pyglet.resource.image = original_resource_image
        pyglet.resource.texture = original_resource_texture
        pyglet.options["headless"] = _ORIGINAL_HEADLESS


if __name__ == "__main__":
    run_fbx_headless_test()
    print("PASS: strict FBX headless render")
