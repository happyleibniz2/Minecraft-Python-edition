"""Strict headless tests for asynchronous section lighting."""

import unittest

import numpy as np
import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Lighting.SectionLighting import (
    SECTION_CELLS, VoxelLightingEngine, flat_index,
)


class StarlightLightingTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def make_engine(self, asynchronous=False):
        engine = VoxelLightingEngine(asynchronous=asynchronous)
        self.addCleanup(engine.close)
        return engine

    def test_direct_sky_and_block_light_are_separate(self):
        engine = self.make_engine()
        emission = np.zeros(SECTION_CELLS, dtype=np.uint8)
        emission[flat_index(4, 4, 4)] = 14
        engine.submit_section(
            (0, 0, 0), np.zeros(SECTION_CELLS, dtype=bool), emission,
            np.ones(SECTION_CELLS, dtype=bool),
        )
        # The worker result is not visible until the main-thread commit.
        self.assertEqual(engine.sample((4, 4, 4)), (15.0, 0.0))
        self.assertTrue(engine.flush())
        sky, block = engine.sample((4, 4, 4))
        self.assertEqual((sky, block), (15.0, 14.0))
        self.assertEqual(engine.sample((5, 4, 4))[1], 13.0)

    def test_cave_blocks_sky_and_torch_removal_recomputes_cleanly(self):
        engine = self.make_engine()
        opacity = np.zeros(SECTION_CELLS, dtype=bool)
        # A solid roof prevents downward sky propagation into the cave.
        for x in range(16):
            for z in range(16):
                opacity[flat_index(x, 10, z)] = True
        emission = np.zeros(SECTION_CELLS, dtype=np.uint8)
        emission[flat_index(8, 8, 8)] = 15
        exposure = np.zeros(SECTION_CELLS, dtype=bool)
        exposure.reshape(16, 16, 16)[11:, :, :] = True
        engine.submit_section((0, 0, 0), opacity, emission, exposure, revision=1)
        self.assertTrue(engine.flush())
        self.assertEqual(engine.sample((8, 8, 8))[0], 0.0)
        self.assertEqual(engine.sample((8, 8, 8))[1], 15.0)

        emission[:] = 0
        engine.submit_section((0, 0, 0), opacity, emission, exposure, revision=2)
        self.assertTrue(engine.flush())
        self.assertEqual(engine.sample((8, 8, 8))[1], 0.0)

    def test_cross_section_border_propagation_reaches_neighbor(self):
        engine = self.make_engine()
        empty = np.zeros(SECTION_CELLS, dtype=bool)
        dark = np.zeros(SECTION_CELLS, dtype=bool)
        emission = np.zeros(SECTION_CELLS, dtype=np.uint8)
        emission[flat_index(15, 8, 8)] = 15
        engine.submit_section((0, 0, 0), empty, emission, dark, revision=1)
        engine.submit_section((1, 0, 0), empty, None, dark, revision=1)
        self.assertTrue(engine.flush())
        self.assertEqual(engine.sample((16, 8, 8))[1], 14.0)
        self.assertEqual(engine.sample((17, 8, 8))[1], 13.0)

    def test_stale_worker_results_never_replace_newer_snapshot(self):
        engine = self.make_engine()
        empty = np.zeros(SECTION_CELLS, dtype=bool)
        first = np.zeros(SECTION_CELLS, dtype=np.uint8)
        first[flat_index(1, 1, 1)] = 12
        engine.submit_section((0, 0, 0), empty, first, empty, revision=1)
        second = np.zeros_like(first)
        second[flat_index(1, 1, 1)] = 4
        engine.submit_section((0, 0, 0), empty, second, empty, revision=2)
        self.assertTrue(engine.flush())
        self.assertEqual(engine.sample((1, 1, 1))[1], 4.0)
        self.assertGreaterEqual(engine.stale_results, 1)

    def test_real_thread_pool_commits_on_polling_thread(self):
        engine = self.make_engine(asynchronous=True)
        engine.submit_section(
            (0, 0, 0), np.zeros(SECTION_CELLS, dtype=bool), None,
            np.ones(SECTION_CELLS, dtype=bool), revision=1,
        )
        self.assertTrue(engine.flush(timeout=10.0))
        self.assertEqual(engine.sample((0, 0, 0))[0], 15.0)
        self.assertGreaterEqual(engine.submitted, 1)

    def test_new_and_resnapshotted_neighbors_receive_existing_face_light(self):
        # A terrain stream can publish the receiving section several frames
        # after its source finished. Cover all three axes and both signs.
        for axis in range(3):
            for sign in (-1, 1):
                with self.subTest(axis=axis, sign=sign):
                    engine = self.make_engine()
                    source = [3, 5, 7]
                    source[axis] = 15 if sign == 1 else 0
                    target = source.copy()
                    target[axis] += sign
                    neighbor = [0, 0, 0]
                    neighbor[axis] = sign
                    empty = np.zeros(SECTION_CELLS, dtype=bool)
                    emission = np.zeros(SECTION_CELLS, dtype=np.uint8)
                    emission[flat_index(*source)] = 12
                    engine.submit_section((0, 0, 0), empty, emission)
                    self.assertTrue(engine.flush())
                    for revision in (1, 2):
                        engine.submit_section(tuple(neighbor), empty, revision=revision)
                        self.assertTrue(engine.flush())
                        self.assertEqual(engine.sample(target)[1], 11)
                    engine.submit_section((0, 0, 0), empty, revision=3)
                    self.assertTrue(engine.flush())
                    self.assertEqual(engine.sample(target)[1], 0)


if __name__ == "__main__":
    unittest.main()
