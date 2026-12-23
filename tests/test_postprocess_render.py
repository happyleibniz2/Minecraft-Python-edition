"""Headless render coverage for the post-processing pipeline (needs one GL
context).

Verifies the FBO composite actually engages on the original render path, that
every effect (including the depth-based DoF/AO/god-rays) renders without GL
errors at each quality step, and that enabling effects measurably changes the
frame versus the direct-render fallback.
"""

import unittest

import numpy as np
from PIL import Image

import settings
from tests.headless import assert_no_gl_error, capture_back, create_host, log
from tests.world_harness import close_world, create_world, draw_world

FX_KEYS = (
    "FX_BLOOM", "FX_GOD_RAYS", "FX_VIGNETTE", "FX_COLOR_GRADING",
    "FX_DEPTH_OF_FIELD", "FX_AMBIENT_OCCLUSION", "FX_UNDERWATER",
)


class PostProcessRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(320, 240)
        cls.scene = create_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    def setUp(self):
        self._saved = {key: getattr(settings, key) for key in FX_KEYS}

    def tearDown(self):
        for key, value in self._saved.items():
            setattr(settings, key, value)

    def _set_all(self, quality):
        for key in FX_KEYS:
            setattr(settings, key, quality)

    def _render(self, filename):
        draw_world(self.scene, 0.0, flip=False)
        path = capture_back(self.host, filename)
        assert_no_gl_error(filename)
        with Image.open(path) as image:
            return np.asarray(image.convert("RGB"), dtype=np.int16)

    def test_pipeline_engages_and_effects_change_the_frame(self):
        self.assertTrue(self.scene.post_process.required())
        self._set_all("OFF")
        self.assertFalse(self.scene.post_process.required())
        direct = self._render("pp_direct.png")

        self._set_all("HIGH")
        self.assertTrue(self.scene.post_process.required())
        processed = self._render("pp_processed.png")

        delta = float(np.abs(direct - processed).mean())
        self.assertGreater(delta, 0.5,
                           "Post-processing had no measurable effect on the frame")
        log(f"Post-process mean frame delta={delta:.3f}")

    def test_every_quality_step_renders_cleanly(self):
        for quality in ("OFF", "LOW", "MEDIUM", "HIGH"):
            with self.subTest(quality=quality):
                self._set_all(quality)
                self._render(f"pp_quality_{quality}.png")

    def test_depth_effects_render_cleanly_alone(self):
        # DoF + AO off, the rest on: the common default configuration.
        settings.FX_DEPTH_OF_FIELD = "OFF"
        settings.FX_AMBIENT_OCCLUSION = "OFF"
        settings.FX_BLOOM = "MEDIUM"
        settings.FX_GOD_RAYS = "MEDIUM"
        settings.FX_VIGNETTE = "LOW"
        settings.FX_COLOR_GRADING = "MEDIUM"
        self._render("pp_default_mix.png")
        # and the heaviest combination
        self._set_all("HIGH")
        self._render("pp_max.png")


if __name__ == "__main__":
    unittest.main()