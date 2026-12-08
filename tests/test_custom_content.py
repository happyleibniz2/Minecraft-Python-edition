"""Strict no-window tests for custom items, lamp emission and sparrow metadata."""

import unittest
from types import SimpleNamespace

from game.blocks.Cube import Cube
from game.crafting import getCraftingItem
from game.entity.PassiveMob import PassiveMob
from game.entity.Sparrow import Sparrow
from game.entity.SpawnEggs import SPAWN_EGGS, egg_item_name
from game.Items import is_item, max_stack_size
from game.Lighting.Light import Light
from game.Lighting.SectionLighting import flat_index


class CustomContentTests(unittest.TestCase):
    def test_custom_items_and_stack_sizes(self):
        for name in ("water_bottle", "glass_bottle", "book_and_quill"):
            with self.subTest(item=name):
                self.assertTrue(is_item(name))
        self.assertEqual(max_stack_size("water_bottle"), 1)
        self.assertEqual(max_stack_size("glass_bottle"), 16)
        self.assertEqual(max_stack_size("book_and_quill"), 1)
        self.assertFalse(is_item("lamp"))

    def test_lamp_is_a_full_strength_emissive_solid(self):
        scene = SimpleNamespace()
        scene.cubes = SimpleNamespace(
            cubes={(0, 0, 0): Cube("lamp", (0, 0, 0), (), "solid")},
            sky_heights={(0, 0): 0},
        )
        light = Light.__new__(Light)
        light.gl = scene
        snapshot = light._snapshot_light_section((0, 0, 0), 1)
        index = flat_index(0, 0, 0)
        self.assertTrue(snapshot["opacity"][index])
        self.assertEqual(snapshot["emission"][index], 15)

        scene.cubes.cubes.clear()
        snapshot = light._snapshot_light_section((0, 0, 0), 2)
        self.assertEqual(snapshot["emission"][index], 0)

    def test_sparrow_model_and_spawn_egg(self):
        self.assertTrue(issubclass(Sparrow, PassiveMob))
        self.assertEqual(Sparrow.TEXTURE_SIZE, (64, 32))
        self.assertAlmostEqual(
            Sparrow.GROUND_OFFSET - 24 * Sparrow.MODEL_SCALE, -1.25,
        )
        self.assertIn("sparrow", SPAWN_EGGS)
        self.assertEqual(egg_item_name("sparrow"), "sparrow_spawn_egg")

    def test_glass_bottle_recipe(self):
        self.assertEqual(
            getCraftingItem(["glass", "glass", "glass"]),
            ["glass_bottle", 3],
        )


if __name__ == "__main__":
    unittest.main()
