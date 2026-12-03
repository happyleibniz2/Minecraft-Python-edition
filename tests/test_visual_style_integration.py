"""Final visual-style lifecycle, all-layers switching and resize regressions."""

import gc
import unittest

from tests.headless import assert_no_gl_error, capture_back, create_host
from tests.test_utils import compare_screenshots
from tests.visual_style_harness import (
    close_style_world,
    create_style_world,
    draw_style_frame,
)
from tests.world_harness import create_world, draw_world


class OriginalLazyIntegrationTests(unittest.TestCase):
    """The runtime default must not allocate or initialize anime resources."""

    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = create_world(cls.host)
        draw_world(cls.scene, 0.0, flip=False)
        gc.collect()
        draw_world(cls.scene, 0.0, flip=False)
        cls.original = capture_back(cls.host, "integration_original.png")
        cls.scene, cls.manager = create_style_world(cls.host, scene=cls.scene)
        draw_style_frame(cls.scene)
        cls.after_manager = capture_back(cls.host, "integration_original_after_manager.png")

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def test_original_is_pixel_identical_and_resource_free(self):
        self.assertTrue(compare_screenshots(
            str(self.original), str(self.after_manager)
        ))
        self.assertIsNone(self.manager.world_renderer)
        self.assertIsNone(self.manager.postprocess)
        self.assertIsNone(self.manager.anime_hud)
        assert_no_gl_error("lazy original style manager")


class VisualStyleIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene, cls.manager = create_style_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def test_full_style_round_trip(self):
        self.manager.set_active("original", persist=False)
        draw_style_frame(self.scene)
        draw_style_frame(self.scene)
        before = capture_back(self.host, "integration_original_before_switch.png")

        self.manager.set_active("anime_illustration", persist=False)
        self.manager.initialize_anime()
        draw_style_frame(self.scene)
        anime = capture_back(self.host, "integration_anime.png")
        self.assertFalse(compare_screenshots(str(before), str(anime)))

        self.manager.set_active("original", persist=False)
        draw_style_frame(self.scene)
        restored = capture_back(self.host, "integration_original_restored.png")
        self.assertTrue(compare_screenshots(str(before), str(restored)))
        self.assertEqual(self.manager.anime_hud._quads, [])
        assert_no_gl_error("full anime/original round trip")


class AnimeResizeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene, cls.manager = create_style_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def test_fbo_resize(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.manager.initialize_anime()
        self.manager.postprocess.uniforms["u_bloom_enabled"] = True
        draw_style_frame(self.scene)
        self.assertNotEqual(self.manager.postprocess.scene_fbo, 0)
        try:
            self.host.set_size(120, 90)
            self.scene.resizeCGL(120, 90)
            self.manager.resize(120, 90)
            self.assertEqual(self.manager.postprocess.scene_fbo, 0)
            draw_style_frame(self.scene)
            capture_back(self.host, "integration_anime_resized.png")
            self.assertEqual(self.manager.postprocess.size, (120, 90))
            self.assertNotEqual(self.manager.postprocess.scene_fbo, 0)
            assert_no_gl_error("anime FBO resize")
        finally:
            self.host.set_size(160, 120)
            self.scene.resizeCGL(160, 120)
            self.manager.resize(160, 120)
            self.manager.set_active("original", persist=False)


if __name__ == "__main__":
    unittest.main()
