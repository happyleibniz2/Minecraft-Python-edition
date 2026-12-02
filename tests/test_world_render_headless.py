"""End-to-end generated-world smoke/screenshot/performance/state tests."""

import unittest

import numpy as np
from PIL import Image

from tests.headless import (
    assert_no_gl_error, capture_back, create_host, log, measure_frames,
)
from tests.world_harness import close_world, create_world, draw_world


class WorldRenderHeadlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = create_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    @staticmethod
    def _pixels(path):
        with Image.open(path) as image:
            return image.convert("RGBA").tobytes()

    @staticmethod
    def _rgb(path):
        with Image.open(path) as image:
            return np.asarray(image.convert("RGB"), dtype=np.int16)

    def test_01_generated_world_smoke_screenshot_and_shader_state(self):
        self.assertGreater(len(self.scene.cubes.cubes), 1000)
        self.assertGreater(self.scene.player.position[1], 0)
        draw_world(self.scene, 0.0, flip=False)  # first-use shader/texture warm-up
        draw_world(self.scene, 0.0, flip=False)
        reference_path = capture_back(self.host, "world_generated_shaders.png")
        reference = self._pixels(reference_path)
        image = self._rgb(reference_path)
        self.assertGreater(len(np.unique(image.reshape(-1, 3), axis=0)), 100,
                           "World frame is too flat to contain terrain")
        # Grass/tree terrain must be visible below the sky band.
        lower = image[45:, :, :]
        green = (
            (lower[:, :, 1] > lower[:, :, 0] + 4)
            & (lower[:, :, 1] > lower[:, :, 2] + 4)
        )
        self.assertGreater(int(green.sum()), 400,
                           "Generated terrain did not render below the horizon")
        assert_no_gl_error("generated world render")

        self.scene.light.set_enabled(False)
        draw_world(self.scene, 0.0, flip=False)
        unshaded_path = capture_back(self.host, "world_generated_unshaded.png")
        unshaded = self._pixels(unshaded_path)
        self.scene.light.set_enabled(True)
        draw_world(self.scene, 0.0, flip=False)
        restored = self._pixels(capture_back(self.host, "world_generated_shaders_restored.png"))
        self.assertEqual(reference, restored,
                         "World output changed after shader round-trip")

        shaded_rgb = self._rgb(reference_path).astype(np.int32)
        unshaded_rgb = self._rgb(unshaded_path).astype(np.int32)
        difference = np.abs(shaded_rgb - unshaded_rgb)
        self.assertGreater(float(difference.mean()), 2.0,
                           "Disabling the lighting shader barely changed the world")
        self.assertNotEqual(reference, unshaded)
        log(
            "PASS: generated world render; "
            f"cubes={len(self.scene.cubes.cubes)}; "
            f"spawn={self.scene.player.position}; "
            f"shader_mean_delta={float(difference.mean()):.3f}"
        )

    def test_02_generated_world_performance_100_frames(self):
        metrics = measure_frames(lambda: draw_world(self.scene, 1 / 60))
        self.assertLess(metrics["average_ms"], 33.0)
        draw_world(self.scene, 1 / 60, flip=False)
        capture_back(self.host, "world_performance_final.png")
        assert_no_gl_error("100 generated world frames")


if __name__ == "__main__":
    unittest.main()
