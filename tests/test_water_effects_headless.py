"""Real-water rendering, splash mechanics, and silent headless benchmarks."""

import unittest

import numpy as np
from PIL import Image

from game.blocks.Cube import Cube
from game.blocks.Water import FluidState
from tests.headless import assert_no_gl_error, capture_back, create_host, log, measure_frames
from tests.test_gameplay_mechanics import make_player
from tests.world_harness import close_world, create_world, draw_world


class WaterEffectsHeadlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = create_world(cls.host)
        scene = cls.scene
        center_x = round(scene.player.position[0])
        center_z = round(scene.player.position[2])
        ground = round(scene.player.position[1] - scene.player.FEET_OFFSET - 0.5)
        pool_y = ground + 4
        for x in range(center_x - 4, center_x + 5):
            for z in range(center_z - 4, center_z + 7):
                scene.cubes.add((x, pool_y - 1, z), "stone")
        for x in range(center_x - 2, center_x + 3):
            for z in range(center_z - 2, center_z + 3):
                scene.cubes.add((x, pool_y, z), "water", fluid_source=True)
        scene.player.position = [
            center_x, pool_y - 0.5 + scene.player.FEET_OFFSET, center_z + 5,
        ]
        scene.player.lastPlayerPosOnGround = list(scene.player.position)
        scene.player.rotation = [35, 0]
        # Keep the verification image focused on water rather than the HUD/hand.
        scene.player.renderHeldItem = lambda: None
        scene.player.inventory.draw = lambda: None
        scene.gui.update = lambda: None
        for chunk in list(scene.cubes.render_chunks.values()):
            if chunk.dirty:
                chunk.rebuild()

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    def setUp(self):
        self.scene.dayNight.set_time(1000)
        self.scene.light.elapsed = 0.0
        self.scene.cubes.set_water_visuals(style="REALISTIC", quality="LOW")

    def _draw(self):
        draw_world(self.scene, 0.0, flip=False)

    @staticmethod
    def _rgb(path):
        with Image.open(path) as image:
            return np.asarray(image.convert("RGB"), dtype=np.int16)

    def test_01_three_styles_and_reflection_capture(self):
        self.scene.cubes.set_water_visuals(style="MINECRAFT", quality="POTATO")
        self._draw()
        minecraft = self._rgb(capture_back(self.host, "water_minecraft.png"))
        self.scene.cubes.set_water_visuals(style="REALISTIC", quality="HIGH")
        self._draw()
        realistic = self._rgb(capture_back(self.host, "water_realistic.png"))
        renderer = self.scene.cubes.water_renderer
        self.assertTrue(renderer.reflection_texture)
        self.assertEqual(renderer.reflection_size, (160, 120))
        self.scene.cubes.set_water_visuals(style="ANIME", quality="HIGH")
        self._draw()
        anime = self._rgb(capture_back(self.host, "water_anime.png"))
        self.assertGreater(float(np.abs(realistic - minecraft).mean()), 0.05)
        self.assertGreater(float(np.abs(anime - realistic).mean()), 0.05)
        assert_no_gl_error("three water visual styles and reflection capture")
        log("PASS: Minecraft/Realistic/Anime water and screen-space reflections")

    def test_02_all_quality_levels_and_continuous_waves(self):
        for quality in self.scene.cubes.water_renderer.QUALITY_PRESETS:
            self.scene.cubes.set_water_visuals(style="REALISTIC", quality=quality)
            self._draw()
        self.scene.cubes.set_water_visuals(style="REALISTIC", quality="HIGH")
        self._draw()
        first = self._rgb(capture_back(self.host, "water_waves_t0.png"))
        self.scene.light.elapsed = 0.75
        self._draw()
        second = self._rgb(capture_back(self.host, "water_waves_t1.png"))
        self.assertGreater(float(np.abs(first - second).mean()), 0.01)
        assert_no_gl_error("all water qualities and animated waves")

    def test_03_water_entry_spawns_one_bounded_splash(self):
        player = make_player()
        splashes = []
        player.gl.particles.add_splash = lambda *args, **kwargs: splashes.append((args, kwargs)) or 12
        water_pos = (0, 64, 0)
        player.gl.cubes.cubes[water_pos] = Cube("water", water_pos, (None,) * 6, "blend")
        player.gl.cubes.fluids[water_pos] = FluidState(0, True, False)
        player.move(1 / 60, 0, -0.1, 0)
        self.assertEqual(len(splashes), 1)
        player.move(1 / 60, 0, -0.1, 0)
        self.assertEqual(len(splashes), 1)
        self.assertGreater(splashes[0][0][2], 0.0)

    def test_04_realistic_low_performance_50_frames(self):
        self.scene.cubes.set_water_visuals(style="REALISTIC", quality="LOW")
        metrics = measure_frames(
            lambda: draw_world(self.scene, 1 / 60, flip=False), frames=50, budget_ms=33.0,
        )
        self.assertLess(metrics["average_ms"], 33.0)
        assert_no_gl_error("50 reflective water world frames")


if __name__ == "__main__":
    unittest.main()
