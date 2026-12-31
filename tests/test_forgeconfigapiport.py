"""Headless tests for the native Forge Config API Port adaptation.

Unit tests exercise the builder surface (key nesting, labels, enum handling)
against a stand-in ModAPI; integration tests load the shim through ModManager
together with a dependent mod that builds a real spec, proving registration
into the engine settings, range clamping, choice validation, change callbacks
and persistence across manager restarts.
"""

import enum
import importlib.util
import json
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
    "mods", "forgeconfigapiport", "mod.py",
)
MOD_DIR = os.path.dirname(MOD_PATH)


def load_port_module():
    spec = importlib.util.spec_from_file_location("forge_config_port_under_test",
                                                  MOD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeApi:
    """Stands in for a ModAPI proxy: settings scoped to one mod + events."""

    def __init__(self, mod_id="unitmod"):
        self.mod_id = mod_id
        self.registered = []
        self.values = {}
        self.subscriptions = []

    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        self.registered.append({"key": key, "label": label, "kind": kind,
                                "default": default, "choices": choices,
                                "minimum": minimum, "maximum": maximum})
        self.values.setdefault(key, default)
        return {"label": label, "kind": kind, "default": default}

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value
        return value

    def subscribe(self, event, callback):
        self.subscriptions.append((event, callback))


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class BuilderUnitTests(unittest.TestCase):
    def setUp(self):
        self.module = load_port_module()
        self.api = FakeApi()
        self.port = self.module.ConfigPort()

    def tearDown(self):
        assert_headless(self)

    def test_builder_requires_a_mod_api(self):
        with self.assertRaises(TypeError):
            self.port.builder(None)
        with self.assertRaises(TypeError):
            self.port.builder(object())

    def test_key_nesting_with_push_and_pop(self):
        builder = self.port.builder(self.api)
        value = builder.push("category").push("sub").defineInt("count", 3, 0, 10)
        self.assertEqual(value.key, "category.sub.count")
        builder.pop()
        other = builder.defineBoolean("flag", True)
        self.assertEqual(other.key, "category.flag")

    def test_comment_becomes_the_menu_label(self):
        builder = self.port.builder(self.api)
        builder.comment("Master flag.", "More docs.")
        builder.defineBoolean("category.flag", True)
        self.assertEqual(self.api.registered[0]["label"], "Master flag.")

    def test_label_falls_back_to_the_key(self):
        builder = self.port.builder(self.api)
        builder.defineBoolean("plain.key", False)
        self.assertEqual(self.api.registered[0]["label"], "plain.key")

    def test_define_in_range_rejects_booleans(self):
        builder = self.port.builder(self.api)
        with self.assertRaises(ValueError):
            builder.defineInRange("x", True, 0, 1)

    def test_define_enum_requires_valid_names(self):
        builder = self.port.builder(self.api)
        with self.assertRaises(ValueError):
            builder.defineEnum("e", "anything")

    def test_define_enum_rejects_bad_default(self):
        builder = self.port.builder(self.api)
        with self.assertRaises(ValueError):
            builder.defineEnum("e", "gamma", "alpha", "beta")

    def test_enum_roundtrip_with_python_enum(self):
        builder = self.port.builder(self.api)
        value = builder.defineEnum("mode", Color.RED, Color)
        self.assertEqual(value.get(), Color.RED)
        value.set(Color.BLUE)
        self.assertEqual(self.api.values["mode"], "BLUE")
        self.assertEqual(value.get(), Color.BLUE)

    def test_spec_hooks_and_registration(self):
        builder = self.port.builder(self.api)
        flag = builder.define("a.flag", True)
        spec = builder.build()
        self.assertTrue(spec.isLoaded())
        self.assertIsNone(spec.save())
        self.assertIsNone(spec.load())
        self.assertEqual(spec.values, (flag,))
        # on_change subscribes to the engine's setting-change event.
        seen = []
        spec.on_change(lambda key, value: seen.append((key, value)))
        event, callback = self.api.subscriptions[0]
        self.assertEqual(event, "mod_setting_changed")
        callback("unitmod", "a.flag", False)
        callback("unitmod", "other.key", 1)     # not part of this spec
        self.assertEqual(seen, [("a.flag", False)])


CONSUMER_MOD = '''\
import enum

class Mode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"

SPEC = None
FLAG = None
SPEED = None
MODE = None
COUNT = None
NAME = None
ENUM = None
CHANGES = []

def pre_init(api):
    global SPEC, FLAG, SPEED, MODE, COUNT, NAME, ENUM
    port = api.get_service('forgeconfigapiport')()
    builder = port.builder(api)
    builder.comment('Master flag.')
    FLAG = builder.define('category.flag', True)
    SPEED = builder.defineInRange('category.speed', 1.0, 0.5, 4.0)
    MODE = builder.defineEnum('category.mode', 'fast', 'fast', 'slow')
    builder.push('section')
    builder.comment('Nested count.')
    COUNT = builder.defineInt('count', 3, 0, 10)
    builder.pop()
    NAME = builder.defineString('section.name', 'hello')
    ENUM = builder.defineEnum('category.enummode', Mode.FAST, Mode)
    SPEC = builder.build()
    SPEC.on_change(lambda key, value: CHANGES.append((key, value)))
'''

CONSUMER_MANIFEST = {
    "id": "specconsumer", "name": "Spec Consumer", "version": "1.0-py1",
    "author": "test", "description": "Dependent mod for config port tests.",
    "dependencies": ["forgeconfigapiport"], "documentation": "",
}


class ConfigPortIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        shutil.copytree(MOD_DIR, os.path.join(self.mods_path, "forgeconfigapiport"))
        consumer = os.path.join(self.mods_path, "specconsumer")
        os.makedirs(consumer)
        with open(os.path.join(consumer, "mod.py"), "w", encoding="utf-8") as handle:
            handle.write(CONSUMER_MOD)
        with open(os.path.join(consumer, "mod.json"), "w", encoding="utf-8") as handle:
            json.dump(CONSUMER_MANIFEST, handle)
        self.config_path = os.path.join(self.temp.name, "prefs.json")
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

    def _load(self):
        self.manager = ModManager(gl=self._scene(), mods_path=self.mods_path,
                                  config_path=self.config_path)
        self.manager.load_all()
        self.assertEqual(self.manager.error_for("specconsumer"), "")
        return self.manager.loader.loaded_mods["specconsumer"]

    def test_dependent_mod_builds_its_spec(self):
        consumer = self._load()
        keys = {spec["key"] for spec in
                self.manager.settings_for("specconsumer")}
        self.assertEqual(keys, {"category.flag", "category.speed",
                                "category.mode", "section.count",
                                "section.name", "category.enummode"})
        self.assertTrue(consumer.FLAG.get())
        self.assertEqual(consumer.SPEED.get(), 1.0)
        self.assertEqual(consumer.MODE.get(), "fast")
        self.assertEqual(consumer.COUNT.get(), 3)
        self.assertEqual(consumer.NAME.get(), "hello")
        self.assertIs(consumer.ENUM.get(), consumer.Mode.FAST)

    def test_settings_carry_labels_and_ranges(self):
        self._load()
        specs = {spec["key"]: spec for spec in
                 self.manager.settings_for("specconsumer")}
        self.assertEqual(specs["category.flag"]["label"], "Master flag.")
        self.assertEqual(specs["category.speed"]["minimum"], 0.5)
        self.assertEqual(specs["category.speed"]["maximum"], 4.0)
        self.assertEqual(specs["category.mode"]["choices"], ["fast", "slow"])

    def test_set_persists_clamps_and_notifies(self):
        consumer = self._load()
        consumer.FLAG.set(False)
        self.assertFalse(consumer.FLAG.get())
        consumer.SPEED.set(99.0)
        self.assertEqual(consumer.SPEED.get(), 4.0)      # clamped to maximum
        consumer.SPEED.set(0.01)
        self.assertEqual(consumer.SPEED.get(), 0.5)      # clamped to minimum
        consumer.MODE.set("turbo")
        self.assertEqual(consumer.MODE.get(), "fast")    # invalid -> default
        consumer.COUNT.set(50)
        self.assertEqual(consumer.COUNT.get(), 10)
        consumer.NAME.set("world")
        self.assertEqual(consumer.NAME.get(), "world")
        consumer.ENUM.set(consumer.Mode.SLOW)
        self.assertIs(consumer.ENUM.get(), consumer.Mode.SLOW)
        changes = {key for key, _ in consumer.CHANGES}
        self.assertEqual(changes, {"category.flag", "category.speed",
                                   "category.mode", "section.count",
                                   "section.name", "category.enummode"})

    def test_spec_hooks_are_safe(self):
        consumer = self._load()
        self.assertTrue(consumer.SPEC.isLoaded())
        self.assertIsNone(consumer.SPEC.save())
        self.assertIsNone(consumer.SPEC.load())

    def test_values_persist_across_manager_restart(self):
        consumer = self._load()
        consumer.FLAG.set(False)
        consumer.NAME.set("persisted")
        consumer.ENUM.set(consumer.Mode.SLOW)
        self.manager.close()
        self.manager = None

        revived = self._load()
        self.assertFalse(revived.FLAG.get())
        self.assertEqual(revived.NAME.get(), "persisted")
        self.assertIs(revived.ENUM.get(), revived.Mode.SLOW)

    def test_disabling_arms_restart_prompt(self):
        self._load()
        self.manager.set_enabled("forgeconfigapiport", False)
        self.assertTrue(self.manager.restart_pending())


if __name__ == "__main__":
    unittest.main()