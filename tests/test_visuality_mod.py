"""Headless tests for the native Visuality mod adaptation.

Two layers are covered:

* direct unit tests of the :class:`Visuality` effect logic against fake scene
  objects (no GL, no window), and
* a ModManager integration test proving the mod loads, registers its config
  options, reacts to ``entity_hurt`` / ``client_tick``, and arms the
  restart-required prompt when disabled.
"""

import importlib.util
import os
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager
from tests.mod_test_utils import write_mod


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "visuality", "mod.py",
)


def load_visuality_module():
    spec = importlib.util.spec_from_file_location("visuality_mod_under_test", MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAPI:
    """Minimal stand-in for the sandboxed ModAPI config surface."""

    def __init__(self):
        self.specs = {}
        self.values = {}

    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        self.specs[key] = {
            "label": label, "kind": kind, "default": default,
            "choices": choices, "minimum": minimum, "maximum": maximum,
        }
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
        self.rings = []

    def add_spark(self, position, color, **kwargs):
        self.sparks.append((tuple(position), tuple(color), kwargs))
        return 1

    def add_ring(self, position, color, **kwargs):
        self.rings.append((tuple(position), tuple(color), kwargs))
        return 1


class FakeCube:
    def __init__(self, name, position):
        self.name = name
        self.p = position
        self.t = [None] * 5


class FakeScene:
    def __init__(self, cubes=None, player_position=(0.0, 65.0, 0.0)):
        self.particles = RecordingParticles()
        self.player = SimpleNamespace(position=list(player_position))
        self.cubes = SimpleNamespace(cubes=cubes if cubes is not None else {})


class FakeEntity:
    def __init__(self, position=(1.0, 66.0, 2.0)):
        self.position = list(position)


def make_entity(name="Zombie", position=(1.0, 66.0, 2.0)):
    """Build an entity whose ``type().__name__`` is ``name`` (the mod keys hit
    particle colours off the class name, so the name must be a real class name).
    """
    return type(name, (FakeEntity,), {})(position)


class VisualityEffectTests(unittest.TestCase):
    def setUp(self):
        self.module = load_visuality_module()
        self.api = FakeAPI()
        self.visuality = self.module.Visuality(self.api)

    def tearDown(self):
        assert_headless(self)

    def test_registers_all_config_options(self):
        expected = {
            "hit_particles", "shiny_blocks", "shiny_armor", "water_circles",
            "water_density", "water_radius", "sparkle", "soul_fire", "charge",
            "slime", "intensity",
        }
        self.assertEqual(set(self.api.specs), expected)
        self.assertEqual(self.api.specs["water_density"]["kind"], "int")
        self.assertEqual(self.api.specs["water_density"]["minimum"], 1)
        self.assertEqual(self.api.specs["intensity"]["choices"],
                         ["low", "medium", "high"])

    def test_hit_particles_spawn_colored_spark(self):
        scene = FakeScene()
        self.visuality.on_hurt(scene, make_entity("Zombie"), 5.0, None)
        self.assertEqual(len(scene.particles.sparks), 1)
        position, color, kwargs = scene.particles.sparks[0]
        self.assertEqual(position, (1.0, 66.0, 2.0))
        # Zombie family maps to the green hit tint.
        self.assertEqual(color, (0.36, 0.72, 0.30))
        self.assertGreater(kwargs["count"], 0)

    def test_hit_particles_fall_back_to_default_color(self):
        scene = FakeScene()
        self.visuality.on_hurt(scene, make_entity("MysteryMob"), 5.0, None)
        _position, color, _kwargs = scene.particles.sparks[0]
        self.assertEqual(color, self.module._DEFAULT_HIT_COLOR)

    def test_hit_particles_respect_config(self):
        self.visuality.on_setting_changed("visuality", "hit_particles", False)
        scene = FakeScene()
        self.visuality.on_hurt(scene, make_entity("Zombie"), 5.0, None)
        self.assertEqual(scene.particles.sparks, [])

    def test_water_circles_spawn_on_surface(self):
        water = FakeCube("water", (0, 64, 0))
        cubes = {(0, 64, 0): water}
        scene = FakeScene(cubes=cubes, player_position=(0.0, 65.0, 0.0))
        # Force the random roll to always succeed.
        original = self.module.random
        self.module.random = lambda: 0.0
        try:
            self.visuality._water_circles(scene, scene.particles,
                                          scene.player.position)
        finally:
            self.module.random = original
        self.assertEqual(len(scene.particles.rings), 1)
        center, color, kwargs = scene.particles.rings[0]
        self.assertEqual(color, self.module._WATER_COLOR)
        self.assertAlmostEqual(center[1], 65.02)

    def test_water_circles_skip_submerged_blocks(self):
        # A water column tall enough that every block in the scan range has
        # water above it: all are submerged, so nothing should ripple.
        cubes = {}
        for y in (64, 65, 66, 67):
            cubes[(0, y, 0)] = FakeCube("water", (0, y, 0))
        scene = FakeScene(cubes=cubes, player_position=(0.0, 65.0, 0.0))
        original = self.module.random
        self.module.random = lambda: 0.0
        try:
            self.visuality._water_circles(scene, scene.particles,
                                          scene.player.position)
        finally:
            self.module.random = original
        self.assertEqual(scene.particles.rings, [])

    def test_shiny_blocks_spawn_on_ore(self):
        ore = FakeCube("diamond_ore", (1, 64, 1))
        cubes = {(1, 64, 1): ore}
        scene = FakeScene(cubes=cubes, player_position=(0.0, 65.0, 0.0))
        original = self.module.random
        self.module.random = lambda: 0.0
        try:
            self.visuality._shiny_blocks(scene, scene.particles,
                                         scene.player.position)
        finally:
            self.module.random = original
        self.assertTrue(scene.particles.sparks)
        _position, color, _kwargs = scene.particles.sparks[0]
        self.assertEqual(color, self.module._SHINY_BLOCKS["diamond_ore"])

    def test_ambient_spawns_only_enabled_kinds(self):
        for key in ("soul_fire", "charge", "slime"):
            self.visuality.on_setting_changed("visuality", key, False)
        scene = FakeScene()
        self.visuality._ambient(scene.particles, scene.player.position)
        # Only sparkles remain enabled -> exactly one spark per ambient call.
        self.assertEqual(len(scene.particles.sparks), 1)

    def test_intensity_scales_hit_count(self):
        low_scene = FakeScene()
        high_scene = FakeScene()
        self.visuality.on_setting_changed("visuality", "intensity", "low")
        self.visuality.on_hurt(low_scene, make_entity("Zombie"), 5.0, None)
        self.visuality.on_setting_changed("visuality", "intensity", "high")
        self.visuality.on_hurt(high_scene, make_entity("Zombie"), 5.0, None)
        low = low_scene.particles.sparks[0][2]["count"]
        high = high_scene.particles.sparks[0][2]["count"]
        self.assertGreater(high, low)

    def test_setting_change_updates_cache(self):
        self.visuality.on_setting_changed("visuality", "water_density", 25)
        self.assertEqual(self.visuality.config["water_density"], 25)
        # Changes for other mods are ignored.
        self.visuality.on_setting_changed("other_mod", "water_density", 3)
        self.assertEqual(self.visuality.config["water_density"], 25)


class VisualityModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        # Copy the real mod into the temporary mods folder so the manager
        # discovers and loads it exactly as the game would.
        import shutil
        shutil.copytree(os.path.dirname(MOD_PATH),
                        os.path.join(self.mods_path, "visuality"))
        self.manager = None

    def tearDown(self):
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def make_manager(self):
        scene = SimpleNamespace(mod_entity_types={})
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        return self.manager

    def test_mod_loads_and_registers_settings(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertIn("visuality", manager.loader.loaded_mods)
        self.assertEqual(manager.error_for("visuality"), "")
        keys = {spec["key"] for spec in manager.settings_for("visuality")}
        self.assertIn("hit_particles", keys)
        self.assertIn("water_radius", keys)
        # Defaults are present and typed.
        self.assertTrue(manager.get_setting("visuality", "hit_particles"))
        self.assertEqual(manager.get_setting("visuality", "water_radius"), 16)

    def test_settings_persist_and_drive_effects(self):
        manager = self.make_manager()
        manager.load_all()
        manager.set_setting("visuality", "hit_particles", False)
        scene = FakeScene()
        entity = make_entity("Zombie")
        manager.loader.events.post("entity_hurt", scene=scene, entity=entity,
                                   damage=5.0, attacker=None)
        # Hit particles disabled -> nothing spawned.
        self.assertEqual(scene.particles.sparks, [])

    def test_disabling_arms_restart_prompt(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertFalse(manager.restart_pending())
        manager.set_enabled("visuality", False)
        self.assertTrue(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ("visuality",))


if __name__ == "__main__":
    unittest.main()