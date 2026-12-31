"""Headless tests for the native Xaero's World Map adaptation.

Covers the pure map logic (colour table, stepped column sampling, key toggle),
the ``render_hud`` overlay wiring against a fake scene, and a ModManager
integration test proving the mod loads and registers its configuration.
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
    "mods", "xaeroworldmap", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_worldmap_module():
    spec = importlib.util.spec_from_file_location("xaero_worldmap_under_test",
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
        raise AssertionError("The world map must not draw images")


class FakePlayer:
    def __init__(self, position=(0.5, 64.0, 0.5), facing=(0.0, 0.0, -1.0)):
        self.position = list(position)
        self._facing = facing

    def get_sight_vector(self):
        return self._facing


def make_scene(module, cubes=None, sky_heights=None, width=800, height=600):
    renderer = RecordingRenderer()
    scene = SimpleNamespace(WIDTH=width, HEIGHT=height,
                            gui=SimpleNamespace(renderer=renderer))
    scene.player = FakePlayer()
    scene.cubes = SimpleNamespace(
        cubes=cubes if cubes is not None else {},
        sky_heights=sky_heights if sky_heights is not None else {})
    return scene, renderer


class WorldMapLogicTests(unittest.TestCase):
    def setUp(self):
        self.module = load_worldmap_module()

    def tearDown(self):
        assert_headless(self)

    def test_block_color_known_and_fallback(self):
        self.assertEqual(self.module.block_color("grass"), (0.42, 0.66, 0.30))
        self.assertEqual(self.module.block_color("diamond_ore"),
                         (0.40, 0.83, 0.81))
        self.assertEqual(self.module.block_color("nope"),
                         self.module.DEFAULT_COLOR)

    def test_sample_map_steps_and_skips_empty(self):
        cubes = {(0, 64, 0): SimpleNamespace(name="grass"),
                 (1, 64, 0): SimpleNamespace(name="stone"),   # odd: skipped
                 (2, 64, 0): SimpleNamespace(name="sand")}
        sky = {(0, 0): 64, (1, 0): 64, (2, 0): 64, (6, 0): 64}  # 6 > radius
        cells = self.module.sample_map(cubes, sky, 0.5, 0.5, 4, 2)
        # step=2 samples only even offsets, so the odd (1,0) column and the
        # out-of-radius (6,0) column are both skipped.
        offsets = sorted((dx, dz) for dx, dz, _ in cells)
        self.assertEqual(offsets, [(0, 0), (2, 0)])
        by_offset = {(dx, dz): color for dx, dz, color in cells}
        self.assertEqual(by_offset[(0, 0)], self.module.block_color("grass"))
        self.assertEqual(by_offset[(2, 0)], self.module.block_color("sand"))

    def test_sample_map_missing_inputs(self):
        self.assertEqual(self.module.sample_map(None, None, 0, 0, 8, 2), [])
        self.assertEqual(self.module.sample_map({}, {}, 0.5, 0.5, 8, 0), [])

    def test_key_toggles_map_and_ignores_others(self):
        self.module._config.update({"map_key": ord("M")})
        self.assertFalse(self.module._state["open"])
        self.assertTrue(self.module.on_key(None, ord("M")))
        self.assertTrue(self.module._state["open"])
        self.assertTrue(self.module.on_key(None, ord("M")))
        self.assertFalse(self.module._state["open"])
        self.assertIsNone(self.module.on_key(None, ord("T")))


class WorldMapRenderHudTests(unittest.TestCase):
    def setUp(self):
        self.module = load_worldmap_module()
        self.module._config.update({"map_key": ord("M"), "map_zoom": 8,
                                    "map_resolution": 2})

    def tearDown(self):
        assert_headless(self)

    def test_render_hud_noop_when_closed(self):
        scene, renderer = make_scene(self.module)
        self.assertFalse(self.module.render_hud(scene, 0.0))
        self.assertEqual(renderer.rects, [])

    def test_render_hud_draws_overlay_when_open(self):
        cubes = {(0, 64, 0): SimpleNamespace(name="grass"),
                 (1, 64, 0): SimpleNamespace(name="stone")}
        sky = {(0, 0): 64, (1, 0): 64}
        scene, renderer = make_scene(self.module, cubes, sky)
        self.module._state["open"] = True
        self.assertTrue(self.module.render_hud(scene, 0.0))
        # Frame + backdrop + at least the terrain cells.
        self.assertGreaterEqual(len(renderer.rects), 3)
        self.assertTrue(renderer.circles)               # player marker
        self.assertTrue(any("World Map" in t for t in renderer.texts))
        self.assertTrue(any("64" in t for t in renderer.texts))  # coordinates

    def test_render_hud_caches_between_blocks(self):
        cubes = {(0, 64, 0): SimpleNamespace(name="grass")}
        sky = {(0, 0): 64}
        scene, renderer = make_scene(self.module, cubes, sky)
        self.module._state["open"] = True
        self.module.render_hud(scene, 0.0)
        first = list(renderer.rects)
        renderer.rects.clear()
        # Same block -> cache reused, still draws.
        self.assertTrue(self.module.render_hud(scene, 0.0))
        self.assertEqual(len(renderer.rects), len(first))
        # Player crosses into a new block -> recompute.
        scene.player.position = [1.5, 64.0, 0.5]
        self.assertTrue(self.module.render_hud(scene, 0.0))

    def test_render_hud_needs_a_renderer(self):
        scene = SimpleNamespace(WIDTH=800, HEIGHT=600, gui=None,
                                player=FakePlayer(),
                                cubes=SimpleNamespace(cubes={}, sky_heights={}))
        self.module._state["open"] = True
        self.assertFalse(self.module.render_hud(scene, 0.0))


class WorldMapModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "xaeroworldmap"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def _load(self):
        scene = SimpleNamespace(mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        self.manager.load_all()

    def test_mod_loads_and_registers_settings(self):
        self._load()
        self.assertIn("xaeroworldmap", self.manager.loader.loaded_mods)
        self.assertEqual(self.manager.error_for("xaeroworldmap"), "")
        keys = {spec["key"] for spec in
                self.manager.settings_for("xaeroworldmap")}
        self.assertIn("map_key", keys)
        self.assertIn("map_zoom", keys)
        self.assertEqual(self.manager.get_setting("xaeroworldmap", "map_zoom"),
                         48)

    def test_disabling_arms_restart_prompt(self):
        self._load()
        self.manager.set_enabled("xaeroworldmap", False)
        self.assertTrue(self.manager.restart_pending())


if __name__ == "__main__":
    unittest.main()