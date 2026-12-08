"""Zero-window, audioless tests for fixed-tick redstone mechanics."""

import unittest

from game.blocks.Redstone import CircuitWorld


class RedstoneLogicTests(unittest.TestCase):
    def test_torch_powers_door_directly_and_through_solid(self):
        for door_position in ((1, 0, 0), (2, 0, 0)):
            with self.subTest(door=door_position):
                world = CircuitWorld()
                world.add_block((0, 0, 0), "torch")
                if door_position[0] == 2:
                    world.add_block((1, 0, 0), "stone")
                world.add_block(door_position, "door")
                world.tick()
                self.assertTrue(world.state_at(door_position)["open"])
                self.assertNotIn(door_position, world.collidable)
                world.remove_block((0, 0, 0))
                world.tick()
                self.assertFalse(world.state_at(door_position)["open"])
                self.assertIn(door_position, world.collidable)

    def test_wire_propagates_attenuates_and_decays(self):
        world = CircuitWorld()
        world.add_block((0, 0, 0), "torch")
        for x in range(1, 18):
            world.add_block((x, 0, 0), "wire")
        world.tick(2)
        self.assertEqual(world.state_at((1, 0, 0))["power"], 15)
        self.assertEqual(world.state_at((15, 0, 0))["power"], 1)
        self.assertEqual(world.state_at((16, 0, 0))["power"], 0)
        world.remove_block((0, 0, 0))
        world.tick(2)
        self.assertTrue(all(world.state_at((x, 0, 0))["power"] == 0
                            for x in range(1, 18)))

    def test_lever_and_button_sources(self):
        world = CircuitWorld()
        lever = (0, 0, 0)
        door = (1, 0, 0)
        world.add_block(lever, "lever")
        world.add_block(door, "door")
        self.assertTrue(world.simulator.interact(lever))
        world.tick()
        self.assertTrue(world.state_at(door)["open"])
        world.simulator.interact(lever)
        world.tick()
        self.assertFalse(world.state_at(door)["open"])

        button = (3, 0, 0)
        button_door = (4, 0, 0)
        world.add_block(button, "button")
        world.add_block(button_door, "door")
        world.simulator.interact(button)
        world.tick(19)
        self.assertTrue(world.state_at(button_door)["open"])
        world.tick()
        self.assertEqual(world.state_at(button)["pressed_ticks"], 0)
        self.assertFalse(world.state_at(button_door)["open"])

    def test_logic_gate_truth_tables_and_delay(self):
        for name, expected in (
            ("logic_and", ((0, 0, 0), (0, 15, 0), (15, 0, 0), (15, 15, 15))),
            ("logic_or", ((0, 0, 0), (0, 15, 15), (15, 0, 15), (15, 15, 15))),
            ("logic_xor", ((0, 0, 0), (0, 15, 15), (15, 0, 15), (15, 15, 0))),
        ):
            for left, right, output in expected:
                with self.subTest(gate=name, left=left, right=right):
                    world = CircuitWorld()
                    gate = (0, 0, 0)
                    world.add_block(gate, name)
                    for position, power in (((-1, 0, 0), left), ((1, 0, 0), right)):
                        world.add_block(position, "lever", {"enabled": bool(power)})
                    world.tick()
                    self.assertEqual(world.state_at(gate)["power"], 0)
                    world.tick()
                    self.assertEqual(world.state_at(gate)["power"], output)

        world = CircuitWorld()
        world.add_block((0, 0, 0), "logic_not")
        world.tick(2)
        self.assertEqual(world.state_at((0, 0, 0))["power"], 15)
        world.add_block((0, 0, 1), "torch")
        world.tick(2)
        self.assertEqual(world.state_at((0, 0, 0))["power"], 0)

    def test_manual_door_interaction_is_independent(self):
        world = CircuitWorld()
        world.add_block((0, 0, 0), "door")
        self.assertTrue(world.simulator.interact((0, 0, 0)))
        world.tick()
        self.assertTrue(world.state_at((0, 0, 0))["open"])
        world.simulator.interact((0, 0, 0))
        world.tick()
        self.assertFalse(world.state_at((0, 0, 0))["open"])

    def test_piston_pushes_atomically_and_retracts(self):
        world = CircuitWorld()
        piston = (0, 0, 0)
        world.add_block(piston, "piston")
        world.add_block((0, 0, -1), "stone", {"custom": "preserved"})
        world.add_block((0, 0, 1), "torch")
        world.tick()
        self.assertEqual(world.name_at((0, 0, -2)), "stone")
        self.assertEqual(world.name_at((0, 0, -1)), "piston_head")
        self.assertEqual(world.state_at((0, 0, -2))["custom"], "preserved")
        self.assertTrue(world.state_at(piston)["extended"])
        world.remove_block((0, 0, 1))
        world.tick()
        self.assertIsNone(world.name_at((0, 0, -1)))
        self.assertFalse(world.state_at(piston)["extended"])

    def test_piston_rejects_bedrock_without_partial_moves(self):
        world = CircuitWorld()
        world.add_block((0, 0, 0), "piston")
        world.add_block((0, 0, -1), "stone")
        world.add_block((0, 0, -2), "bedrock")
        world.add_block((0, 0, 1), "torch")
        world.tick()
        self.assertEqual(world.name_at((0, 0, -1)), "stone")
        self.assertEqual(world.name_at((0, 0, -2)), "bedrock")
        self.assertFalse(world.state_at((0, 0, 0))["extended"])

    def test_feedback_is_bounded(self):
        world = CircuitWorld()
        world.add_block((0, 0, 0), "logic_not")
        world.add_block((0, 0, 1), "wire")
        world.tick(100)
        self.assertLessEqual(world.simulator.tick_count, 100)
        self.assertIn(world.state_at((0, 0, 0))["power"], (0, 15))


if __name__ == "__main__":
    unittest.main()
