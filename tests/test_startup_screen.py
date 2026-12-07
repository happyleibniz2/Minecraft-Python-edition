"""Strict headless tests for the startup/mod-loading progress screen."""

import unittest
from types import SimpleNamespace

from game.GUI.startup import StartupProgress, StartupScreen


class _Renderer:
    def __init__(self):
        self.rectangles = []
        self.labels = []

    def rect(self, x, y, width, height, **kwargs):
        self.rectangles.append((x, y, width, height, kwargs))

    def text(self, text, *_args, **_kwargs):
        self.labels.append(str(text))

    def image(self, *_args, **_kwargs):
        raise AssertionError("The procedural test must not need image assets")


class StartupScreenTests(unittest.TestCase):
    def make_screen(self):
        renderer = _Renderer()
        scene = SimpleNamespace(WIDTH=854, HEIGHT=480)
        scene.gui = SimpleNamespace(renderer=renderer)
        progress = StartupProgress()
        return StartupScreen(scene, progress), progress, renderer

    def test_progress_is_monotonic_and_clamped(self):
        progress = StartupProgress()
        progress.update(0.4, "Loading mods", "example", "pre_init: example")
        progress.update(0.2, detail="must not rewind")
        self.assertEqual(progress.fraction, 0.4)
        self.assertEqual(progress.detail, "must not rewind")
        self.assertEqual(progress.activity[-1], "pre_init: example")
        progress.update(4.0)
        self.assertEqual(progress.fraction, 1.0)

    def test_logo_section_contains_progress_and_mod_activity(self):
        screen, progress, renderer = self.make_screen()
        progress.update(0.5, "Loading mods", "init: sparrow", "1/2: sparrow")
        screen.draw()
        self.assertIn("Loading mods", renderer.labels)
        self.assertIn("init: sparrow", renderer.labels)
        self.assertIn("50%", renderer.labels)
        self.assertIn("1/2: sparrow", renderer.labels)
        progress_bars = [rect for rect in renderer.rectangles
                         if rect[4].get("layer") == 12]
        self.assertEqual(len(progress_bars), 1)
        self.assertGreater(progress_bars[0][2], 0)


if __name__ == "__main__":
    unittest.main()
