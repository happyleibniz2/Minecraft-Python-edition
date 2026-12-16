"""Strict headless behavior tests for the engine-native mods_origin ports."""

import math
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.entity.SpatialGrid import SpatialGrid
from mods.birds_boids.bird import Bird
from mods.projectmach import mod as mach


class BirdsBoidsTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def make_scene(self):
        return SimpleNamespace(
            allowEvents={},
            cubes=SimpleNamespace(collidable=set(), fluids={}, sky_heights={}),
            entity_grid=SpatialGrid(cell_size=(4, 4, 4)),
            entity=[],
            worldGen=SimpleNamespace(sample_height=lambda x, z: 64),
        )

    def test_flocking_is_three_dimensional_bounded_and_persistent(self):
        scene = self.make_scene()
        first = Bird(scene)
        second = Bird(scene)
        first.position = [0.0, 73.0, 0.0]
        second.position = [1.0, 74.0, 1.0]
        first.velocity = [2.0, 0.5, 1.0]
        second.velocity = [2.2, -0.25, 0.8]
        scene.entity.extend((first, second))
        scene.entity_grid.sync(scene.entity)
        separation, alignment, cohesion = first.reynolds_forces([second])
        self.assertTrue(any(abs(value) > 0 for value in separation))
        self.assertTrue(any(abs(value) > 0 for value in alignment))
        self.assertTrue(any(abs(value) > 0 for value in cohesion))

        first._decision_remaining = 0.0
        for _ in range(120):
            first.update(1 / 60)
            second.update(1 / 60)
            scene.entity_grid.sync(scene.entity)
        for bird in (first, second):
            self.assertTrue(all(math.isfinite(value) for value in bird.position))
            speed = math.sqrt(sum(value * value for value in bird.velocity))
            self.assertGreaterEqual(speed, Bird.MIN_SPEED - 1e-6)
            self.assertLessEqual(speed, Bird.MAX_SPEED + 1e-6)

        state = first.to_dict()
        restored = Bird(scene)
        self.assertTrue(restored.apply_state(state))
        self.assertEqual(restored.persistence_id, first.persistence_id)
        self.assertEqual(restored.position, first.position)
        self.assertEqual(restored.velocity, first.velocity)


class ProjectMachTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def make_player(self, collide=None):
        return SimpleNamespace(
            position=[0.0, 80.0, 0.0], rotation=[0.0, 0.0],
            inventory=SimpleNamespace(inventory={0: ["mach_drive", 1]}),
            collide=collide or (lambda target: tuple(target)),
            playerDead=False, is_spectator=False,
            dy=0.0, velocity_x=0.0, velocity_z=0.0,
            fall_distance=0.0, playerFallY=0.0,
        )

    def test_equip_flight_refuel_and_save_roundtrip(self):
        player = self.make_player()
        scene = SimpleNamespace(
            host=SimpleNamespace(keys_down={mach.KEY_W}), allowEvents={},
            gui=None, player=player,
        )
        stack = player.inventory.inventory[0]
        self.assertTrue(mach.item_used(scene, player, stack, 0, None, None, None))
        state = mach.get_state(player)
        self.assertTrue(state.equipped)
        for _ in range(200):
            self.assertTrue(mach.player_movement(scene, player, 0.05))
        self.assertGreater(state.speed_mps, 1.0)
        self.assertLess(state.fuel, mach.FUEL_CAPACITY)
        self.assertTrue(all(math.isfinite(value) for value in player.position))

        state.fuel = 10.0
        coal = ["coal_ore", 1]
        self.assertTrue(mach.item_used(scene, player, coal, 1, None, None, None))
        self.assertEqual(coal, ["", 0])
        self.assertEqual(state.fuel, 260.0)
        saved = mach.world_save(scene)
        player2 = self.make_player()
        scene2 = SimpleNamespace(player=player2)
        mach.world_load(scene2, saved)
        self.assertEqual(mach.get_state(player2).fuel, state.fuel)
        self.assertEqual(mach.get_state(player2).milestones, state.milestones)

    def test_overdrive_and_collision_substeps_remain_bounded(self):
        def wall(target):
            return (min(0.0, target[0]), target[1], target[2])

        player = self.make_player(wall)
        player.rotation = [0.0, 90.0]
        scene = SimpleNamespace(
            host=SimpleNamespace(keys_down={mach.KEY_W, mach.KEY_LCTRL}),
            allowEvents={}, gui=None, player=player,
        )
        state = mach.get_state(player)
        state.equipped = True
        state.stage = 2
        state.throttle = 1.0
        for _ in range(52):
            mach.player_movement(scene, player, 0.05)
        self.assertGreater(state.overdrive, 0.0)
        self.assertLessEqual(state.speed_mps, mach.MAX_SPEED)
        self.assertLessEqual(player.position[0], 0.0)
        self.assertEqual(state.velocity[0], 0.0)


if __name__ == "__main__":
    unittest.main()
