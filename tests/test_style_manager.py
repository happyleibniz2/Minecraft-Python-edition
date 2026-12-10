"""Phase 2 dispatch, persistence, regression and performance tests."""

import json
import statistics
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import settings
from rendering.visual_styles import VisualStyleManager
from tests.headless import capture_back, create_host, log
from tests.test_utils import compare_screenshots
from tests.visual_style_harness import (
    close_style_world,
    create_style_world,
    draw_style_frame,
)


class VisualStyleManagerTests(unittest.TestCase):
    """Both names intentionally use the uninitialized original passthrough."""

    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene, cls.manager = create_style_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def setUp(self):
        self.manager.set_active("original", persist=False)

    def test_default_style_is_original(self):
        self.assertEqual(settings.validate_visual_style(None), "original")
        with patch.object(settings, "VISUAL_STYLE", "original"):
            manager = VisualStyleManager(self.scene, self.host)
        self.assertEqual(manager.get_active(), "original")
        self.assertIsNone(manager.world_renderer)
        self.assertIsNone(manager.postprocess)
        self.assertIsNone(manager.anime_hud)

    def test_switch_to_anime_does_not_crash(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.assertEqual(self.manager.get_active(), "anime_illustration")
        draw_style_frame(self.scene)
        self.assertIs(self.manager.get_shader("world"), self.scene.light.shader)

    def test_switch_back_to_original_does_not_crash(self):
        self.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(self.scene)
        self.manager.set_active("original", persist=False)
        draw_style_frame(self.scene)
        self.assertEqual(self.manager.get_active(), "original")

    def test_screenshots_identical(self):
        self.manager.set_active("original", persist=False)
        # Prime first-use Pyglet batch/texture state before taking a reference.
        # Without this warm-up, the first frame differs slightly even when the
        # same original style is drawn twice.
        draw_style_frame(self.scene)
        draw_style_frame(self.scene)
        original = capture_back(self.host, "phase2_original.png")
        self.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(self.scene)
        anime = capture_back(self.host, "phase2_anime.png")
        self.assertTrue(
            compare_screenshots(str(original), str(anime)),
            "Uninitialized Phase 2 dispatch changed the original frame",
        )

    def test_frame_time_unchanged(self):
        original_samples = []
        anime_samples = []
        samples = {"original": original_samples, "anime_illustration": anime_samples}

        # Interleave AB/BA pairs so warm-up and machine-load trends affect both
        # names equally. Style selection itself is outside the timed region.
        for index in range(320):
            styles = ("original", "anime_illustration")
            if index % 2:
                styles = tuple(reversed(styles))
            for style in styles:
                self.manager.set_active(style, persist=False)
                started = time.perf_counter()
                draw_style_frame(self.scene, flip=True)
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                if index >= 20:  # 300 measured frames per style after warm-up
                    samples[style].append(elapsed_ms)

        original_ms = statistics.median(original_samples)
        anime_ms = statistics.median(anime_samples)
        original_mean = statistics.mean(original_samples)
        anime_mean = statistics.mean(anime_samples)
        log(
            "Phase 2 passthrough performance (300 interleaved frames/style): "
            f"original median/mean={original_ms:.3f}/{original_mean:.3f} ms; "
            f"anime median/mean={anime_ms:.3f}/{anime_mean:.3f} ms"
        )
        self.assertLess(original_mean, 33.0)
        self.assertLess(anime_mean, 33.0)
        # Compare total-cost means for the 5% regression budget.  Millisecond
        # quantization can move the two medians by a whole frame even when the
        # means differ by only 1--2%, especially on the shared WGL path.
        self.assertLessEqual(
            abs(anime_mean - original_mean) / max(original_mean, 0.001),
            0.05,
            f"Passthrough mean timing changed by more than 5%: "
            f"{original_mean} vs {anime_mean} ms",
        )

    def test_settings_validation_and_persistence(self):
        with self.assertLogs(level="WARNING"):
            self.assertEqual(settings.validate_visual_style("not-a-style"), "original")
        self.assertEqual(settings.validate_visual_style("anime_illustration"), "anime_illustration")
        previous_file = settings.OPTIONS_FILE
        previous_style = settings.VISUAL_STYLE
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings.OPTIONS_FILE = str(Path(directory) / "options.json")
                settings.set_visual_style("anime_illustration")
                with open(settings.OPTIONS_FILE, encoding="utf-8") as handle:
                    saved = json.load(handle)
                self.assertEqual(saved["visual_style"], "anime_illustration")
                self.assertIn("anime_bloom", saved)
        finally:
            settings.OPTIONS_FILE = previous_file
            settings.VISUAL_STYLE = previous_style

if __name__ == "__main__":
    unittest.main()
