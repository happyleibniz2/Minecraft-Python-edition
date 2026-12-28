"""Strict no-window/no-image tests for the declarative content/element API.

Covers the pure registry (:mod:`game.Mod.forge.content_api`), the ``ForgeAPI``
integration (``register_element`` / ``register_command`` and their engine
delegation), and the full mod lifecycle (register in ``pre_init``, roll back on
unload).  Nothing here opens a window, loads an image or touches audio.
"""

import logging
import os
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge import content_api
from game.Mod.forge.content_api import (
    ELEMENT_KINDS, SCHEMAS, ContentRegistry, ElementSchema, normalize_kind,
    schema_for,
)
from game.Mod.forge.mod_loader import ModLoader
from game.Mod.forge.mod_security import (
    SAFE_PERMISSIONS, ModAPI, ModPermissionError,
)
from tests.mod_test_utils import write_mod


class _PermissiveManager:
    """Minimal manager stub: every capability is granted."""

    def require_permission(self, mod_id, permission):
        return True


class _SafeOnlyManager:
    """Grants safe capabilities, denies anything sensitive."""

    def require_permission(self, mod_id, permission):
        if permission not in SAFE_PERMISSIONS:
            raise ModPermissionError(f"denied: {permission}")
        return True


class FakeCubes:
    """Minimal block store so the headless block/item delegation can run."""

    def __init__(self):
        self.cubes = {}
        self.collidable = {}
        self.fluids = {}
        self.alpha_textures = ()

    def hitTest(self, *_args, **_kwargs):
        return (None, None)


def make_loader():
    """A ModLoader wired to a headless fake scene (null texture handles)."""
    scene = SimpleNamespace()
    scene.texture = {}
    scene.block = {}
    scene.inventory_textures = {}
    scene.mod_alpha_textures = set()
    scene.mod_entity_types = {}
    scene.spawn_egg_items = {}
    scene.face_tiles = {}
    scene.cubes = FakeCubes()
    scene.entity_types = lambda: dict(scene.mod_entity_types)
    scene.trace = []
    return ModLoader(gl=scene, mods_path="mods_does_not_exist")


class KindCatalogTests(unittest.TestCase):
    def test_every_kind_has_a_schema_and_round_trips(self):
        self.assertEqual(set(SCHEMAS), set(ELEMENT_KINDS))
        self.assertEqual(len(ELEMENT_KINDS), 37)
        for kind in ELEMENT_KINDS:
            self.assertIsInstance(schema_for(kind), ElementSchema)

    def test_normalize_kind_aliases_and_errors(self):
        self.assertEqual(normalize_kind("Entity"), "living_entity")
        self.assertEqual(normalize_kind("  Enchant "), "enchantment")
        self.assertEqual(normalize_kind("mobs"), "living_entity")
        self.assertEqual(normalize_kind("cmd"), "command")
        self.assertEqual(normalize_kind("Block"), "block")
        with self.assertRaises(ValueError):
            normalize_kind("not_a_real_kind")
        with self.assertRaises(ValueError):
            normalize_kind(42)

    def test_minimal_valid_fields_exist_for_every_kind(self):
        """Every kind can be declared with a small, documented field set."""
        minimal = {
            "advancement": {"display": "Go"},
            "armor": {"slot": "chest"},
            "armor_trim": {"material": "ruby"},
            "attribute": {},
            "banner_pattern": {"pattern": "square_bottom_left"},
            "biome": {},
            "block": {"textures": "textures/blocks/ruby.png"},
            "command": {"handler": lambda scene, args, raw: None},
            "creative_tab": {"label": "Rubies"},
            "custom_element": {},
            "damage_type": {},
            "dimension": {},
            "enchantment": {"max_level": 3},
            "feature": {},
            "fluid": {},
            "function": {"body": "say hi"},
            "gui": {},
            "game_rule": {"value": True},
            "item": {"texture": "textures/items/ruby.png"},
            "item_extension": {"target": "ruby_sword"},
            "key_binding": {"key": "k", "action": "codex"},
            "living_entity": {},
            "loot_table": {"pools": []},
            "overlay": {},
            "painting": {},
            "particle": {},
            "plant": {},
            "potion_effect": {},
            "potion_item": {"effect": "speed"},
            "procedure": {"body": "return 1"},
            "projectile": {},
            "recipe": {"result": "ruby_sword"},
            "special_entity": {},
            "structure": {},
            "tool": {"tool_kind": "pickaxe", "tier": "ruby"},
            "villager_profession": {},
            "villager_trade": {"profession": "armorer", "input": "emerald",
                               "output": "ruby"},
        }
        self.assertEqual(set(minimal), set(ELEMENT_KINDS))
        for kind, fields in minimal.items():
            # validate() is the single source of truth for "is this declared OK"
            cleaned = schema_for(kind).validate(fields)
            self.assertIsInstance(cleaned, dict)


class SchemaValidationTests(unittest.TestCase):
    def test_missing_required_field(self):
        with self.assertRaises(ValueError):
            schema_for("enchantment").validate({})

    def test_wrong_type_is_rejected(self):
        with self.assertRaises(ValueError):
            schema_for("enchantment").validate({"max_level": "three"})
        with self.assertRaises(ValueError):
            schema_for("recipe").validate({"result": 5})

    def test_callable_field_enforced(self):
        with self.assertRaises(ValueError):
            schema_for("command").validate({"handler": "not callable"})

    def test_unknown_fields_are_preserved(self):
        cleaned = schema_for("biome").validate({"temperature": 0.5, "custom": [1, 2]})
        self.assertEqual(cleaned["custom"], [1, 2])

    def test_fields_must_be_a_dict(self):
        with self.assertRaises(ValueError):
            schema_for("biome").validate(["not", "a", "dict"])

    def test_schema_rejects_bad_type_tag(self):
        with self.assertRaises(ValueError):
            ElementSchema((), {"x": "not_a_tag"})


class ContentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.loader = make_loader()

    def test_register_find_query_and_count(self):
        self.loader.current_mod = "demo"
        record = self.loader.content.register(
            "enchantment", "flame_arrows", "demo", {"max_level": 3},
        )
        self.assertEqual(record.kind, "enchantment")
        self.assertIsNotNone(self.loader.content.find("enchantment", "flame_arrows"))
        self.assertIsNone(self.loader.content.find("enchantment", "nope"))
        self.assertEqual(len(self.loader.content.by_kind("enchantment")), 1)
        self.assertEqual(self.loader.content.count("enchantment"), 1)
        self.assertIn("enchantment", self.loader.content.kinds())

    def test_duplicate_id_rejected(self):
        self.loader.current_mod = "demo"
        self.loader.content.register("biome", "x", "demo", {})
        with self.assertRaises(ValueError):
            self.loader.content.register("biome", "x", "demo", {})

    def test_invalid_id_rejected(self):
        self.loader.current_mod = "demo"
        with self.assertRaises(ValueError):
            self.loader.content.register("biome", "BAD ID", "demo", {})

    def test_owner_indexing(self):
        self.loader.current_mod = "a"
        self.loader.content.register("biome", "one", "a", {})
        self.loader.current_mod = "b"
        self.loader.content.register("biome", "two", "b", {})
        by_owner = self.loader.content.by_owner("a")
        self.assertEqual(len(by_owner), 1)
        self.assertIn(("biome", "one"), by_owner)

    def test_element_registered_event_fires(self):
        seen = []
        self.loader.events.subscribe(
            "element_registered",
            lambda kind, element_id, owner, element: seen.append((kind, element_id)),
        )
        self.loader.current_mod = "demo"
        self.loader.content.register("structure", "ruin", "demo", {"rarity": 20})
        self.assertIn(("structure", "ruin"), seen)


class ForgeApiContentTests(unittest.TestCase):
    def setUp(self):
        # Force the headless registration path so block/item delegation stores
        # logical content with null texture handles instead of decoding a PNG.
        # This keeps the test deterministic under both the strict zero-window
        # runner (already headless) and pytest (invisible WGL, not headless).
        self._previous_headless = pyglet.options["headless"]
        pyglet.options["headless"] = True
        self.loader = make_loader()
        self.api = self.loader.api
        self.loader.current_mod = "demo"

    def tearDown(self):
        # Any global Items mutations from item registration are undone here.
        self.loader._rollback_mod("demo")
        self.loader.current_mod = None
        pyglet.options["headless"] = self._previous_headless

    def test_generic_registration_stores_and_queries(self):
        self.api.register_element("enchantment", "flame_arrows", max_level=3)
        self.api.register_element("recipe", "ruby_sword", result="ruby_sword")
        self.assertIsNotNone(self.api.find_element("enchantment", "flame_arrows"))
        self.assertEqual(len(self.api.get_elements("recipe")), 1)
        self.assertGreaterEqual(len(self.api.get_elements()), 2)
        self.assertIn("demo", self.api.elements_by_owner())
        self.assertIn("enchantment", self.api.element_kinds())

    def test_block_item_entity_delegate_to_engine(self):
        self.api.register_element("block", "ruby_block",
                                  textures="textures/blocks/ruby.png")
        self.api.register_element("item", "ruby",
                                  texture="textures/items/ruby.png")
        self.api.register_element(
            "living_entity", "ruby_golem",
            factory=lambda gl: SimpleNamespace(), health=40,
        )
        self.assertIn("ruby_block", self.loader.gl.block)
        self.assertIn("ruby", self.loader.gl.inventory_textures)
        self.assertIn("ruby_golem", self.loader.gl.mod_entity_types)

    def test_command_registration_dispatch_and_aliases(self):
        calls = []
        self.api.register_command(
            "ruby", lambda scene, args, raw: calls.append(args),
            description="give rubies", aliases=("rubies", "rb"),
        )
        self.assertTrue(self.loader.dispatch_command("/ruby", ["5"], "/ruby 5"))
        self.assertTrue(self.loader.dispatch_command("rb", [], "rb"))
        self.assertTrue(self.loader.dispatch_command("/rubies", [], "x"))
        self.assertEqual(calls, [["5"], [], []])
        self.assertFalse(self.loader.dispatch_command("/nope", [], "/nope"))

    def test_command_duplicate_and_alias_collision_rejected(self):
        self.api.register_command("ruby", lambda *a: None, aliases=("rb",))
        with self.assertRaises(ValueError):
            self.api.register_command("ruby", lambda *a: None)
        with self.assertRaises(ValueError):
            self.api.register_command("other", lambda *a: None, aliases=("rb",))

    def test_command_handler_exception_is_contained(self):
        def boom(scene, args, raw):
            raise RuntimeError("mod bug")
        self.api.register_command("boom", boom)
        # A failing handler is still "handled" and never propagates.
        self.assertTrue(self.loader.dispatch_command("/boom", [], "/boom"))

    def test_register_element_requires_a_mod_context(self):
        self.loader.current_mod = None
        with self.assertRaises(RuntimeError):
            self.api.register_element("biome", "x")

    def test_validation_errors_surface(self):
        with self.assertRaises(ValueError):
            self.api.register_element("enchantment", "x")  # missing max_level
        with self.assertRaises(ValueError):
            self.api.register_element("notakind", "x")

    def test_rollback_removes_every_registration(self):
        self.api.register_element("enchantment", "flame_arrows", max_level=3)
        self.api.register_element("block", "ruby_block",
                                  textures="textures/blocks/ruby.png")
        self.api.register_command("ruby", lambda *a: None)
        self.loader._rollback_mod("demo")
        self.assertEqual(self.api.get_elements(), [])
        self.assertEqual(self.loader.commands, {})
        self.assertNotIn("ruby_block", self.loader.gl.block)


class ModApiProxyTests(unittest.TestCase):
    """The new methods must flow through the permission-gated ModAPI proxy.

    The launcher hands every mod a :class:`ModAPI`, not the raw ``ForgeAPI``, so
    ``register_element`` / ``register_command`` / the query helpers are only
    usable if the proxy forwards them under the ``registry`` capability.
    """

    def setUp(self):
        self._previous_headless = pyglet.options["headless"]
        pyglet.options["headless"] = True
        self.loader = make_loader()
        self.loader.current_mod = "demo"

    def tearDown(self):
        self.loader._rollback_mod("demo")
        self.loader.current_mod = None
        pyglet.options["headless"] = self._previous_headless

    def test_content_methods_forward_through_the_proxy(self):
        api = ModAPI(_PermissiveManager(), "demo", self.loader.api)
        api.register_element("enchantment", "proxy_ench", max_level=2)
        api.register_command("proxy_cmd", lambda scene, args, raw: None)
        self.assertIsNotNone(self.loader.api.find_element("enchantment", "proxy_ench"))
        self.assertIsNotNone(self.loader.find_command("proxy_cmd"))
        self.assertEqual(len(api.get_elements("enchantment")), 1)
        self.assertIsNotNone(api.find_element("enchantment", "proxy_ench"))
        self.assertIn("demo", api.elements_by_owner())
        self.assertIn("enchantment", api.element_kinds())

    def test_registry_is_safe_but_sensitive_capabilities_stay_gated(self):
        self.assertIn("registry", SAFE_PERMISSIONS)
        api = ModAPI(_SafeOnlyManager(), "demo", self.loader.api)
        # registry is a safe permission, so content registration needs no grant
        api.register_element("enchantment", "gated_ench", max_level=1)
        self.assertIsNotNone(self.loader.api.find_element("enchantment", "gated_ench"))
        # "loader" requires the sensitive "system" capability, which stays gated
        with self.assertRaises(ModPermissionError):
            api.loader


class ContentModLifecycleTests(unittest.TestCase):
    """A real mod declares content in pre_init; unload rolls it all back."""

    @classmethod
    def setUpClass(cls):
        cls.previous_logging_threshold = logging.root.manager.disable
        logging.disable(logging.CRITICAL)

    @classmethod
    def tearDownClass(cls):
        logging.disable(cls.previous_logging_threshold)

    def test_mod_content_registers_and_unloads(self):
        with tempfile.TemporaryDirectory() as mods_path:
            write_mod(
                mods_path, "content_demo",
                {"sandbox": False},
                "def pre_init(api):\n"
                "    api.register_element('enchantment', 'demo_ench', max_level=2)\n"
                "    api.register_element('biome', 'demo_biome', temperature=0.7)\n"
                "    api.register_command('demo_cmd',\n"
                "                         lambda scene, args, raw: None,\n"
                "                         description='demo')\n",
            )
            loader = make_loader()
            loader.mods_path = mods_path
            loaded = loader.load_all()
            self.assertIn("content_demo", loaded)
            self.assertIsNotNone(loader.api.find_element("enchantment", "demo_ench"))
            self.assertIsNotNone(loader.api.find_element("biome", "demo_biome"))
            self.assertIsNotNone(loader.find_command("demo_cmd"))
            self.assertTrue(loader.unload_mod("content_demo"))
            # Everything the mod declared is gone after unload.
            self.assertIsNone(loader.api.find_element("enchantment", "demo_ench"))
            self.assertIsNone(loader.api.find_element("biome", "demo_biome"))
            self.assertIsNone(loader.find_command("demo_cmd"))
            loader.close()


if __name__ == "__main__":
    unittest.main()