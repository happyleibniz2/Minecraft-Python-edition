"""Phase 1 smoke tests for an invisible, silent pyglet 2.x test window."""

import ctypes
import re
import unittest

import pyglet

pyglet.options["shadow_window"] = False

from pyglet.gl import GL_COLOR_BUFFER_BIT, GL_VERSION, glClear, glClearColor, glGetString

from tests import headless
from tests.test_utils import (
    capture_screenshot,
    create_hidden_window,
    measure_frame_time,
    restore_context,
)


class HeadlessSmokeTests(unittest.TestCase):
    """Use unittest so pytest and tests/run_all.py discover identical tests."""

    @classmethod
    def setUpClass(cls):
        cls.previous_context = getattr(pyglet.gl, "current_context", None)
        cls.window = create_hidden_window(160, 120)

    @classmethod
    def tearDownClass(cls):
        cls.window.close()
        restore_context(cls.previous_context)

    def _draw_frame(self):
        self.window.switch_to()
        glClearColor(0.08, 0.12, 0.20, 1.0)
        glClear(GL_COLOR_BUFFER_BIT)
        self.window.flip()

    def test_hidden_window_creation(self):
        self.assertFalse(self.window.visible, "Headless test window became visible")
        raw_version = ctypes.cast(glGetString(GL_VERSION), ctypes.c_char_p).value
        match = re.match(rb"(\d+)\.(\d+)", raw_version or b"")
        self.assertIsNotNone(match, f"Unrecognized GL version: {raw_version!r}")
        version = tuple(int(value) for value in match.groups())
        self.assertGreaterEqual(version, (3, 3))
        headless.log(
            f"Smoke window: hidden={not self.window.visible}; "
            f"requested=3.3; actual={raw_version.decode(errors='replace')}"
        )

    def test_ten_frame_render_loop_and_screenshot(self):
        for _ in range(10):
            self._draw_frame()
        destination = headless.OUTPUT / "smoke_test.png"
        capture_screenshot(self.window, str(destination))
        self.assertTrue(destination.is_file())
        self.assertGreater(destination.stat().st_size, 0)
        headless.log("PASS: hidden window rendered 10 frames and captured smoke_test.png")

    def test_frame_time_100_frames_under_budget(self):
        average_ms = measure_frame_time(self.window, n_frames=100)
        self.assertLess(average_ms, 33.0)


if __name__ == "__main__":
    unittest.main()
