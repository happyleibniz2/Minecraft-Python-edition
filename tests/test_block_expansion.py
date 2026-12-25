"""Zero-window tests for the stone/ore/door block expansion.

Covers the shaped + shapeless recipe matcher, the block hardness/tool
registries, and that every new texture is present as a valid 16x16 PNG.  No GL
context is required, so this module runs in the strict headless suite.
"""

import os
import unittest

from game.Items import (
    AXE_BLOCKS, PICKAXE_BLOCKS, can_harvest, required_level, required_tool,
)
from game.blocks.DestroyBlock import DestroyBlock
from game.crafting import getCraftingItem

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_TEXTURES = os.path.join(ROOT, "textures", "blocks")

NEW_STONES = (
    "andesite", "diorite", "granite", "polished_andesite", "polished_diorite",
    "polished_granite", "deepslate", "cobbled_deepslate", "polished_deepslate",
    "deepslate_bricks", "tuff", "polished_tuff", "calcite",
)
NEW_ORES = (
    "copper_ore", "deepslate_coal_ore", "deepslate_iron_ore",
    "deepslate_gold_ore", "deepslate_diamond_ore", "deepslate_emerald_ore",
    "deepslate_redstone_ore", "deepslate_lapis_ore", "deepslate_copper_ore",
)
NEW_BLOCKS = NEW_STONES + NEW_ORES + ("oak_door",)


class ShapedRecipeTests(unittest.TestCase):
    E = ""

    def test_door_needs_two_wide_three_tall_planks(self):
        grid = ["planks_oak", "planks_oak", self.E,
                "planks_oak", "planks_oak", self.E,
                "planks_oak", "planks_oak", self.E]
        self.assertEqual(getCraftingItem(grid), ["oak_door", 3])

    def test_door_matches_at_any_offset(self):
        grid = [self.E, "planks_oak", "planks_oak",
                self.E, "planks_oak", "planks_oak",
                self.E, "planks_oak", "planks_oak"]
        self.assertEqual(getCraftingItem(grid), ["oak_door", 3])

    def test_extra_item_breaks_the_shaped_match(self):
        grid = ["planks_oak", "planks_oak", "stone",
                "planks_oak", "planks_oak", self.E,
                "planks_oak", "planks_oak", self.E]
        self.assertEqual(getCraftingItem(grid), ["", 0])

    def test_stone_bricks_two_by_two(self):
        grid = ["stone", "stone", self.E, "stone", "stone", self.E,
                self.E, self.E, self.E]
        self.assertEqual(getCraftingItem(grid), ["stone_bricks", 4])

    def test_polished_stone_two_by_two(self):
        for base, result in (("andesite", "polished_andesite"),
                             ("diorite", "polished_diorite"),
                             ("granite", "polished_granite")):
            grid = [self.E, self.E, self.E,
                    base, base, self.E, base, base, self.E]
            self.assertEqual(getCraftingItem(grid), [result, 4], base)

    def test_wrong_ingredient_does_not_match(self):
        grid = ["stone", "stone", self.E, "stone", "stone", self.E,
                "stone", "stone", self.E]
        self.assertEqual(getCraftingItem(grid), ["", 0])

    def test_existing_shapeless_recipes_unchanged(self):
        self.assertEqual(getCraftingItem(["planks_oak"] * 4 + [self.E] * 5),
                         ["crafting_table", 1])
        self.assertEqual(getCraftingItem(["glass", "glass", "glass"]),
                         ["glass_bottle", 3])
        self.assertEqual(getCraftingItem(["diorite", "cobblestone"]),
                         ["andesite", 2])

    def test_ragged_grid_skips_shaped_matching(self):
        # Three slots are not a square grid, so only shapeless matching runs.
        self.assertEqual(getCraftingItem(["glass", "glass", "glass"]),
                         ["glass_bottle", 3])


class BlockRegistryTests(unittest.TestCase):
    def test_stones_need_a_pickaxe_and_have_hardness(self):
        for name in NEW_STONES:
            self.assertIn(name, DestroyBlock.BLOCK_HARDNESS, name)
            self.assertEqual(required_tool(name), "pickaxe", name)
            self.assertGreaterEqual(required_level(name), 1, name)
            self.assertIn(name, PICKAXE_BLOCKS, name)

    def test_ores_need_a_pickaxe_and_have_hardness(self):
        for name in NEW_ORES:
            self.assertEqual(required_tool(name), "pickaxe", name)
            self.assertGreaterEqual(required_level(name), 1, name)
            self.assertIn(name, PICKAXE_BLOCKS, name)
            # _ore blocks resolve to hardness 3.0 and break in positive time.
            self.assertGreater(
                DestroyBlock.get_break_time(name, "diamond_pickaxe"), 0.0)
            self.assertTrue(can_harvest("diamond_pickaxe", name), name)

    def test_door_uses_an_axe(self):
        self.assertIn("oak_door", AXE_BLOCKS)
        self.assertEqual(DestroyBlock.BLOCK_HARDNESS["oak_door"], 3.0)

    def test_deepslate_ore_levels_match_their_base_ore(self):
        pairs = {
            "deepslate_coal_ore": "coal_ore",
            "deepslate_iron_ore": "iron_ore",
            "deepslate_lapis_ore": "lapis_ore",
            "deepslate_gold_ore": "gold_ore",
            "deepslate_diamond_ore": "diamond_ore",
            "deepslate_emerald_ore": "emerald_ore",
            "deepslate_redstone_ore": "redstone_ore",
        }
        for deep, base in pairs.items():
            self.assertEqual(required_level(deep), required_level(base), deep)

    def test_copper_ore_requires_a_stone_pickaxe(self):
        self.assertEqual(required_level("copper_ore"), 2)
        self.assertFalse(can_harvest("wooden_pickaxe", "copper_ore"))
        self.assertTrue(can_harvest("stone_pickaxe", "copper_ore"))


class TextureAssetTests(unittest.TestCase):
    def test_every_new_texture_is_a_16px_png(self):
        from PIL import Image
        for name in NEW_BLOCKS:
            path = os.path.join(BLOCK_TEXTURES, name + ".png")
            self.assertTrue(os.path.isfile(path), f"missing texture {name}")
            with Image.open(path) as image:
                self.assertEqual(image.size, (16, 16), name)


if __name__ == "__main__":
    unittest.main()