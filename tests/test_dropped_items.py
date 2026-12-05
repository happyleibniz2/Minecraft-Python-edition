"""Dropped-item physics and logical/render position regression tests."""

import unittest
from types import SimpleNamespace

from game.blocks.droppedBlock import droppedBlock


class RecordingBatch:
    def __init__(self):
        self.calls = []

    def add(self, *args):
        self.calls.append(args)


class DroppedItemTests(unittest.TestCase):
    def make_world(self):
        batch = RecordingBatch()
        scene = SimpleNamespace(
            player=SimpleNamespace(
                position=[100, 70, 100], FEET_OFFSET=1.62, hp=20,
            ),
            cubes=SimpleNamespace(collidable={(0, 63, 0): object()}),
            block={"stone": tuple(object() for _ in range(6))},
            texture={},
            stuffBatch=batch,
            blockSound=SimpleNamespace(playPickUpSound=lambda: None),
        )
        return scene, batch

    def test_fast_drop_lands_instead_of_tunnelling(self):
        scene, _batch = self.make_world()
        drops = droppedBlock(scene)
        entity_id = drops.addBlock((0, 66, 0), "stone", velocity=(0, -100, 0))
        entry = drops.pool.blocks[entity_id]

        drops._update_physics(entry, 0.05)
        self.assertGreater(entry.position[1], 63.5)
        self.assertLess(entry.position[1], 66.0)

        for _ in range(120):
            drops._update_physics(entry, 1 / 60)
        self.assertAlmostEqual(entry.position[1], 63.51)

    def test_render_is_centred_on_logical_item_position(self):
        scene, batch = self.make_world()
        drops = droppedBlock(scene)
        entity_id = drops.addBlock((2, 63.51, -4), "stone")
        entry = drops.pool.blocks[entity_id]
        entry.spread = 0.0
        entry.rotation = 0.0
        entry.bob[:] = (0.0, "-")

        drops._add_to_batch(entry)
        vertices = [
            coordinate
            for call in batch.calls
            for coordinate in call[3][1]
        ]
        xs = vertices[0::3]
        ys = vertices[1::3]
        zs = vertices[2::3]
        self.assertAlmostEqual(min(xs), 1.875)
        self.assertAlmostEqual(max(xs), 2.125)
        self.assertAlmostEqual(min(zs), -4.125)
        self.assertAlmostEqual(max(zs), -3.875)
        self.assertAlmostEqual(min(ys), 63.61)
        self.assertAlmostEqual(max(ys), 63.86)


if __name__ == "__main__":
    unittest.main()
