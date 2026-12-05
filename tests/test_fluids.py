"""Fluid propagation and source-collection regression tests."""

import unittest
from types import SimpleNamespace

from game.blocks.CubeHandler import CubeHandler


class FluidMechanicsTests(unittest.TestCase):
    def setUp(self):
        scene = SimpleNamespace(
            light=None,
            mod_loader=None,
            worldGen=SimpleNamespace(seed=1),
        )
        blocks = {name: () for name in ("stone", "water")}
        self.handler = CubeHandler(None, blocks, None, (), scene)
        for x in range(-9, 10):
            for z in range(-9, 10):
                self.handler.add((x, 63, z), "stone")

    def settle(self):
        for _ in range(1000):
            if not self.handler.fluid_queue:
                return
            self.handler.update_fluids(0.25)
        self.fail("Fluid updates did not settle")

    def test_source_has_finite_seven_level_spread(self):
        source = (0, 64, 0)
        self.assertTrue(self.handler.place_water_source(source))
        self.settle()

        # One source on an infinite flat floor produces a seven-block diamond,
        # not an endless plane: 1 + 4 * (1 + ... + 7) cells.
        self.assertEqual(len(self.handler.fluids), 113)
        self.assertTrue(self.handler.fluids[source].source)
        self.assertEqual(max(state.level for state in self.handler.fluids.values()), 7)
        self.assertLessEqual(
            max(max(abs(x), abs(z)) for x, _y, z in self.handler.fluids), 7,
        )
        self.assertTrue(all(y == 64 for _x, y, _z in self.handler.fluids))

    def test_collecting_source_drains_all_orphaned_flow(self):
        source = (0, 64, 0)
        self.handler.place_water_source(source)
        self.settle()
        flowing = (1, 64, 0)

        self.assertFalse(self.handler.fluids[flowing].source)
        self.assertFalse(self.handler.pickup_water_source(flowing))
        self.assertTrue(self.handler.pickup_water_source(source))
        self.assertFalse(self.handler.pickup_water_source(source))
        self.settle()
        self.assertEqual(self.handler.fluids, {})
        self.assertFalse(self.handler.fluid_queue)


if __name__ == "__main__":
    unittest.main()
