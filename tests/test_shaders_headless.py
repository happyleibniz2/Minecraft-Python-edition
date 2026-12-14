"""Compile, link, render, and performance verification for real game shaders."""

import unittest
from types import SimpleNamespace

import numpy as np
import pyglet
pyglet.options["shadow_window"] = False
from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_CURRENT_PROGRAM, GL_DEPTH_BUFFER_BIT,
    GL_LINEAR, GL_MODELVIEW, GL_NEAREST, GL_PROJECTION, GL_QUADS,
    GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_TEXTURE_MIN_FILTER,
    GL_TEXTURE0, glActiveTexture, glBindTexture, glClear, glClearColor,
    glFinish, glGetIntegerv, glIsProgram, glLoadIdentity, glMatrixMode,
    glTexParameteri, glUseProgram, glViewport,
)
from OpenGL.raw.GLU import gluOrtho2D
from PIL import Image

import settings
from game.graphics import FixedFunctionVertexList
from game.Lighting.Light import Light
from game.world.Clouds import Clouds
from tests.headless import assert_no_gl_error, capture, create_host, log, measure_frames


class ShaderHeadlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.old_quality = settings.SHADOW_QUALITY
        settings.SHADOW_QUALITY = "LOW"

    @classmethod
    def tearDownClass(cls):
        settings.SHADOW_QUALITY = cls.old_quality

    def setUp(self):
        self.scene = SimpleNamespace(WIDTH=160, HEIGHT=120, fov=70, host=self.host)
        self.light = Light(self.scene)
        self.scene.light = self.light
        self.assertTrue(self.light.initialize(), "Lighting shader did not compile/link")

    def tearDown(self):
        vertices = getattr(self, "_lighting_vertices", None)
        if vertices is not None:
            vertices.delete()
        self.light.close()
        glUseProgram(0)

    def _lighting_fixture(self):
        if getattr(self, "_lighting_vertices", None) is not None:
            return
        colors = (
            (255, 32, 32), (32, 255, 32), (32, 32, 255), (255, 255, 32),
            (32, 255, 255), (255, 32, 255), (255, 255, 255), (16, 16, 16),
            (255, 128, 16), (160, 32, 255), (128, 255, 32), (16, 160, 160),
            (128, 128, 128), (128, 64, 32), (255, 160, 192), (16, 32, 96),
        )
        data = b"".join(bytes((*rgb, 255)) for rgb in colors)
        image = pyglet.image.ImageData(4, 4, "RGBA", data)
        self._lighting_texture = image.get_texture()
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, self._lighting_texture.id)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        self._lighting_vertices = FixedFunctionVertexList(
            8,
            ("v3f", (
                0, 0, 0, 2, 0, 0, 2, 3, 0, 0, 3, 0,
                2, 0, 0, 4, 0, 0, 4, 3, 0, 2, 3, 0,
            )),
            ("c4f", (
                1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1,
                0.55, 0.70, 1.0, 1, 0.55, 0.70, 1.0, 1,
                0.55, 0.70, 1.0, 1, 0.55, 0.70, 1.0, 1,
            )),
            ("t3f", (
                0, 0, 0.0, 2, 0, 1.0, 2, 1, 0.8, 0, 1, 0.25,
                0, 0, 0.0, 2, 0, 0.9, 2, 1, 1.0, 0, 1, 0.15,
            )),
        )
        self.light.set_environment((0.04, 0.06, 0.10), 1000.0, 2000.0)
        self.light.set_clouds((0.0, 0.0), 0.55)

    def _draw_lighting(self, vertices=None):
        self._lighting_fixture()
        glViewport(0, 0, 160, 120)
        glClearColor(0.04, 0.06, 0.10, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        gluOrtho2D(0, 4, 0, 3)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, self._lighting_texture.id)
        self.assertTrue(self.light.begin_render())
        (vertices or self._lighting_vertices).draw(GL_QUADS)
        self.light.end_render()
        self.host.window.flip()

    @staticmethod
    def _pixels(path):
        with Image.open(path) as image:
            return image.convert("RGBA").tobytes()

    def test_01_lighting_compile_link_screenshot_and_regression(self):
        self.assertTrue(glIsProgram(self.light.shader))
        for uniform in (
            self.light.sky_uniform, self.light.texture_uniform,
            self.light.inverse_view_uniform, self.light.shadow_matrix_uniform,
            self.light.cloud_offset_uniform, self.light.dynamic_lighting_uniform,
        ):
            self.assertGreaterEqual(uniform, 0)
        self.assertGreaterEqual(self.light.sway_attribute_location, 0)

        self.light.set_sky_brightness(1.0)
        self._draw_lighting()  # first-use texture/VBO warm-up
        self._draw_lighting()
        reference_path = capture(self.host, "shader_lighting.png")
        reference = self._pixels(reference_path)
        with Image.open(reference_path) as image:
            rendered = image.convert("RGB")
            rendered_array = np.asarray(rendered)
            colors = len(np.unique(rendered_array.reshape(-1, 3), axis=0))
            center_left = rendered.getpixel((40, 60))
            center_right = rendered.getpixel((120, 60))
        self.assertGreater(colors, 12, "Lighting frame has no texture/torch variation")
        self.assertNotEqual(center_left, center_right,
                            "Vertex tint/torch light did not vary across the frame")
        assert_no_gl_error("lighting shader draw")

        self.light.set_sky_brightness(0.15)
        self._draw_lighting()
        dark_path = capture(self.host, "shader_lighting_night.png")
        with Image.open(dark_path) as image:
            dark_mean = int(np.asarray(image.convert("RGB"), dtype=np.int64).sum())
        with Image.open(reference_path) as image:
            day_mean = int(np.asarray(image.convert("RGB"), dtype=np.int64).sum())
        self.assertLess(dark_mean, day_mean * 0.55,
                        "skyLight uniform did not darken the lighting output")

        self.light.set_sky_brightness(1.0)
        self.light.set_enabled(False)
        self.assertEqual(glGetIntegerv(GL_CURRENT_PROGRAM), 0)
        self.light.set_enabled(True)
        self._draw_lighting()
        restored = self._pixels(capture(self.host, "shader_lighting_restored.png"))
        self.assertEqual(reference, restored, "Lighting output changed after shader toggle")
        self.assertEqual(glGetIntegerv(GL_CURRENT_PROGRAM), 0)
        log("PASS: lighting compile/link/lighting/screenshot/toggle/regression")

    def test_02_cloud_shader_compile_and_quality_state(self):
        clouds = Clouds(self.scene)
        try:
            self.assertTrue(glIsProgram(clouds.volume_shader))
            self.assertTrue(clouds.volume_vao)
            self.assertTrue(clouds.volume_vbo)
            self.assertTrue(clouds.volume_uniforms)
            self.assertTrue(all(location >= 0 for location in clouds.volume_uniforms.values()))
            player = SimpleNamespace(position=[0, 64, 0], rotation=[-35, 0])
            cycle = SimpleNamespace(
                sky_brightness=1.0, horizon_color=(0.5, 0.7, 1.0),
                zenith_color=(0.2, 0.4, 0.8), light_direction=(0.2, 0.9, 0.1),
            )
            for quality, level in Clouds.QUALITY_LEVELS.items():
                clouds.set_quality(quality)
                self.assertEqual(clouds.volume_quality, level)
            clouds.set_quality("LOW")
            glClearColor(0.2, 0.4, 0.8, 1)
            glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
            clouds.render(player, cycle)
            self.host.window.flip()
            capture(self.host, "shader_clouds_low.png")
            assert_no_gl_error("volumetric cloud draw")
            self.assertEqual(glGetIntegerv(GL_CURRENT_PROGRAM), 0)
        finally:
            clouds.close()
        log("PASS: cloud shader compile/link/draw and all quality states")

    def test_03_lighting_performance_100_frames(self):
        metrics = measure_frames(self._draw_lighting)
        self.assertLess(metrics["average_ms"], 33.0)
        capture(self.host, "shader_performance_final.png")
        assert_no_gl_error("100 lighting frames")

    def test_04_cave_light_ignores_sun_and_cloud_shadows(self):
        self._lighting_fixture()
        source = self._lighting_vertices
        texcoords = source._texcoord.reshape(source.count, 3)
        cave_texcoords = np.column_stack(
            (texcoords, np.zeros(source.count, dtype=np.float32))
        )
        cave = FixedFunctionVertexList(
            source.count,
            ("v3f", source._position),
            ("c4f", source._color),
            ("t4f", cave_texcoords.ravel()),
        )
        try:
            self.light.set_sky_brightness(1.0)
            self.light.shadow_ready = False
            self.light.set_clouds((0.0, 0.0), 0.0)
            self._draw_lighting(cave)  # warm up the cave VBOs
            clear = self._pixels(capture(self.host, "shader_cave_clear.png"))

            # Force maximum cloud density. With zero voxel skylight this must
            # not alter either ambient cave light or the fixture's torchlight.
            self.light.set_clouds((0.0, 0.0), 1000.0)
            self._draw_lighting(cave)
            covered = self._pixels(capture(self.host, "shader_cave_clouded.png"))
            self.assertEqual(clear, covered)
            assert_no_gl_error("cave cloud-shadow regression")
        finally:
            cave.delete()
            self.light.set_clouds((0.0, 0.0), 0.55)

    def test_05_low_cloud_performance_at_game_resolution(self):
        """LOW must remain viable at the real window size on the GPU fence."""
        self.host = create_host(854, 480)
        self.scene.WIDTH, self.scene.HEIGHT = self.host.size
        clouds = Clouds(self.scene)
        player = SimpleNamespace(position=[0, 64, 0], rotation=[-35, 0])
        cycle = SimpleNamespace(
            sky_brightness=1.0, horizon_color=(0.5, 0.7, 1.0),
            zenith_color=(0.2, 0.4, 0.8), light_direction=(0.2, 0.9, 0.1),
        )

        def draw_clouds():
            glViewport(0, 0, 854, 480)
            glClearColor(0.2, 0.4, 0.8, 1)
            glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
            clouds.render(player, cycle)
            self.host.window.flip()

        try:
            clouds.set_quality("LOW")
            for _ in range(5):
                draw_clouds()
                glFinish()
            metrics = measure_frames(
                draw_clouds, frames=30, budget_ms=33.0, synchronize_gpu=True,
            )
            self.assertLess(metrics["average_ms"], 33.0)
            assert_no_gl_error("LOW clouds at 854x480 with GPU synchronization")
            log(
                "PASS: LOW cloud GPU-fenced performance at 854x480; "
                f"average={metrics['average_ms']:.3f} ms"
            )
        finally:
            clouds.close()
            self.host = create_host(160, 120)
            self.scene.WIDTH, self.scene.HEIGHT = self.host.size
            glViewport(0, 0, 160, 120)


if __name__ == "__main__":
    unittest.main()
