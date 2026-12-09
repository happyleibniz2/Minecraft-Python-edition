"""Zero-window validation, persistence, and splash-physics tests."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import settings
from game.pooling import WorldParticlePool


class VisualEffectsSettingsTests(unittest.TestCase):
    def test_quality_and_style_validation(self):
        for quality in settings.VISUAL_QUALITY_LEVELS:
            self.assertEqual(settings.validate_visual_quality(quality.lower()), quality)
        self.assertEqual(settings.validate_visual_quality("invalid"), "HIGH")
        for style in settings.WATER_VISUAL_STYLES:
            self.assertEqual(settings.validate_water_visual_style(style.lower()), style)
        self.assertEqual(settings.validate_water_visual_style("invalid"), "REALISTIC")

    def test_new_options_persist_together(self):
        previous_file = settings.OPTIONS_FILE
        previous = (
            settings.SKY_QUALITY, settings.BLACK_HOLE_ENABLED,
            settings.WATER_VISUAL_STYLE, settings.WATER_QUALITY,
        )
        try:
            with tempfile.TemporaryDirectory(dir="test_output") as directory:
                settings.OPTIONS_FILE = str(Path(directory) / "options.json")
                settings.set_sky_quality("MAX")
                settings.set_black_hole_enabled(False)
                settings.set_water_visual_style("ANIME")
                settings.set_water_quality("POTATO")
                saved = json.loads(Path(settings.OPTIONS_FILE).read_text(encoding="utf-8"))
                self.assertEqual(saved["sky_quality"], "MAX")
                self.assertFalse(saved["black_hole_enabled"])
                self.assertEqual(saved["water_visual_style"], "ANIME")
                self.assertEqual(saved["water_quality"], "POTATO")
                self.assertIn("visual_style", saved)
        finally:
            settings.OPTIONS_FILE = previous_file
            (settings.SKY_QUALITY, settings.BLACK_HOLE_ENABLED,
             settings.WATER_VISUAL_STYLE, settings.WATER_QUALITY) = previous


class SplashPoolTests(unittest.TestCase):
    def test_splash_uses_ballistic_velocity_and_fixed_storage(self):
        pool = WorldParticlePool(capacity=2)
        cube = SimpleNamespace()
        self.assertNotEqual(pool.spawn(
            [0, 0, 0], cube, 0.8, [1.0, 3.0, 0.0], "splash",
            vertical_speed=0.0, acceleration=0.0,
        ), -1)
        pool.update(0.1)
        particle = next(pool.active())
        self.assertAlmostEqual(particle.position[0], 0.1)
        self.assertAlmostEqual(particle.position[1], 0.202)
        self.assertLess(particle.velocity[1], 3.0)
        self.assertEqual(pool.spawn(
            [0, 0, 0], cube, 0.1, [0, 0, 0], "splash"
        ), 1)
        self.assertEqual(pool.spawn(
            [0, 0, 0], cube, 0.1, [0, 0, 0], "splash"
        ), -1)


if __name__ == "__main__":
    unittest.main()
