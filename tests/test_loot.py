"""Headless deterministic loot and chest-slot validation tests."""

import json
import unittest

from game.world.Loot import (
    SUPPORTED_LOOT_ITEMS,
    ChestInventory,
    LootStore,
    generate_loot,
)


class ChestInventoryTests(unittest.TestCase):
    def test_twenty_seven_slots_and_game_conversion(self):
        inventory = ChestInventory()
        self.assertEqual(len(inventory), 27)
        self.assertEqual(inventory.to_metadata(), [None] * 27)
        inventory.set_slot(0, "stone", 4)
        inventory[1] = ["torch", 2]
        inventory[2] = {"item": "iron_pickaxe", "count": 1}
        self.assertEqual(inventory.get_slot(0), {"item": "stone", "count": 4})
        self.assertEqual(inventory.to_game_slots()[:3], [
            ["stone", 4], ["torch", 2], ["iron_pickaxe", 1]
        ])
        restored = ChestInventory(inventory.to_metadata())
        self.assertEqual(restored, inventory)
        restored.clear_slot(0)
        self.assertIsNone(restored[0])
        self.assertIsNotNone(inventory[0])
        json.dumps(inventory.to_metadata())

    def test_slot_validation_and_stack_limits(self):
        inventory = ChestInventory()
        with self.assertRaises(IndexError):
            inventory.set_slot(27, "stone", 1)
        with self.assertRaises(TypeError):
            inventory.set_slot(True, "stone", 1)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "redstone", 1)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "stone", 0)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "stone", 65)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "diamond_pickaxe", 2)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "water_bucket", 2)
        with self.assertRaises(ValueError):
            inventory.set_slot(0, "book_and_quill", 2)
        with self.assertRaises(ValueError):
            ChestInventory([None] * 26)

    def test_add_merges_and_returns_overflow(self):
        inventory = ChestInventory()
        inventory.set_slot(0, "stone", 60)
        self.assertEqual(inventory.add("stone", 8), 0)
        self.assertEqual(inventory[0]["count"], 64)
        self.assertEqual(inventory[1]["count"], 4)
        self.assertEqual(inventory.add("stone", 64 * 27), 68)
        tools = ChestInventory()
        self.assertEqual(tools.add("golden_pickaxe", 2), 0)
        self.assertEqual(tools[0], {"item": "golden_pickaxe", "count": 1})
        self.assertEqual(tools[1], {"item": "golden_pickaxe", "count": 1})
        self.assertEqual(ChestInventory().add("golden_pickaxe", 28), 1)


class LootGenerationTests(unittest.TestCase):
    def test_rolls_are_stable_per_chest_and_seed(self):
        first = generate_loot(1234, "dungeon:0:0:chest:0")
        second = generate_loot(1234, "dungeon:0:0:chest:0")
        other = generate_loot(1234, "dungeon:0:0:chest:1")
        changed_seed = generate_loot(1235, "dungeon:0:0:chest:0")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertNotEqual(first, changed_seed)
        self.assertEqual(len(first), 27)
        nonempty = [slot for slot in first if slot is not None]
        self.assertGreaterEqual(len(nonempty), 5)
        for slot in nonempty:
            self.assertIn(slot["item"], SUPPORTED_LOOT_ITEMS)
            self.assertNotIn(slot["item"], {"redstone", "gold_pickaxe"})
        with self.assertRaises(ValueError):
            generate_loot(1, "chest", "unknown")

    def test_store_never_rerolls_and_survives_snapshot(self):
        store = LootStore(99)
        chest = store.open("portal:chest", "ruined_portal")
        expected = generate_loot(99, "portal:chest", "ruined_portal")
        self.assertEqual(chest, expected)
        claimed = store.claim("portal:chest", "ruined_portal")
        self.assertTrue(claimed)
        self.assertTrue(chest.is_empty())
        self.assertIs(store.open("portal:chest", "ruined_portal"), chest)
        self.assertTrue(store.open("portal:chest", "ruined_portal").is_empty())
        store.open("dungeon:chest").set_slot(0, "torch", 3)

        snapshot = store.to_dict()
        json.dumps(snapshot)
        restored = LootStore.from_dict(snapshot)
        self.assertTrue(restored.open("portal:chest", "ruined_portal").is_empty())
        self.assertEqual(
            restored.open("dungeon:chest")[0], {"item": "torch", "count": 3}
        )


if __name__ == "__main__":
    unittest.main()
