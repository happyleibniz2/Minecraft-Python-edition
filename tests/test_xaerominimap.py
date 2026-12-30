"""Headless tests for the native Xaero's Minimap adaptation.

Covers the pure minimap logic (block colour table, column sampling, corner
placement, colour conversion), the ``render_hud`` wiring against a fake scene,
and a ModManager integration test proving the mod loads and registers its
configuration options.
"""

import importlib.util
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "xaerominimap", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_minimap_module():
    spec = importlib.util.spec_from_file_location("xaero_minimap_under_test",
                                                  MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecordingRenderer:
    def __init__(self):
        self.rects = []
        self.texts = []
        self.circles = []

    def rect(self, x, y, width, height, color=None, layer=10):
        self.rects.append((x, y, width, height, color, layer))

    def text(self, text, x, y, **kwargs):
        self.texts.append(str(text))

    def circle(self, x, y, radius, color, layer=80, segments=8):
        self.circles.append((x, y, radius, color, layer))

    def image(self, *_args, **_kwargs):
        raise AssertionError("The minimap must not draw images")


class FakePlayer:
    def __init__(self, position=(0.5, 64.0, 0.5), facing=(0.0, 0.0, -1.0)):
        self.position = list(position)
        self._facing = facing

    def get_sight_vector(self):
        return self._facing


def make_scene(module, cubes=None, sky_heights=None, player=None,
               width=800, height=600):
    renderer = RecordingRenderer()
    scene = SimpleNamespace(WIDTH=width, HEIGHT=height,
                            gui=SimpleNamespace(renderer=renderer))
    scene.player = player if player is not None else FakePlayer()
    scene.cubes = SimpleNamespace(
        cubes=cubes if cubes is not None else {},
        sky_heights=sky_heights if sky_heights is not None else {})
    return scene, renderer


class MinimapLogicTests(unittest.TestCase):
    def setUp(self):
        self.module = load_minimap_module()

    def tearDown(self):
        assert_headless(self)

    def test_block_color_known_and_fallback(self):
        self.assertEqual(self.module.block_color("grass"), (0.42, 0.66, 0.30))
        self.assertEqual(self.module.block_color("diamond_ore"),
                         (0.40, 0.83, 0.81))
        self.assertEqual(self.module.block_color("not_a_block"),
                         self.module.DEFAULT_COLOR)

    def test_sample_minimap_picks_topmost_block_per_column(self):
        cubes = {
            (0, 64, 0): SimpleNamespace(name="grass"),
            (0, 62, 0): SimpleNamespace(name="stone"),   # below the height
            (1, 63, 0): SimpleNamespace(name="water"),
        }
        sky = {(0, 0): 64, (1, 0): 63}
        cells = self.module.sample_minimap(cubes, sky, 0.5, 0.5, 2)
        by_offset = {(dx, dz): color for dx, dz, color in cells}
        # Column (0,0) resolves to its topmost (grass) block, not the stone.
        self.assertEqual(by_offset[(0, 0)], self.module.block_color("grass"))
        self.assertEqual(by_offset[(1, 0)], self.module.block_color("water"))

    def test_sample_minimap_skips_empty_columns(self):
        cubes = {(0, 64, 0): SimpleNamespace(name="grass")}
        sky = {(0, 0): 64, (5, 5): 64}   # (5,5) has no cube at its height
        cells = self.module.sample_minimap(cubes, sky, 0.5, 0.5, 8)
        self.assertEqual(len(cells), 1)

    def test_sample_minimap_radius_bounds(self):
        cubes = {(x, 64, z): SimpleNamespace(name="grass")
                 for x in range(-3, 4) for z in range(-3, 4)}
        sky = {(x, z): 64 for x in range(-3, 4) for z in range(-3, 4)}
        near = self.module.sample_minimap(cubes, sky, 0.5, 0.5, 1)
        self.assertEqual(len(near), 9)          # 3x3 within radius 1
        wide = self.module.sample_minimap(cubes, sky, 0.5, 0.5, 3)
        self.assertEqual(len(wide), 49)         # 7x7 within radius 3

    def test_sample_minimap_missing_inputs(self):
        self.assertEqual(self.module.sample_minimap(None, None, 0, 0, 4), [])
        self.assertEqual(
            self.module.sample_minimap({}, {}, 0.5, 0.5, 4), [])

    def test_panel_origin_for_each_corner(self):
        origin = self.module._panel_origin
        self.assertEqual(origin(800, 600, 100, "top_right"), (690, 10))
        self.assertEqual(origin(800, 600, 100, "top_left"), (10, 10))
        self.assertEqual(origin(800, 600, 100, "bottom_right"), (690, 490))
        self.assertEqual(origin(800, 600, 100, "bottom_left"), (10, 490))

    def test_to255(self):
        self.assertEqual(self.module._to255((0.5, 0.25, 1.0)), (128, 64, 255))
        self.assertEqual(self.module._to255((0.0, 0.0, 0.0)), (0, 0, 0))


class RenderHudTests(unittest.TestCase):
    def setUp(self):
        self.module = load_minimap_module()

    def tearDown(self):
        assert_headless(self)

    def test_render_hud_draws_terrain_and_player(self):
        cubes = {(0, 64, 0): SimpleNamespace(name="grass"),
                 (1, 64, 0): SimpleNamespace(name="stone")}
        sky = {(0, 0): 64, (1, 0): 64}
        scene, renderer = make_scene(self.module, cubes, sky)
        self.module._config.update({"minimap_corner": "top_right",
                                    "minimap_zoom": 4, "minimap_size": 100,
                                    "show_player_arrow": True,
                                    "show_coordinates": True})
        self.assertTrue(self.module.render_hud(scene, 0.0))
        # Frame + backdrop + at least the two terrain cells + the arrow tick.
        self.assertGreaterEqual(len(renderer.rects), 4)
        self.assertTrue(renderer.circles)          # player marker
        self.assertTrue(any("64" in text for text in renderer.texts))

    def test_render_hud_needs_a_renderer(self):
        scene = SimpleNamespace(WIDTH=800, HEIGHT=600, gui=None,
                                player=FakePlayer(),
                                cubes=SimpleNamespace(cubes={}, sky_heights={}))
        self.assertFalse(self.module.render_hud(scene, 0.0))

    def test_render_hud_needs_a_player(self):
        scene, _renderer = make_scene(self.module)
        scene.player = None
        self.assertFalse(self.module.render_hud(scene, 0.0))


class MinimapModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "xaerominimap"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def test_mod_loads_and_registers_settings(self):
        scene = SimpleNamespace(mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()
        self.assertIn("xaerominimap", self.manager.loader.loaded_mods)
        self.assertEqual(self.manager.error_for("xaerominimap"), "")
        keys = {spec["key"] for spec in
                self.manager.settings_for("xaerominimap")}
        self.assertIn("minimap_corner", keys)
        self.assertIn("minimap_zoom", keys)
        self.assertEqual(self.manager.get_setting("xaerominimap", "minimap_zoom"),
                         20)

    def test_disabling_arms_restart_prompt(self):
        scene = SimpleNamespace(mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()
        self.manager.set_enabled("xaerominimap", False)
        self.assertTrue(self.manager.restart_pending())


if __name__ == "__main__":
    unittest.main()