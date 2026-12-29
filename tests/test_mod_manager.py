"""Strict no-window/no-image tests for the high-level mod manager."""

import logging
import os
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager
from game.Mod.forge.mod_security import ModPermissionError, ModRateLimitExceeded
from tests.mod_test_utils import write_mod


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class ModManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_logging_threshold = logging.root.manager.disable
        logging.disable(logging.CRITICAL)

    @classmethod
    def tearDownClass(cls):
        logging.disable(cls.previous_logging_threshold)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        self.clock = FakeClock()
        self.managers = []

    def tearDown(self):
        for manager in self.managers:
            manager.close()
        self.temp.cleanup()
        assert_headless(self, image_modules=True)

    write_mod = staticmethod(write_mod)

    def make_manager(self, **kwargs):
        scene = SimpleNamespace(mod_entity_types={}, trace=[])
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        manager = ModManager(
            gl=scene, mods_path=self.mods_path, clock=self.clock, **kwargs,
        )
        self.managers.append(manager)
        return manager

    def test_discovery_reads_rich_metadata_without_executing_code(self):
        marker = os.path.join(self.temp.name, "executed.txt")
        self.write_mod(
            self.mods_path, "catalog_mod",
            {
                "author": "Metadata Author",
                "description": "Metadata description",
                "documentation": "mods/docs/API.md",
                "dependencies": ["base"],
                "conflicts": ["other"],
                "permissions": ["network"],
                "lazy": True,
            },
            f"open({marker!r}, 'w').write('must not execute')\n",
        )
        manager = self.make_manager()
        record = manager.list_mods()[0]
        self.assertEqual(record.info.name, "Catalog Mod")
        self.assertEqual(record.info.author, "Metadata Author")
        self.assertEqual(record.info.description, "Metadata description")
        self.assertEqual(record.info.dependencies, ("base",))
        self.assertEqual(record.info.conflicts, ("other",))
        self.assertTrue(record.info.lazy)
        self.assertFalse(os.path.exists(marker))
        self.assertIn("Missing dependency", manager.can_load("catalog_mod")[1])

    def test_dependencies_unload_and_conflicts_are_visible(self):
        self.write_mod(
            self.mods_path, "base", {},
            "def pre_init(api):\n"
            "    api.register_entity('base_entity', lambda: object())\n",
        )
        self.write_mod(
            self.mods_path, "child", {"dependencies": ["base"]},
            "def pre_init(api):\n"
            "    api.subscribe('probe', lambda value=0: None)\n",
        )
        self.write_mod(self.mods_path, "conflict", {"conflicts": ["other"]})
        self.write_mod(self.mods_path, "other", {"lazy": True, "enabled_by_default": False})
        manager = self.make_manager()
        manager.load_all()
        self.assertEqual(set(manager.loader.loaded_mods), {"base", "child", "conflict"})
        self.assertIn("base_entity", manager.loader.gl.mod_entity_types)
        tree = manager.dependency_tree("child")
        self.assertEqual([(node.mod_id, node.depth) for node in tree], [("child", 0), ("base", 1)])
        operation = manager.set_enabled("base", False)
        self.assertTrue(operation.ok)
        self.assertEqual(set(operation.affected), {"base", "child"})
        self.assertNotIn("base_entity", manager.loader.gl.mod_entity_types)
        self.assertEqual(manager.status("child"), "blocked")
        self.assertTrue(manager.set_enabled("base", True).ok)
        self.assertIn("base", manager.loader.loaded_mods)
        self.assertIn("child", manager.loader.loaded_mods)
        self.assertTrue(manager.set_enabled("other", True).ok)
        conflict = manager.set_enabled("conflict", False)
        self.assertTrue(conflict.ok)
        self.assertIn("Conflicts", manager.set_enabled("conflict", True).message)

    def test_lazy_mod_loads_on_request_and_unloads_when_idle(self):
        self.write_mod(self.mods_path, "eager", {}, "def pre_init(api): pass\n")
        self.write_mod(
            self.mods_path, "lazy",
            {"lazy": True, "auto_unload": True},
            "def pre_init(api): pass\n",
        )
        manager = self.make_manager(idle_timeout=5.0)
        manager.load_all()
        self.assertEqual(set(manager.loader.loaded_mods), {"eager"})
        self.assertEqual(manager.status("lazy"), "lazy")
        self.assertTrue(manager.request("lazy").ok)
        self.assertIn("lazy", manager.loader.loaded_mods)
        self.clock.advance(4.0)
        manager.update(1 / 60)
        self.assertIn("lazy", manager.loader.loaded_mods)
        self.clock.advance(2.0)
        manager.update(1 / 60)
        self.assertNotIn("lazy", manager.loader.loaded_mods)
        self.assertTrue(manager.request("lazy").ok)

    def test_permissions_are_explicit_and_sandbox_imports_are_guarded(self):
        self.write_mod(
            self.mods_path, "network_mod", {"permissions": ["network"]},
            "import socket\n"
            "def pre_init(api):\n"
            "    api.require('network')\n",
        )
        self.write_mod(self.mods_path, "good", {}, "def pre_init(api): pass\n")
        manager = self.make_manager()
        manager.load_all()
        self.assertIn("good", manager.loader.loaded_mods)
        self.assertNotIn("network_mod", manager.loader.loaded_mods)
        self.assertIn("permission", manager.error_for("network_mod"))
        with self.assertRaises(ModPermissionError):
            manager.require_permission("network_mod", "network")
        manager.set_permission("network_mod", "network", True)
        self.assertTrue(manager.request("network_mod").ok)
        self.assertIn("network_mod", manager.loader.loaded_mods)
        self.assertIn("network", manager.granted_permissions("network_mod"))

    def test_contained_asset_and_data_helpers(self):
        directory = self.write_mod(
            self.mods_path, "data_mod",
            {"permissions": ["filesystem.read", "filesystem.write"]},
        )
        with open(os.path.join(directory, "message.txt"), "w", encoding="utf-8") as handle:
            handle.write("asset text")
        manager = self.make_manager()
        manager.load_all()
        manager.set_permission("data_mod", "filesystem.read", True)
        manager.set_permission("data_mod", "filesystem.write", True)
        self.assertEqual(manager.read_asset("data_mod", "message.txt"), "asset text")
        target = manager.write_data("data_mod", "state/value.txt", "saved")
        self.assertTrue(os.path.isfile(target))
        with self.assertRaises(ValueError):
            manager.write_data("data_mod", "../escape.txt", "no")
        manager.set_permission("data_mod", "filesystem.read", False)
        with self.assertRaises(ModPermissionError):
            manager.read_asset("data_mod", "message.txt")

    def test_rate_limit_and_crash_quarantine_preserve_other_mods(self):
        self.write_mod(
            self.mods_path, "bad", {},
            "def pre_init(api):\n"
            "    api.subscribe('probe', lambda value=0: (_ for _ in ()).throw(RuntimeError('bad')))\n",
        )
        # Direct scene access is a sensitive legacy capability and therefore
        # requires both declaration and an explicit user grant.
        self.write_mod(
            self.mods_path, "good", {"permissions": ["scene"]},
            "def pre_init(api):\n"
            "    api.subscribe('probe', lambda value=0: api.scene.trace.append(value))\n",
        )
        self.write_mod(self.mods_path, "limited", {}, "def pre_init(api): pass\n")
        manager = self.make_manager(event_rate=1000)
        manager.set_permission("good", "scene", True)
        manager.load_all()
        for value in range(3):
            manager.post("probe", value=value)
        self.assertEqual(manager.loader.gl.trace, [0, 1, 2])
        self.assertEqual(manager.status("bad"), "quarantined")

        limiter = manager._rate_limiter("limited")
        limiter.rate = limiter.burst = 1.0
        limiter.tokens = 0.0
        limited_errors = manager.event_errors.get("limited", 0)
        with self.assertRaises(ModRateLimitExceeded):
            manager.invoke_event("limited", "probe", lambda: None, {})
        self.assertEqual(manager.event_errors.get("limited"), limited_errors + 1)
        self.assertEqual(manager.performance.snapshot("limited")["denied_calls"], 1)

    def test_lifecycle_progress_is_reported_for_each_mod(self):
        self.write_mod(self.mods_path, "first", {}, "def pre_init(api): pass\n")
        self.write_mod(self.mods_path, "second", {}, "def init(api): pass\n")
        events = []
        manager = self.make_manager(
            progress_callback=lambda *event: events.append(event),
        )
        manager.load_all()
        self.assertEqual({event[0] for event in events}, {"pre_init", "init", "post_init"})
        self.assertEqual({event[1] for event in events}, {"first", "second"})
        self.assertTrue(all(event[3] == 2 for event in events))

    def test_performance_metrics_and_persisted_enable_state(self):
        self.write_mod(self.mods_path, "persistent", {}, "def pre_init(api): pass\n")
        manager = self.make_manager()
        manager.load_all()
        self.assertGreaterEqual(manager.get_record("persistent").performance["calls"], 1)
        manager.performance.record("persistent", 0.004)
        self.assertGreaterEqual(
            manager.get_record("persistent").performance["maximum_ms"], 4.0,
        )
        self.assertTrue(manager.set_enabled("persistent", False).ok)
        manager.close()

        second = self.make_manager()
        self.assertFalse(second.get_record("persistent").enabled)
        second.load_all()
        self.assertNotIn("persistent", second.loader.loaded_mods)

    def test_settings_register_edit_clamp_and_persist(self):
        self.write_mod(
            self.mods_path, "config_mod", {},
            "def pre_init(api):\n"
            "    api.register_setting('effects', 'Particle effects', 'bool', True)\n"
            "    api.register_setting('quality', 'Quality', 'choice', 'high',"
            " choices=['low', 'high'])\n"
            "    api.register_setting('radius', 'Radius', 'int', 32,"
            " minimum=8, maximum=64)\n",
        )
        manager = self.make_manager()
        manager.load_all()
        self.assertIn("config_mod", manager.loader.loaded_mods)
        specs = {spec["key"]: spec for spec in manager.settings_for("config_mod")}
        self.assertEqual(set(specs), {"effects", "quality", "radius"})
        self.assertTrue(specs["effects"]["value"])
        self.assertEqual(specs["quality"]["value"], "high")
        self.assertEqual(manager.get_setting("config_mod", "radius"), 32)

        manager.set_setting("config_mod", "effects", False)
        manager.set_setting("config_mod", "quality", "low")
        manager.set_setting("config_mod", "radius", 48)
        self.assertFalse(manager.get_setting("config_mod", "effects"))
        self.assertEqual(manager.get_setting("config_mod", "quality"), "low")
        self.assertEqual(manager.get_setting("config_mod", "radius"), 48)
        # Out-of-range numeric values clamp to the declared maximum.
        manager.set_setting("config_mod", "radius", 999)
        self.assertEqual(manager.get_setting("config_mod", "radius"), 64)

        manager.close()
        second = self.make_manager()
        self.assertFalse(second.get_setting("config_mod", "effects"))
        self.assertEqual(second.get_setting("config_mod", "quality"), "low")
        self.assertEqual(second.get_setting("config_mod", "radius"), 64)

    def test_disabling_a_mod_marks_restart_required(self):
        self.write_mod(self.mods_path, "toggle_mod", {}, "def pre_init(api): pass\n")
        manager = self.make_manager()
        manager.load_all()
        self.assertFalse(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ())
        # Toggling an already-disabled mod again must not re-arm the prompt.
        manager.set_enabled("toggle_mod", False)
        self.assertTrue(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ("toggle_mod",))
        manager.set_enabled("toggle_mod", False)
        self.assertEqual(manager.restart_mods(), ("toggle_mod",))
        manager.clear_restart_required()
        self.assertFalse(manager.restart_pending())


if __name__ == "__main__":
    unittest.main()
