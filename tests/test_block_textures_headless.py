"""Headless render verification for the stone/ore/door block expansion.

Builds a real generated world, floats a wall of every new block in front of the
player, re-meshes it, and captures a screenshot.  This also proves the
palette-mode PNGs copied from the decompiled client survive the mipmapped
upload path: ``CubeHandler.add`` raises if a texture never registered, and a
broken upload would surface as a GL error or a flat frame.

Run with the invisible-WGL fixture (no visible window)::

    python -m pytest tests/test_block_textures_headless.py -q
"""

import math
import unittest

import numpy as np
from PIL import Image

from tests.headless import (
    assert_no_gl_error, capture_back, create_host, log,
)
from tests.test_block_expansion import NEW_ORES, NEW_STONES
from tests.world_harness import close_world, create_world, draw_world

WALL_BLOCKS = list(NEW_STONES) + list(NEW_ORES) + ["oak_door"]
EYE_HEIGHT = 1.62


class BlockTextureHeadlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(480, 320)
        cls.scene = create_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    def _place_wall(self):
        scene = self.scene
        spawn = scene.startPlayerPos
        sx, sy, sz = (int(round(value)) for value in spawn)
        # Three rows floating above the terrain (no ground overlap), facing the
        # player who looks toward -z at yaw 0.
        rows = (WALL_BLOCKS[0:8], WALL_BLOCKS[8:16], WALL_BLOCKS[16:23])
        placed = 0
        for row_index, names in enumerate(rows):
            y = sy + 3 + row_index
            start_x = sx - len(names) // 2
            for offset, name in enumerate(names):
                position = (start_x + offset, y, sz - 5)
                scene.cubes.add(position, name)
                placed += 1
        self.assertEqual(placed, len(WALL_BLOCKS))

        for _ in range(80):
            dirty = [c for c in scene.cubes.render_chunks.values() if c.dirty]
            if not dirty:
                break
            scene.cubes.rebuild_dirty_chunks(
                scene.player.position, max_rebuilds=1000,
                cube_budget=100000, time_budget=0,
            )
        self.assertFalse(any(c.dirty for c in scene.cubes.render_chunks.values()),
                         "wall sections did not finish re-meshing")

        # Aim the camera at the wall centroid (sy+4, sz-5).
        target_y = sy + 4
        target_z = sz - 5
        dy = target_y - (sy + EYE_HEIGHT)
        horizontal = sz - target_z
        scene.player.rotation = [
            -math.degrees(math.atan2(dy, horizontal)), 0.0,
        ]
        return placed

    def test_new_blocks_register_and_render(self):
        scene = self.scene
        for name in WALL_BLOCKS:
            self.assertIn(name, scene.block, f"{name} missing from block registry")
            self.assertIn(name, scene.inventory_textures,
                          f"{name} missing an inventory icon")

        placed = self._place_wall()
        draw_world(scene, 0.0, flip=False)  # shader/texture warm-up
        draw_world(scene, 0.0, flip=False)
        path = capture_back(self.host, "block_expansion_wall.png")
        assert_no_gl_error("block expansion wall render")

        image = np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)
        unique = len(np.unique(image.reshape(-1, 3), axis=0))
        self.assertGreater(unique, 200,
                           "Wall frame is too flat to contain the new blocks")
        log(f"PASS: {placed} new blocks rendered; unique_colors={unique}; "
            f"screenshot={path}")


if __name__ == "__main__":
    unittest.main()