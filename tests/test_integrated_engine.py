"""Zero-window/no-audio tests for mod content hooks and optimization paths."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_loader import ModLoader
from game.Mod.forge.mod_manager import ModManager
from game.SlotMechanics import insert_stack, left_click, right_click, same_item
from game.blocks.ItemPool import ItemEntityPool
from game.blocks.droppedBlock import droppedBlock
from game.entity.PassiveMob import PassiveMob
from game.entity.SpatialGrid import SpatialGrid
from mods.naturalist.species import SPECIES as NATURALIST_SPECIES


class MetadataTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_slot_operations_preserve_and_isolate_metadata(self):
        letter = ["envelope_letter", 2, {"text": "hello", "sealed": True}]
        slot, held = left_click(letter, [])
        self.assertEqual(held, letter)
        self.assertIsNot(held[2], letter[2])
        held[2]["text"] = "changed"
        self.assertEqual(letter[2]["text"], "hello")

        half_slot, half_held = right_click(letter, [])
        self.assertEqual(half_slot, ["envelope_letter", 1, letter[2]])
        self.assertEqual(half_held, ["envelope_letter", 1, letter[2]])
        self.assertIsNot(half_slot[2], half_held[2])
        self.assertFalse(same_item(letter, ["envelope_letter", 2, {"text": "other"}]))

    def test_insert_only_merges_equal_metadata(self):
        slots = {0: ["envelope_letter", 1, {"text": "a"}], 1: ["", 0]}
        remainder = insert_stack(
            slots, (0, 1), "envelope_letter", 1, limit=1,
            metadata={"text": "b"},
        )
        self.assertEqual(remainder, 0)
        self.assertEqual(slots[0][1], 1)
        self.assertEqual(slots[1], ["envelope_letter", 1, {"text": "b"}])

    def test_item_pool_and_pickup_retain_metadata(self):
        pool = ItemEntityPool(capacity=2)
        identity = pool.add((0, 0, 0), "naturalist_caught_entity", metadata={"species": "duck"})
        entry = pool.blocks[identity]
        self.assertEqual(entry.metadata, {"species": "duck"})
        pool.release(identity)
        self.assertIsNone(entry.metadata)

        calls = []
        scene = SimpleNamespace(
            player=SimpleNamespace(
                position=[0, 1.62, 0], FEET_OFFSET=1.62, hp=20,
                inventory=SimpleNamespace(
                    addBlock=lambda *args, **kwargs: calls.append((args, kwargs)) or 0,
                ),
            ),
            cubes=SimpleNamespace(collidable=set()),
            blockSound=SimpleNamespace(playPickUpSound=lambda: None),
        )
        drops = droppedBlock(scene)
        drops.addBlock((0, 0, 0), "envelope_package", metadata={"contents": ["stone", 2]})
        drops.update(0.01)
        self.assertEqual(calls[0][0][0], "envelope_package")
        self.assertEqual(calls[0][1]["metadata"], {"contents": ["stone", 2]})


class ModEventAndGridTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_world_event_results_and_payloads_are_scoped_by_owner(self):
        loader = ModLoader(gl=SimpleNamespace(), mods_path="does-not-exist")
        try:
            received = []
            loader.current_mod = "alpha"
            loader.events.subscribe("world_save", lambda scene: {"value": 1})
            loader.events.subscribe(
                "world_load", lambda scene, data: received.append(("alpha", data)),
            )
            loader.current_mod = "beta"
            loader.events.subscribe("world_save", lambda scene: {"value": 2})
            loader.events.subscribe(
                "world_load", lambda scene, data: received.append(("beta", data)),
            )
            loader.current_mod = None
            self.assertEqual(
                loader.post("world_save", scene=None, include_owners=True),
                [("alpha", {"value": 1}), ("beta", {"value": 2})],
            )
            loader.post(
                "world_load", scene=None,
                data={"alpha": {"a": 1}, "beta": {"b": 2}}, data_by_owner=True,
            )
            self.assertEqual(received, [("alpha", {"a": 1}), ("beta", {"b": 2})])
        finally:
            loader.close()

    def test_sparse_large_grid_query_matches_cell_enumeration(self):
        grid = SpatialGrid(cell_size=(4, 4, 4))
        entities = []
        for position, bounds in (
            ((-7, 2, 9), None),
            ((30, 0, 0), None),
            ((4, 0, -3), (-10, -2, -10, 10, 3, 10)),
        ):
            entity = SimpleNamespace(position=list(position), is_dead=False)
            entity.get_hitbox = lambda p=position, b=bounds: b or (
                p[0] - 0.5, p[1] - 0.5, p[2] - 0.5,
                p[0] + 0.5, p[1] + 0.5, p[2] + 0.5,
            )
            grid.add(entity)
            entities.append(entity)
        bounds = (-12, -4, -12, 12, 8, 12)
        expected = grid.query_aabb(bounds)
        grid._keys_for_bounds = lambda _bounds: self.fail(
            "a large sparse query should scan memberships instead of cells"
        )
        self.assertEqual(grid.query_aabb(bounds), expected)


class BundledModLoadingTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def test_all_origin_adaptations_load_without_images_or_windows(self):
        os.makedirs("test_output", exist_ok=True)
        with tempfile.TemporaryDirectory(dir="test_output") as temporary:
            scene = SimpleNamespace(
                mod_entity_types={}, texture={}, inventory_textures={}, block={},
                mod_alpha_textures=set(), spawn_egg_items={},
                cubes=SimpleNamespace(alpha_textures=()),
            )
            scene.entity_types = lambda: dict(scene.mod_entity_types)
            manager = ModManager(
                gl=scene, mods_path=os.path.abspath("mods"),
                config_path=os.path.join(temporary, "config.json"),
                data_path=os.path.join(temporary, "data"),
            )
            port_names = {"birds_boids", "envelope", "naturalist", "projectmach"}
            manager.loader.source_filter = lambda path: (
                os.path.basename(os.path.dirname(path)) in port_names
            )
            try:
                loaded = manager.load_all()
                expected_mods = {"birds_boids", "envelope", "naturalist", "projectmach"}
                self.assertTrue(expected_mods.issubset(loaded), manager.loader.failed_mods)
                self.assertIn("birdsboids_bird", scene.mod_entity_types)
                self.assertIn("envelope_pigeon", scene.mod_entity_types)
                self.assertEqual(
                    len([name for name in scene.mod_entity_types
                         if name in NATURALIST_SPECIES]),
                    47,
                )
                self.assertIn("birdsboids_bird_spawn_egg", scene.spawn_egg_items)
                self.assertIn("envelope_pigeon_spawn_egg", scene.spawn_egg_items)
                self.assertIn("duck_spawn_egg", scene.spawn_egg_items)
            finally:
                manager.close()


class PassiveMobOptimizationTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_stationary_supported_mob_skips_movement_substeps(self):
        mob = object.__new__(PassiveMob)
        mob.position = [0.0, 2.0, 0.0]
        mob.dy = -1.0
        mob.bInAir = True
        mob._is_grounded = lambda: True
        mob.move = lambda *args: self.fail("idle mob entered movement substeps")
        mob._apply_movement(1 / 60, 0.0, 0.0)
        self.assertEqual(mob.dy, 0.0)
        self.assertFalse(mob.bInAir)

    def test_cached_box_geometry_compiles_once_and_skips_identity_rotations(self):
        mob = object.__new__(PassiveMob)
        mob.tex_w, mob.tex_h = 64, 32
        mob._display_list_cache = {}
        part = (-1, -1, -1, 2, 2, 2, 0, 0, 0, 0, 0)
        names = (
            "glPushMatrix", "glPopMatrix", "glTranslatef", "glNewList",
            "glBegin", "glEnd", "glTexCoord2f", "glVertex3f", "glEndList",
        )
        patches = [patch(f"game.entity.PassiveMob.{name}") for name in names]
        with patch("game.entity.PassiveMob.glGenLists", return_value=7) as generate, \
                patch("game.entity.PassiveMob.glCallList") as call, \
                patch("game.entity.PassiveMob.glRotatef") as rotate:
            for active in patches:
                active.start()
            try:
                mob._draw_cube(part)
                mob._draw_cube(part)
            finally:
                for active in reversed(patches):
                    active.stop()
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(call.call_count, 2)
        rotate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
