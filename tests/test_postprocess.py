"""Phase 4 bloom, grading, FBO isolation and performance tests."""

import unittest

from rendering.visual_styles.anime_postprocess import AnimePostprocess
from tests.headless import (
    assert_no_gl_error,
    capture_back,
    create_host,
    measure_frames,
)
from tests.test_utils import compare_screenshots, verify_shader_compiled
from tests.visual_style_harness import (
    close_style_world,
    create_style_world,
    draw_style_frame,
)


class AnimePostprocessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene, cls.manager = create_style_world(
            cls.host, world=True, postprocess=True,
        )
        cls.post = cls.manager.postprocess
        cls._neutralize_post()
        cls.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(cls.scene)
        draw_style_frame(cls.scene)
        cls.phase3 = capture_back(cls.host, "phase3_anime.png")

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    @classmethod
    def _neutralize_post(cls):
        cls.post.uniforms.clear()
        cls.post.uniforms.update(AnimePostprocess.DEFAULT_UNIFORMS)
        cls.post.uniforms["u_bloom_enabled"] = False

    def setUp(self):
        self.manager.set_active("original", persist=False)
        self._neutralize_post()
        # Public resize invalidates prior targets, making each FBO-allocation
        # assertion independent of test order.
        self.manager.resize(self.scene.WIDTH, self.scene.HEIGHT)

    def test_fbo_not_created_for_original(self):
        self.assertTrue(self.post.available)
        draw_style_frame(self.scene)
        self.assertEqual(self.post.scene_fbo, 0)
        self.assertEqual(self.post._scene_texture, 0)
        self.assertEqual(self.post._half_fbos, [])
        self.assertFalse(self.post._active)
        assert_no_gl_error("original frame with post processor initialized")

    def test_bloom_off_identical_to_phase3(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.post.uniforms["u_bloom_enabled"] = True
        self.post.uniforms["u_bloom_threshold"] = 999.0
        draw_style_frame(self.scene)
        bloom_off = capture_back(self.host, "phase4_bloom_off.png")
        self.assertTrue(compare_screenshots(str(self.phase3), str(bloom_off)))
        self.assertEqual(self.post.scene_fbo, 0, "Disabled bloom allocated an FBO")
        assert_no_gl_error("bloom-off identity frame")

    def test_bloom_on_differs(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.post.uniforms.update({
            "u_bloom_enabled": True,
            "u_bloom_threshold": 1.0,
            "u_bloom_intensity": 0.5,
        })
        draw_style_frame(self.scene)
        bloom_on = capture_back(self.host, "phase4_bloom_on.png")
        self.assertFalse(compare_screenshots(str(self.phase3), str(bloom_on)))
        self.assertNotEqual(self.post.scene_fbo, 0)
        self.assertEqual(len(self.post._half_fbos), 2)
        assert_no_gl_error("bloom extract/blur/composite frame")

    def test_color_grading_warm(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.post.uniforms["u_temperature"] = 0.65
        draw_style_frame(self.scene)
        warm = capture_back(self.host, "phase4_warm.png")
        self.assertFalse(compare_screenshots(str(self.phase3), str(warm)))
        assert_no_gl_error("warm color-grading frame")

    def test_color_grading_cold(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.post.uniforms["u_temperature"] = -0.65
        draw_style_frame(self.scene)
        cold = capture_back(self.host, "phase4_cold.png")
        self.assertFalse(compare_screenshots(str(self.phase3), str(cold)))
        assert_no_gl_error("cold color-grading frame")

    def test_shader_compilation(self):
        self.assertEqual(set(self.post.programs), {"bloom_extract", "bloom_blur", "composite"})
        for name, program in self.post.programs.items():
            with self.subTest(shader=name):
                self.assertTrue(verify_shader_compiled(program))
        assert_no_gl_error("anime post shader compilation")

    def test_frame_time_acceptable(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.post.uniforms.update({
            "u_bloom_enabled": True,
            "u_bloom_threshold": 1.0,
            "u_bloom_intensity": 0.35,
        })
        draw_style_frame(self.scene, flip=True)
        metrics = measure_frames(
            lambda: draw_style_frame(self.scene, 0.0, flip=True), frames=100,
        )
        self.assertLess(metrics["average_ms"], 33.0)
        assert_no_gl_error("100 anime bloom/composite frames")


if __name__ == "__main__":
    unittest.main()
