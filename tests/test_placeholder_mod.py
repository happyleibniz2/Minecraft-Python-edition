"""Headless tests for the native Placeholder API adaptation.

Three layers:

* the engine-level :class:`PlaceholderRegistry` (register / resolve / strict /
  enabled / owner-tracked undo),
* the built-in placeholder handlers against a fake scene, and
* a ModManager integration test proving the mod loads, publishes its built-ins
  through the sandboxed ModAPI, resolves templates, honours config, and removes
  everything on unload.
"""

import importlib.util
import math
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
from game.Mod.forge.placeholders import PlaceholderRegistry
from tests.mod_test_utils import write_mod


MOD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "mods", "placeholder", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_placeholder_module():
    spec = importlib.util.spec_from_file_location(
        "placeholder_mod_under_test", MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeDayNight:
    TICKS_PER_DAY = 24000.0

    def __init__(self, time_ticks=6000.0, weather=0.0):
        self.total_ticks = float(time_ticks)
        self.time_ticks = self.total_ticks % self.TICKS_PER_DAY
        self.sun_angle = (self.time_ticks / self.TICKS_PER_DAY) * math.tau
        self.weather_strength = weather


class FakePlayer:
    def __init__(self, position=(10.0, 65.0, 20.0), name=None):
        self.position = list(position)
        if name is not None:
            self.name = name


class FakeLoader:
    def __init__(self, loaded=None):
        self.loaded_mods = dict(loaded or {})


class FakeScene:
    def __init__(self, daynight=None, player=None, loader=None):
        self.dayNight = daynight
        self.player = player
        self.mod_loader = loader


class PlaceholderRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = PlaceholderRegistry()

    def tearDown(self):
        assert_headless(self)

    def test_register_resolve_and_list(self):
        self.registry.register("alpha", lambda ctx, arg: "A", owner="m")
        self.registry.register("beta", lambda ctx, arg: "B", owner="m")
        self.assertEqual(self.registry.names(), ["alpha", "beta"])
        self.assertEqual(self.registry.count(), 2)
        self.assertEqual(self.registry.resolve("%alpha%/%beta%"), "A/B")

    def test_unknown_and_invalid_left_verbatim_by_default(self):
        self.registry.register("none", lambda ctx, arg: None, owner="m")
        self.assertEqual(
            self.registry.resolve("%none% %missing%"), "%none% %missing%")

    def test_strict_blanks_unknown_and_invalid(self):
        self.registry.register("none", lambda ctx, arg: None, owner="m")
        self.registry.strict = True
        self.assertEqual(self.registry.resolve("[%none%][%missing%]"), "[][]")

    def test_raising_handler_is_invalid(self):
        def boom(ctx, arg):
            raise RuntimeError("nope")
        self.registry.register("boom", boom, owner="m")
        self.assertEqual(self.registry.resolve("x%boom%y"), "x%boom%y")

    def test_disabled_returns_template_unchanged(self):
        self.registry.register("alpha", lambda ctx, arg: "A", owner="m")
        self.registry.enabled = False
        self.assertEqual(self.registry.resolve("%alpha%"), "%alpha%")

    def test_no_tags_short_circuits(self):
        self.registry.register("alpha", lambda ctx, arg: "A", owner="m")
        self.assertEqual(self.registry.resolve("plain text"), "plain text")

    def test_owner_undo_removes_registration(self):
        class Loader:
            def __init__(self):
                self.undos = []
                self.events = SimpleNamespace(post=lambda *a, **k: None)

            def _record_undo(self, callback):
                self.undos.append(callback)
        loader = Loader()
        registry = PlaceholderRegistry(loader)
        registry.register("tmp", lambda ctx, arg: "T", owner="m")
        self.assertEqual(registry.names(), ["tmp"])
        loader.undos[0]()
        self.assertEqual(registry.names(), [])

    def test_invalid_name_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register("bad name!", lambda ctx, arg: "x")
        with self.assertRaises(ValueError):
            self.registry.register("ok", "not-callable")


class PlaceholderBuiltinTests(unittest.TestCase):
    def setUp(self):
        self.module = load_placeholder_module()

    def tearDown(self):
        assert_headless(self)

    def test_world_time_noon_and_midnight(self):
        noon = FakeScene(daynight=FakeDayNight(time_ticks=6000.0))
        self.assertEqual(self.module._world_time(noon, None), "12:00")
        midnight = FakeScene(daynight=FakeDayNight(time_ticks=18000.0))
        self.assertEqual(self.module._world_time(midnight, None), "00:00")
        sunrise = FakeScene(daynight=FakeDayNight(time_ticks=0.0))
        self.assertEqual(self.module._world_time(sunrise, None), "06:00")

    def test_world_time_alt_am_pm(self):
        morning = FakeScene(daynight=FakeDayNight(time_ticks=0.0))
        self.assertTrue(self.module._world_time_alt(morning, None).endswith("AM"))
        evening = FakeScene(daynight=FakeDayNight(time_ticks=14000.0))
        self.assertTrue(self.module._world_time_alt(evening, None).endswith("PM"))

    def test_world_day_and_is_day(self):
        scene = FakeScene(daynight=FakeDayNight(time_ticks=6000.0))
        self.assertEqual(self.module._world_day(scene, None), "0")
        self.assertEqual(self.module._is_day(scene, None), "day")
        night = FakeScene(daynight=FakeDayNight(time_ticks=18000.0))
        self.assertEqual(self.module._is_day(night, None), "night")
        later = FakeScene(daynight=FakeDayNight(time_ticks=30000.0))
        self.assertEqual(self.module._world_day(later, None), "1")

    def test_world_weather_thresholds(self):
        self.assertEqual(
            self.module._world_weather(FakeScene(FakeDayNight(weather=0.0)), None),
            "clear")
        self.assertEqual(
            self.module._world_weather(FakeScene(FakeDayNight(weather=0.5)), None),
            "rain")
        self.assertEqual(
            self.module._world_weather(
                FakeScene(FakeDayNight(weather=0.8)), None), "thunderstorm")

    def test_player_axis_and_name(self):
        scene = FakeScene(player=FakePlayer((10.0, 65.5, -3.0), name="Steve"))
        self.assertEqual(self.module._player_axis(0)(scene, None), "10")
        self.assertEqual(self.module._player_axis(1)(scene, None), "65.50")
        self.assertEqual(self.module._player_axis(2)(scene, None), "-3")
        self.assertEqual(self.module._player_name(scene, None), "Steve")
        anonymous = FakeScene(player=FakePlayer())
        self.assertEqual(self.module._player_name(anonymous, None), "Player")

    def test_mod_count(self):
        scene = FakeScene(loader=FakeLoader({"a": 1, "b": 2}))
        self.assertEqual(self.module._mod_count(scene, None), "2")
        self.assertIsNone(self.module._mod_count(FakeScene(), None))

    def test_builtins_absent_context_returns_none(self):
        empty = FakeScene()
        for name in ("world_time", "world_day", "is_day", "world_weather",
                     "player_name", "mod_count"):
            self.assertIsNone(self.module.BUILT_INS[name](empty, None), name)


class PlaceholderModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "placeholder"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def make_manager(self):
        scene = SimpleNamespace(mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        self.manager = ModManager(gl=scene, mods_path=self.mods_path)
        return self.manager

    def test_mod_loads_and_publishes_builtins(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertIn("placeholder", manager.loader.loaded_mods)
        self.assertEqual(manager.error_for("placeholder"), "")
        names = manager.loader.placeholders.names()
        for expected in ("world_time", "world_day", "is_day", "world_weather",
                         "player_name", "player_x", "mod_count"):
            self.assertIn(expected, names)

    def test_resolve_builtins_against_scene(self):
        manager = self.make_manager()
        manager.load_all()
        scene = FakeScene(daynight=FakeDayNight(time_ticks=6000.0),
                          player=FakePlayer((1.0, 2.0, 3.0)),
                          loader=FakeLoader({"x": 1}))
        resolved = manager.loader.placeholders.resolve(
            "Day %world_day% %world_time% %world_weather% @%player_x%,%player_y%,%player_z% mods=%mod_count%",
            scene)
        self.assertEqual(
            resolved, "Day 0 12:00 clear @1,2,3 mods=1")

    def test_config_controls_resolution(self):
        manager = self.make_manager()
        manager.load_all()
        manager.set_setting("placeholder", "on_unknown", "empty")
        self.assertTrue(manager.loader.placeholders.strict)
        self.assertEqual(
            manager.loader.placeholders.resolve("[%nope%]"), "[]")
        manager.set_setting("placeholder", "enabled", False)
        self.assertFalse(manager.loader.placeholders.enabled)
        self.assertEqual(manager.loader.placeholders.resolve("%world_day%"),
                         "%world_day%")

    def test_unload_removes_builtins(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertGreater(manager.loader.placeholders.count(), 0)
        manager.set_enabled("placeholder", False)
        self.assertEqual(manager.loader.placeholders.names(), [])

    def test_disabling_arms_restart_prompt(self):
        manager = self.make_manager()
        manager.load_all()
        self.assertFalse(manager.restart_pending())
        manager.set_enabled("placeholder", False)
        self.assertTrue(manager.restart_pending())
        self.assertEqual(manager.restart_mods(), ("placeholder",))


if __name__ == "__main__":
    unittest.main()