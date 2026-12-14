"""GL-free Phase 4 spatial, AI, and block scheduler tests."""

import math
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.blocks.BlockUpdates import BlockUpdateScheduler
from game.entity.AIScheduler import EntityAIScheduler
from game.entity.SpatialGrid import SpatialGrid
from game.world.Explosion import Explosion


class Entity:
    def __init__(self, position, bounds=None, target=None, speed=1.0):
        self.position = list(position)
        self.target = target
        self.speed = speed
        self.is_dead = False
        self._uses_staggered_ai = True
        self._ai_speed_scale = 1.0
        self._bounds = bounds

    def get_hitbox(self):
        if self._bounds is not None:
            return self._bounds
        x, y, z = self.position
        return x - 0.5, y - 0.5, z - 0.5, x + 0.5, y + 0.5, z + 0.5


class LithiumLogicTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_empty_spatial_grid_query_does_not_enumerate_cells(self):
        grid = SpatialGrid()
        grid._keys_for_bounds = lambda _bounds: self.fail(
            "an empty grid should not enumerate query cells"
        )
        self.assertEqual(grid.query_radius((0, 0, 0), 96), [])
        self.assertEqual(grid.queries, 1)

    def test_spatial_grid_queries_match_brute_force_and_track_movement(self):
        grid = SpatialGrid(cell_size=(4, 4, 4))
        near = Entity((-1, 0, -1))
        far = Entity((100, 0, 100))
        large = Entity((5, 0, 5), bounds=(3, -1, 3, 9, 2, 9))
        for entity in (near, far, large):
            grid.add(entity)
        nearby = grid.query_radius((0, 0, 0), 2)
        self.assertIn(near, nearby)
        self.assertNotIn(far, nearby)
        self.assertEqual([entity for entity in nearby
                          if math.dist(entity.position, (0, 0, 0)) <= 2], [near])
        broad = grid.query_aabb((3.5, -0.5, 3.5, 4.5, 0.5, 4.5))
        self.assertIn(large, broad)
        self.assertNotIn(far, broad)
        near_serial = grid.serials[id(near)]
        near.position[:] = (50, 0, 50)
        grid.update(near)
        self.assertEqual(grid.serials[id(near)], near_serial)
        self.assertNotIn(near, grid.query_radius((0, 0, 0), 2))
        self.assertEqual(grid.query_segment((49, 0, 50), (51, 0, 50)), [near])
        grid.remove(near)
        self.assertEqual(grid.query_radius((50, 0, 50), 2), [])

    def test_ai_scheduler_staggers_decisions_and_sleeps_far_entities(self):
        entities = [
            Entity((5, 0, 0), target=(8, 3)),
            Entity((50, 0, 0)),
            Entity((200, 0, 0)),
        ]
        scheduler = EntityAIScheduler(vector_threshold=2)
        scheduler.update(entities, (0, 0, 0), 1 / 60)
        self.assertNotEqual(
            scheduler._state(entities[0]).remaining,
            scheduler._state(entities[1]).remaining,
        )
        decision_seen = entities[0]._ai_decision_ready
        for _ in range(5):
            scheduler.update(entities, (0, 0, 0), 1 / 60)
            decision_seen = decision_seen or entities[0]._ai_decision_ready
        self.assertTrue(decision_seen)
        self.assertTrue(entities[2]._ai_sleep)
        self.assertFalse(entities[2]._ai_decision_ready)
        self.assertAlmostEqual(entities[0]._vector_target_distance, math.hypot(3, 3))
        self.assertGreater(scheduler.vector_runs, 0)

    def test_vector_and_scalar_navigation_are_equivalent(self):
        first = [Entity((3, 2, -4), target=(7, 2), speed=0.7)]
        second = [Entity((3, 2, -4), target=(7, 2), speed=0.7)]
        vector = EntityAIScheduler(vector_threshold=0)
        scalar = EntityAIScheduler(vector_threshold=99)
        vector.update(first, (1, 0, 1), 0.1)
        scalar.update(second, (1, 0, 1), 0.1)
        for field in (
            "_vector_player_distance", "_vector_player_3d_distance",
            "_vector_player_yaw", "_vector_target_distance",
            "_vector_target_yaw", "_vector_step",
        ):
            self.assertAlmostEqual(getattr(first[0], field), getattr(second[0], field))

    def test_block_updates_coalesce_priority_and_suppress_unchanged_inputs(self):
        scheduler = BlockUpdateScheduler()
        calls = []
        scheduler.register_handler("logic", lambda position, payload: calls.append((position, payload)))
        position = (0, 0, 0)
        scheduler.schedule(position, "logic", priority=0, payload="low")
        scheduler.schedule(position, "logic", priority=10, payload="high")
        scheduler.schedule(position, "logic", priority=1, payload="replacement suppressed")
        self.assertEqual(len(scheduler), 1)
        scheduler.process()
        self.assertEqual(calls, [(position, "high")])
        self.assertTrue(scheduler.notify_input_changed(position, (1, 0)))
        self.assertFalse(scheduler.notify_input_changed(position, (1, 0)))
        scheduler.process()
        self.assertEqual(len(calls), 2)
        other = BlockUpdateScheduler()
        self.assertEqual(other.notify_neighbors(position, "stone"), 6)
        self.assertEqual(len(other), 6)

    def test_explosion_collects_chain_without_recursion(self):
        cubes = {
            (0, 0, 0): SimpleNamespace(name="tnt"),
            (1, 0, 0): SimpleNamespace(name="tnt"),
            (0, 1, 0): SimpleNamespace(name="stone"),
            (0, -1, 0): SimpleNamespace(name="bedrock"),
        }

        class Cubes:
            def __init__(self):
                self.cubes = cubes
                self.batches = 0
            def apply_block_batch(self, changes):
                self.batches += 1
                applied = 0
                for position, _name in dict(changes).items():
                    if position in self.cubes and self.cubes[position].name != "bedrock":
                        self.cubes.pop(position)
                        applied += 1
                return applied

        handler = Cubes()
        scene = SimpleNamespace(
            cubes=handler,
            particles=SimpleNamespace(addParticle=lambda *args, **kwargs: None),
        )
        Explosion(scene, (0, 0, 0), 4, "tnt").run()
        self.assertEqual(handler.batches, 1)
        self.assertNotIn((0, 0, 0), cubes)
        self.assertNotIn((1, 0, 0), cubes)
        self.assertIn((0, -1, 0), cubes)


if __name__ == "__main__":
    unittest.main()
