"""Headless tests for the native Puzzles Lib adaptation.

Covers the persistent-container helper (creation, reuse, validation), the
event-name mapping with pass-through, and a ModManager integration test
proving the service loads and the restart prompt arms on disable.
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
    "mods", "puzzleslib", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_puzzleslib_module():
    spec = importlib.util.spec_from_file_location("puzzleslib_under_test",
                                                  MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeApi:
    def __init__(self):
        self.subscriptions = []

    def subscribe(self, event, callback, **options):
        self.subscriptions.append((event, callback, options))
        return callback


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.module = load_puzzleslib_module()

    def tearDown(self):
        assert_headless(self)

    def test_container_is_persistent_and_preinitialized(self):
        scene = SimpleNamespace(cubes=SimpleNamespace(block_states={}))
        grid = self.module.container(scene, (1, 64, -2))
        self.assertEqual(len(grid), 27)
        self.assertTrue(all(stack == ["", 0] for stack in grid.values()))
        # The same dict is stored on the block's state and reused.
        state = scene.cubes.block_states[(1, 64, -2)]
        self.assertIs(state["items"], grid)
        again = self.module.container(scene, (1, 64, -2))
        self.assertIs(again, grid)
        grid[0] = ["log_oak", 3]
        self.assertEqual(
            scene.cubes.block_states[(1, 64, -2)]["items"][0], ["log_oak", 3])

    def test_container_custom_key_and_slots(self):
        scene = SimpleNamespace(cubes=SimpleNamespace(block_states={}))
        grid = self.module.container(scene, (0, 0, 0), key="grid",
                                     slots=range(10))
        self.assertEqual(set(grid), set(range(10)))
        state = scene.cubes.block_states[(0, 0, 0)]
        self.assertIn("grid", state)
        self.assertNotIn("items", state)

    def test_container_keeps_existing_stacks(self):
        states = {(0, 64, 0): {"items": {0: ["stone", 9], 1: ["", 0]}}}
        scene = SimpleNamespace(cubes=SimpleNamespace(block_states=states))
        grid = self.module.container(scene, (0, 64, 0), slots=range(3))
        self.assertEqual(grid[0], ["stone", 9])       # untouched
        self.assertEqual(grid[1], ["", 0])
        self.assertEqual(grid[2], ["", 0])            # filled in

    def test_container_requires_block_states(self):
        with self.assertRaises(ValueError):
            self.module.container(SimpleNamespace(), (0, 0, 0))
        with self.assertRaises(ValueError):
            self.module.container(SimpleNamespace(cubes=object()), (0, 0, 0))


class EventMappingTests(unittest.TestCase):
    def setUp(self):
        self.module = load_puzzleslib_module()

    def tearDown(self):
        assert_headless(self)

    def test_mapped_names_resolve_to_engine_events(self):
        api = FakeApi()
        callback = lambda **kwargs: None
        self.module.listen(api, "hud_render", callback)
        self.module.listen(api, "key_pressed", callback)
        self.module.listen(api, "living_hurt", callback)
        self.module.listen(api, "save", callback)
        events = [event for event, _cb, _opts in api.subscriptions]
        self.assertEqual(events, ["render_hud", "game_key", "entity_hurt",
                                  "world_save"])

    def test_unmapped_names_pass_through(self):
        api = FakeApi()
        callback = lambda **kwargs: None
        self.module.listen(api, "some_future_engine_event", callback)
        self.assertEqual(api.subscriptions[0][0], "some_future_engine_event")

    def test_every_mapped_target_is_a_plain_string(self):
        for name, target in self.module.EVENTS.items():
            self.assertIsInstance(name, str)
            self.assertIsInstance(target, str)

    def test_service_exposes_helpers(self):
        service = self.module.PuzzlesLib()
        scene = SimpleNamespace(cubes=SimpleNamespace(block_states={}))
        grid = service.container(scene, (0, 1, 0))
        self.assertEqual(len(grid), 27)
        api = FakeApi()
        service.listen(api, "client_tick", lambda **kwargs: None)
        self.assertEqual(api.subscriptions[0][0], "client_tick")


class PuzzlesLibModIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "puzzleslib"))
        self.manager = None
        self._prev_headless = pyglet.options.get("headless", False)
        pyglet.options["headless"] = True

    def tearDown(self):
        pyglet.options["headless"] = self._prev_headless
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self)

    def _scene(self):
        scene = SimpleNamespace(mod_entity_types={})
        scene.entity_types = lambda: dict(scene.mod_entity_types)
        return scene

    def test_mod_loads_and_provides_its_service(self):
        self.manager = ModManager(gl=self._scene(), mods_path=self.mods_path)
        self.manager.load_all()
        self.assertIn("puzzleslib", self.manager.loader.loaded_mods)
        self.assertEqual(self.manager.error_for("puzzleslib"), "")
        factory = self.manager.loader.api.services.get("puzzleslib")
        self.assertIsNotNone(factory)
        service = factory()
        self.assertIn("hud_render", service.EVENTS)

    def test_disabling_arms_restart_prompt(self):
        self.manager = ModManager(gl=self._scene(), mods_path=self.mods_path)
        self.manager.load_all()
        self.manager.set_enabled("puzzleslib", False)
        self.assertTrue(self.manager.restart_pending())


if __name__ == "__main__":
    unittest.main()