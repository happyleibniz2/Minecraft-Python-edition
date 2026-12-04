"""Strict headless tests for pools, slot allocation, and GC control."""

import sys
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
pyglet.options["headless"] = True
pyglet.options["audio"] = ("silent",)

from game.blocks.ItemPool import ItemEntityPool
from game.blocks.RenderChunk import RenderChunk
from game.GarbageCollector import GCController
from game.pooling import TemporaryVectorPool, WorldParticlePool


class FakeGC:
    def __init__(self):
        self.enabled = True
        self.calls = []
    def isenabled(self):
        return self.enabled
    def disable(self):
        self.enabled = False
    def enable(self):
        self.enabled = True
    def collect(self, generation):
        self.calls.append(generation)


class MemoryManagementTests(unittest.TestCase):
    def tearDown(self):
        self.assertTrue(pyglet.options["headless"])
        self.assertNotIn("pyglet.window", sys.modules)

    def test_world_particle_pool_reuses_expired_slots(self):
        pool = WorldParticlePool(capacity=4)
        cube = SimpleNamespace()
        for index in range(4):
            self.assertGreaterEqual(pool.spawn((index, 0, 0), cube, 0.001, (0, 0, 0), "no"), 0)
        self.assertEqual(pool.spawn((0, 0, 0), cube, 1, (0, 0, 0), "no"), -1)
        identities = {id(slot) for slot in pool.slots}
        pool.update(1 / 60)
        self.assertEqual(len(pool), 0)
        self.assertTrue(all(slot.cube is None for slot in pool.slots))
        slot = pool.spawn((1, 2, 3), cube, 1.0, (0, 0, 0), "no")
        self.assertGreaterEqual(slot, 0)
        self.assertEqual({id(item) for item in pool.slots}, identities)
        self.assertEqual(pool.slots[slot].position, [1, 2, 3])

    def test_item_pool_never_reuses_live_ids_and_clears_references(self):
        pool = ItemEntityPool(capacity=3)
        first = pool.add((0, 0, 0), "stone")
        second = pool.add((1, 0, 0), "dirt")
        self.assertNotEqual(first, second)
        self.assertTrue(pool.release(first))
        third = pool.add((2, 0, 0), "sand")
        self.assertNotEqual(third, first)
        self.assertIn(second, pool.blocks)
        reused_slot = pool.blocks[third]
        self.assertEqual(reused_slot.name, "sand")
        pool.clear()
        self.assertEqual(len(pool), 0)
        self.assertTrue(all(slot.name == "" and not slot.active for slot in pool.slots))

    def test_temporary_vectors_are_reset_and_reused(self):
        pool = TemporaryVectorPool(capacity=2)
        with pool.vector3((1, 2, 3)) as first:
            identity = id(first)
            first[0] = 99
            with pool.vector3((4, 5, 6)) as nested:
                self.assertNotEqual(id(first), id(nested))
        with pool.vector3() as reused:
            self.assertEqual(id(reused), identity)
            self.assertEqual(reused, [0.0, 0.0, 0.0])

    def test_render_chunk_preallocates_slots_and_releases_them(self):
        chunk = RenderChunk(0, 0, 0, (2, 2, 2), gl=None)
        cube = SimpleNamespace(name="stone")
        self.assertEqual(chunk.block_slots.shape, (2, 2, 2))
        chunk.set_cube((1, 1, 1), cube)
        self.assertIs(chunk.block_slots[1, 1, 1], cube)
        chunk.remove_cube((1, 1, 1))
        self.assertIsNone(chunk.block_slots[1, 1, 1])
        chunk.set_cube((0, 0, 0), cube)
        chunk.close()
        self.assertEqual(chunk.cubes, {})
        self.assertTrue(all(item is None for item in chunk.block_slots.flat))

    def test_gc_restores_state_after_nested_and_failed_render_ticks(self):
        collector = FakeGC()
        clock_values = iter((0.0, 0.0, 0.1, 0.1, 0.2, 0.2, 3.0, 3.0, 3.1, 3.1))
        controller = GCController(collector, clock=lambda: next(clock_values), collection_interval=2.0)
        with controller.render_tick():
            self.assertFalse(collector.enabled)
            self.assertFalse(controller.collect_loading())
            with controller.render_tick():
                self.assertEqual(controller.critical_depth, 2)
            self.assertFalse(collector.enabled)
        self.assertTrue(collector.enabled)
        with self.assertRaises(RuntimeError):
            with controller.render_tick():
                raise RuntimeError("render failure")
        self.assertTrue(collector.enabled)
        self.assertEqual(controller.critical_depth, 0)
        self.assertTrue(controller.collect_loading(0))
        self.assertFalse(controller.collect_loading(0))
        self.assertTrue(controller.collect_loading(2, force=True))
        self.assertEqual(collector.calls, [0, 2])


if __name__ == "__main__":
    unittest.main()
