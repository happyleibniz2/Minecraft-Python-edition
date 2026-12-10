"""World persistence tests using the real cube and fluid handlers."""

import os
import pickle
import tempfile
import unittest

from game.blocks.CubeHandler import CubeHandler
from game.world.SaveManager import WorldRestore, read_world, restore_world, save_world
from game.world.worldGenerator import worldGenerator
from tests.test_gameplay_mechanics import make_player


class SaveManagerTests(unittest.TestCase):
    def make_scene(self, seed=123):
        player = make_player()
        scene = player.gl
        scene.player = player
        scene.block["water"] = ()
        scene.block["lamp"] = ()
        scene.cubes = CubeHandler(None, scene.block, None, (), scene)
        scene.worldGen = worldGenerator(scene, seed)
        return scene

    def test_round_trip_preserves_edits_fluids_chunks_and_player(self):
        scene = self.make_scene()
        scene.cubes.add((0, 63, 0), "stone")
        scene.block["lamp"] = ()
        scene.cubes.add((2, 63, 0), "lamp")
        scene.cubes.add((1, 63, 0), "stone")
        scene.cubes.remove((1, 63, 0))
        scene.cubes.place_water_source((0, 64, 0))
        scene.worldGen.generated_chunks = {(0, 0)}
        scene.worldGen.queued_chunks = {(0, 0), (4, 0)}
        scene.worldGen.queue = type(scene.worldGen.queue)(((0, 0), (4, 0)))
        scene.player.position = [4, 65.12, -2]
        scene.player.rotation = [10, 20]
        scene.player.hp = 17
        scene.player.inventory.activeInventory = 2
        scene.player.inventory.inventory[2] = ["stone", 3]
        scene.player.inventory.inventory[3] = ["water_bottle", 1]
        scene.player.inventory.inventory[4] = ["book_and_quill", 1]
        scene.player.inventory.durability[2] = 12

        with tempfile.TemporaryDirectory() as directory:
            filename = save_world(directory, scene.worldGen, scene)
            self.assertTrue(os.path.isfile(filename))
            self.assertTrue(os.path.isfile(os.path.join(directory, "world.json")))
            self.assertFalse(os.path.exists(filename + ".tmp"))
            data = read_world(directory)

            self.assertNotIn((1, 63, 0), data["blocks"])
            self.assertEqual(data["blocks"][(0, 63, 0)], "stone")
            self.assertEqual(data["fluids"][(0, 64, 0)], (0, True, False))

            restored = self.make_scene(seed=999)
            restored.player.inventory.inventory[0] = ["stale", 10]
            restore_world(restored, data)

        self.assertEqual(restored.worldGen.seed, 123)
        self.assertEqual(restored.worldGen.generated_chunks, {(0, 0)})
        self.assertNotIn((0, 0), restored.worldGen.queue)
        self.assertIn((4, 0), restored.worldGen.queue)
        self.assertIn((0, 63, 0), restored.cubes.cubes)
        self.assertIn((2, 63, 0), restored.cubes.cubes)
        self.assertEqual(restored.cubes.cubes[(2, 63, 0)].name, "lamp")
        self.assertNotIn((1, 63, 0), restored.cubes.cubes)
        self.assertTrue(restored.cubes.fluids[(0, 64, 0)].source)
        self.assertEqual(restored.player.position, [4, 65.12, -2])
        self.assertEqual(restored.player.rotation, [10, 20])
        self.assertEqual(restored.player.hp, 17)
        self.assertEqual(restored.player.inventory.activeInventory, 2)
        self.assertEqual(restored.player.inventory.inventory[2], ["stone", 3])
        self.assertEqual(restored.player.inventory.inventory[0], ["", 0])
        self.assertEqual(restored.player.inventory.inventory[3], ["water_bottle", 1])
        self.assertEqual(restored.player.inventory.inventory[4], ["book_and_quill", 1])
        self.assertEqual(restored.player.inventory.durability[2], 12)

    def test_restore_coalesces_lighting_by_section(self):
        scene = self.make_scene()
        invalidations = []
        scene.light = type("FakeLight", (), {
            "invalidate_section": lambda _self, key: invalidations.append(key),
            "addLightSource": lambda *_args: None,
        })()
        data = {
            "version": 3,
            "seed": 123,
            "blocks": {
                (0, 63, 0): "stone",
                (1, 63, 0): "stone",
                (2, 63, 0): "stone",
                (17, 63, 0): "stone",
                (0, 64, 0): "water",
            },
            "fluids": {(0, 64, 0): (3, False, True)},
            "generated_chunks": [(0, 0)],
        }

        restore_world(scene, data)

        self.assertEqual(len(scene.cubes.cubes), 5)
        # Y=63 and Y=64 cross a 16-cell lighting-section boundary, so the
        # five blocks touch three distinct sections: (0,3), (1,3), and (0,4).
        self.assertEqual(len(invalidations), 3)
        self.assertEqual(len(set(invalidations)), 3)
        self.assertEqual(scene.cubes.fluids[(0, 64, 0)].level, 3)
        self.assertFalse(scene.cubes.fluids[(0, 64, 0)].source)
        self.assertTrue(scene.cubes.fluids[(0, 64, 0)].falling)

    def test_incremental_restore_preserves_bounded_progress_and_final_state(self):
        scene = self.make_scene()
        scene.light = type("FakeLight", (), {
            "invalidate_section": lambda *_args: None,
            "addLightSource": lambda *_args: None,
        })()
        data = {
            "version": 3,
            "seed": 123,
            "blocks": {(x, 63, 0): "stone" for x in range(7)},
            "fluids": {},
            "block_states": {(0, 63, 0): {"custom": "preserved"}},
            "generated_chunks": [(0, 0)],
        }
        task = WorldRestore(scene, data)

        self.assertFalse(task.step(block_budget=2, lighting_budget=1))
        self.assertEqual(len(scene.cubes.cubes), 2)
        self.assertGreater(task.progress, 0)
        self.assertLess(task.progress, 1)
        for _ in range(20):
            if task.step(block_budget=2, lighting_budget=1):
                break
        else:
            self.fail("Incremental restore did not finish")

        self.assertTrue(task.complete)
        self.assertEqual(task.progress, 1.0)
        self.assertEqual(len(scene.cubes.cubes), 7)
        self.assertEqual(scene.cubes.state_at((0, 63, 0))["custom"], "preserved")
        self.assertEqual(scene.worldGen.seed, 123)

    def test_legacy_raw_block_dictionary_still_loads(self):
        blocks = {(0, 63, 0): "stone"}
        with tempfile.TemporaryDirectory() as directory:
            with open(os.path.join(directory, "world.dat"), "wb") as handle:
                pickle.dump(blocks, handle)
            data = read_world(directory)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["blocks"], blocks)


if __name__ == "__main__":
    unittest.main()
