"""Invisible-window, silent-audio procedural sky verification."""

import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image
from OpenGL.GL import GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, glClear, glClearColor

from game.world.DayNightCycle import DayNightCycle
from rendering.night_sky import NightSky
from tests.headless import assert_no_gl_error, capture_back, create_host, log, measure_frames


class NightSkyHeadlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = SimpleNamespace(
            WIDTH=160, HEIGHT=120, fov=70,
            light=SimpleNamespace(enabled=True, elapsed=0.0),
        )
        cls.sky = NightSky(cls.scene)
        cls.player = SimpleNamespace(position=[0, 65, 0], rotation=[0, 0])
        cls.cycle = DayNightCycle(time_ticks=18000)

    @classmethod
    def tearDownClass(cls):
        cls.sky.close()

    def setUp(self):
        self.scene.light.enabled = True
        self.scene.light.elapsed = 0.0
        self.sky.set_quality("LOW")
        self.sky.set_black_hole_enabled(True)

    def _draw(self):
        glClearColor(0.0, 0.0, 0.0, 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self.assertTrue(self.sky.render(self.player, self.cycle))

    @staticmethod
    def _rgb(path):
        with Image.open(path) as image:
            return np.asarray(image.convert("RGB"), dtype=np.int16)

    def test_01_compile_draw_and_every_quality_preset(self):
        self._draw()
        self.assertTrue(self.sky.program)
        self.assertTrue(self.sky.vao)
        self.assertTrue(all(location >= 0 for location in self.sky.uniforms.values()))
        for quality in self.sky.QUALITY_PRESETS:
            self.sky.set_quality(quality)
            self._draw()
        assert_no_gl_error("night sky quality presets")
        self.sky.set_quality("HIGH")
        self._draw()
        image = self._rgb(capture_back(self.host, "night_sky_high.png"))
        self.assertGreater(len(np.unique(image.reshape(-1, 3), axis=0)), 80)
        self.assertGreater(float(image[:, :, 0].max()), 200, "Accretion disk is not visible")
        log("PASS: procedural sky compile/draw and all seven quality presets")

    def test_02_black_hole_toggle_and_shader_fallback(self):
        self._draw()
        enabled = self._rgb(capture_back(self.host, "night_sky_black_hole_on.png"))
        self.sky.set_black_hole_enabled(False)
        self._draw()
        disabled = self._rgb(capture_back(self.host, "night_sky_black_hole_off.png"))
        self.assertGreater(float(np.abs(enabled - disabled).mean()), 1.0)
        self.scene.light.enabled = False
        self.assertFalse(self.sky.render(self.player, self.cycle))
        assert_no_gl_error("black-hole toggle and shader fallback")

    def test_03_low_quality_performance_100_frames(self):
        def draw_and_flip():
            self._draw()
            self.host.window.flip()

        metrics = measure_frames(draw_and_flip, frames=100, budget_ms=33.0)
        self.assertLess(metrics["average_ms"], 33.0)
        assert_no_gl_error("100 procedural sky frames")


if __name__ == "__main__":
    unittest.main()
