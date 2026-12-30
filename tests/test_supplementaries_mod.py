"""Headless tests for the native Supplementaries adaptation.

Covers the configurable glow/ember particle effects and a ModManager
integration test proving the mod loads, registers its blocks/items, turns the
lit blocks into real light sources, and removes that light on unload.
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

from game.Items import is_item
from game.Lighting.SectionLighting import BLOCK_EMISSION
from game.Mod.forge.mod_manager import ModManager


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "supplementaries", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_supp_module():
    spec = importlib.util.spec_from_file_location(
        "supplementaries_mod_under_test", MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAPI:
    def __init__(self):
        self.specs = {}
        self.values = {}

    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        self.specs[key] = {"label": label, "kind": kind, "default": default,
                           "choices": choices, "minimum": minimum,
                           "maximum": maximum}
        self.values.setdefault(key, default)
        return dict(self.specs[key])

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value
        return value


class RecordingParticles:
    def __init__(self):
        self.sparks = []

    def add_spark(self, position, color, **kwargs):
        self.sparks.append((tuple(position), tuple(color), kwargs))
        return 1


class FakeCube:
    def __init__(self, name, position):
        self.name = name
        self.p = position


class SupplementariesEffectTests(unittest.TestCase):
    def setUp(self):
        self.module = load_supp_module()
        self.api = FakeAPI()
        self.supp = self.module.Supplementaries(self.api)
        self._real_random = self.module.random

    def tearDown(self):
        self.module.random = self._real_random
        assert_headless(self)

    def test_registers_config_options(self):
        self.assertEqual(set(self.api.specs),
                         {"lamp_glow", "fire_pit_embers", "particle_intensity"})
        self.assertEqual(self.api.specs["particle_intensity"]["choices"],
                         ["low", "medium", "high"])

    def test_lamp_glow_spawns_tinted_particles(self):
        cubes = {(0, 65, 0): FakeCube("stone_lamp", (0, 65, 0))}
        particles = RecordingParticles()
        self.module.random = lambda: 0.0
        self.supp._scan(cubes, particles, (0.5, 65.5, 0.5))
        self.assertTrue(particles.sparks)
        _position, color, _kwargs = particles.sparks[0]
        self.assertEqual(color, self.module.LAMP_BLOCKS["stone_lamp"]["glow"])

    def test_fire_pit_spawns_embers(self):
        cubes = {(0, 65, 0): FakeCube("fire_pit_top", (0, 65, 0))}
        particles = RecordingParticles()
        self.module.random = lambda: 0.0
        self.supp._scan(cubes, particles, (0.5, 65.5, 0.5))
        self.assertTrue(particles.sparks)
        _position, color, _kwargs = particles.sparks[0]
        self.assertEqual(color, self.module.FIRE_PIT["ember"])

    def test_effects_respect_config(self):
        cubes = {
            (0, 65, 0): FakeCube("stone_lamp", (0, 65, 0)),
            (2, 65, 0): FakeCube("fire_pit_top", (2, 65, 0)),
        }
        self.supp.on_setting_changed("supplementaries", "lamp_glow", False)
        self.supp.on_setting_changed("supplementaries", "fire_pit_embers", False)
        particles = RecordingParticles()
        self.module.random = lambda: 0.0
        self.supp._scan(cubes, particles, (0.5, 65.5, 0.5))
        self.assertEqual(particles.sparks, [])

    def test_only_embers_when_lamp_glow_disabled(self):
        cubes = {
            (0, 65, 0): FakeCube("stone_lamp", (0, 65, 0)),
            (2, 65, 0): FakeCube("fire_pit_top", (2, 65, 0)),
        }
        self.supp.on_setting_changed("supplementaries", "lamp_glow", False)
        particles = RecordingParticles()
        self.module.random = lambda: 0.0
        self.supp._scan(cubes, particles, (0.5, 65.5, 0.5))
        colors = {color for _p, color, _k in particles.sparks}
        self.assertIn(self.module.FIRE_PIT["ember"], colors)
        self.assertNotIn(self.module.LAMP_BLOCKS["stone_lamp"]["glow"], colors)

    def test_intensity_scales_spark_chance(self):
        cubes = {(0, 65, 0): FakeCube("stone_lamp", (0, 65, 0))}
        # 0.12 sits above the low threshold (0.09 * 0.5 = 0.045) but below the
        # high one (0.09 * 1.75 = 0.1575), so low intensity skips the lamp's
        # halo while high intensity produces it.
        self.module.random = lambda: 0.12
        low = RecordingParticles()
        self.supp.on_setting_changed("supplementaries", "particle_intensity", "low")
        self.supp._scan(cubes, low, (0.5, 65.5, 0.5))
        high = RecordingParticles()
        self.supp.on_setting_changed("supplementaries", "particle_intensity", "high")
        self.supp._scan(cubes, high, (0.5, 65.5, 0.5))
        self.assertEqual(len(low.sparks), 0)
        self.assertEqual(len(high.sparks), 1)

    def test_setting_change_updates_cache(self):
        self.supp.on_setting_changed("supplementaries", "lamp_glow", False)
        self.assertFalse(self.supp.config["lamp_glow"])
        self.supp.on_setting_changed("other_mod", "lamp_glow", True)
        self.assertFalse(self.supp.config["lamp_glow"])


class SupplementariesModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "supplementaries"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True
        self._emission_before = dict(BLOCK_EMISSION)

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def make_manager(self):
        scene = SimpleNamespace(mod_entity_types={}, texture={},
                                inventory_textures={}, block={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        return self.manager, scene

    def test_mod_loads_and_registers_content_and_lights(self):
        manager, scene = self.make_manager()
        manager.load_all()
        self.assertIn("supplementaries", manager.loader.loaded_mods)
        self.assertEqual(manager.error_for("supplementaries"), "")
        # Blocks registered.
        for name in ("stone_lamp", "gold_lantern", "fire_pit_top", "hourglass"):
            self.assertIn(name, scene.block)
        # Items registered.
        for name in ("wrench", "dagger_iron", "quiver_full", "candy"):
            self.assertTrue(is_item(name), f"{name} should be an item")
        # Real light sources.
        self.assertEqual(BLOCK_EMISSION.get("stone_lamp"), 14)
        self.assertEqual(BLOCK_EMISSION.get("gold_lantern"), 15)
        self.assertEqual(BLOCK_EMISSION.get("fire_pit_top"), 10)
        keys = {spec["key"] for spec in manager.settings_for("supplementaries")}
        self.assertIn("lamp_glow", keys)

    def test_unload_removes_light_sources(self):
        manager, _scene = self.make_manager()
        manager.load_all()
        self.assertEqual(BLOCK_EMISSION.get("stone_lamp"), 14)
        manager.set_enabled("supplementaries", False)
        # The undo stack must have removed this mod's emission entries.
        self.assertNotIn("stone_lamp", BLOCK_EMISSION)
        self.assertNotIn("fire_pit_top", BLOCK_EMISSION)
        # Baseline vanilla emission is untouched.
        self.assertEqual(BLOCK_EMISSION.get("torch"), 14)

    def test_disabling_arms_restart_prompt(self):
        manager, _scene = self.make_manager()
        manager.load_all()
        self.assertFalse(manager.restart_pending())
        manager.set_enabled("supplementaries", False)
        self.assertTrue(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ("supplementaries",))


if __name__ == "__main__":
    unittest.main()