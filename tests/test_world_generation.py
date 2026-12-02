"""Deterministic scalar/vectorized terrain and safe-spawn regression tests."""

import unittest
from types import SimpleNamespace

import numpy as np

from game.world import gen_worker
from game.world.worldGenerator import worldGenerator
from tests.headless import log


class WorldGenerationTests(unittest.TestCase):
    def test_chunk_shape_palette_bedrock_and_determinism(self):
        generator = worldGenerator(None, seed=1337)
        generator._configure_fastgen()
        origin, first = gen_worker.generate_chunk((0, 0))
        generator._configure_fastgen()
        _origin, second = gen_worker.generate_chunk((0, 0))
        self.assertEqual(origin, (0, 0))
        self.assertEqual(first.shape, (384, 4, 4))
        self.assertEqual(first.dtype, np.uint8)
        np.testing.assert_array_equal(first, second)
        self.assertTrue(np.all(first[0] == gen_worker.BLOCK_IDS["bedrock"]))
        self.assertLess(int(first.max()), len(gen_worker.BLOCK_NAMES))
        self.assertGreater(int(np.count_nonzero(first)), 1000)

    def test_vectorized_chunk_matches_original_scalar_generator(self):
        scalar = worldGenerator(None, seed=1337)
        scalar.gen(0, 0)
        expected = {
            position: name for position, name in scalar.blocks.items()
            if 0 <= position[0] < 4 and 0 <= position[2] < 4
        }
        vectorized = worldGenerator(None, seed=1337)
        vectorized._configure_fastgen()
        vectorized._ingest_payload(gen_worker.generate_chunk((0, 0)))
        self.assertEqual(expected, vectorized.blocks)
        self.assertEqual(len(expected), 2048)
        log("PASS: scalar/vectorized generated chunk exact match (2048 blocks)")

    def test_seed_changes_terrain_and_reconfiguration_has_no_residue(self):
        first_generator = worldGenerator(None, seed=101)
        first_generator._configure_fastgen()
        _origin, first = gen_worker.generate_chunk((0, 0))
        second_generator = worldGenerator(None, seed=202)
        second_generator._configure_fastgen()
        _origin, second = gen_worker.generate_chunk((0, 0))
        self.assertFalse(np.array_equal(first, second))
        first_generator._configure_fastgen()
        _origin, restored = gen_worker.generate_chunk((0, 0))
        np.testing.assert_array_equal(first, restored)

    def test_safe_spawn_and_unsafe_water_rules(self):
        scene = SimpleNamespace(startPlayerPos=[0, -9000, 0])
        scene.cubes = SimpleNamespace(cubes={
            (0, 63, 0): SimpleNamespace(name="stone"),
            (1, 63, 0): SimpleNamespace(name="water"),
        })
        generator = worldGenerator(scene, seed=1)
        self.assertEqual(generator.find_safe_spawn(0, 0, radius=0), [0, 65.12, 0])
        self.assertIsNone(generator._column_spawn(1, 0, allow_water=False))
        self.assertEqual(generator._column_spawn(1, 0, allow_water=True), [1, 65.12, 0])


if __name__ == "__main__":
    unittest.main()
