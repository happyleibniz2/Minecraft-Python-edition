"""No-pyglet spawner runtime determinism and cap regression tests."""

import json
import unittest

from game.world.StructureRuntime import SpawnerRuntime


class FakeMob:
    def __init__(self, entity, position):
        self.entity = entity
        self.position = position
        self.alive = True


def descriptor(spawner_id="spawner:a", x=1, z=1, cap=2):
    return {
        "id": spawner_id,
        "position": [x, 10, z],
        "entity": "zombie",
        "cooldown": 5,
        "cap": cap,
        "spawn_radius": 1,
        "spawn_attempts": 26,
        "activation_range": 12,
    }


def block_at(position):
    return "stone" if position[1] == 9 else "air"


class SpawnerRuntimeTests(unittest.TestCase):
    def test_duplicate_discovery_cooldown_and_per_spawner_cap(self):
        made = []

        def factory(entity, position):
            mob = FakeMob(entity, position)
            made.append(mob)
            return mob

        runtime = SpawnerRuntime(factory, block_at=block_at)
        self.assertTrue(runtime.register(descriptor()))
        first = runtime.tick(0)
        self.assertEqual(len(first), 1)
        next_tick = runtime.to_dict()["spawners"][0]["next_spawn_tick"]
        self.assertFalse(runtime.register(descriptor()))
        self.assertEqual(runtime.to_dict()["spawners"][0]["next_spawn_tick"], next_tick)
        self.assertEqual(runtime.tick(1), [])
        self.assertEqual(runtime.active_count(), 1)

        second = runtime.tick(5)
        self.assertEqual(len(second), 1)
        self.assertEqual(runtime.active_count("spawner:a"), 2)
        self.assertEqual(runtime.tick(10), [])
        self.assertEqual(len(made), 2)

        runtime.detach_mob(first[0])
        self.assertEqual(runtime.active_count(), 1)
        replacement = runtime.tick(10)
        self.assertEqual(len(replacement), 1)
        self.assertEqual(runtime.active_count(), 2)
        self.assertEqual(len(made), 3)

    def test_global_cap_and_natural_mob_pruning(self):
        runtime = SpawnerRuntime(
            lambda entity, position: FakeMob(entity, position), global_cap=1
        )
        self.assertEqual(
            runtime.register_many({"spawners": [descriptor("spawner:b", 4), descriptor()]}),
            2,
        )
        spawned = runtime.tick(0)
        self.assertEqual(len(spawned), 1)
        self.assertEqual(runtime.active_count(), 1)
        self.assertEqual(runtime.tick(5), [])
        spawned[0].alive = False
        self.assertEqual(runtime.active_count(), 0)
        self.assertEqual(len(runtime.tick(5)), 1)

    def test_peaceful_proximity_and_safe_spawn_rules(self):
        calls = []

        def factory(entity, position):
            calls.append((entity, position))
            return FakeMob(entity, position)

        runtime = SpawnerRuntime(factory, block_at=lambda _position: "air")
        runtime.register(descriptor())
        self.assertEqual(runtime.tick(0, peaceful=True), [])
        self.assertEqual(runtime.tick(0, player_positions=[]), [])
        self.assertEqual(runtime.tick(0, player_positions=[(100, 10, 100)]), [])
        self.assertEqual(runtime.tick(0, player_positions=[(1, 10, 1)]), [])
        self.assertEqual(calls, [])
        # A failed safe-spawn pass observes the same cooldown as a real attempt.
        self.assertEqual(runtime.tick(1, player_positions=[(1, 10, 1)]), [])
        runtime.block_at = block_at
        self.assertEqual(len(runtime.tick(5, player_positions=[(1, 10, 1)])), 1)
        self.assertEqual(len(calls), 1)

        rejected = SpawnerRuntime(factory, safe_spawn=lambda _position, _entity: False)
        rejected.register(descriptor("spawner:rejected"))
        self.assertEqual(rejected.tick(0), [])
        self.assertEqual(len(calls), 1)

    def test_spawn_sequence_and_snapshot_cooldown_are_deterministic(self):
        def make_runtime():
            return SpawnerRuntime(lambda entity, position: FakeMob(entity, position))

        first = make_runtime()
        second = make_runtime()
        first.register(descriptor())
        second.register(descriptor())
        first_spawn = first.tick(0)[0]
        second_spawn = second.tick(0)[0]
        self.assertEqual(first_spawn.position, second_spawn.position)

        snapshot = first.to_dict()
        json.dumps(snapshot)
        restored = SpawnerRuntime.from_dict(
            snapshot, lambda entity, position: FakeMob(entity, position)
        )
        self.assertEqual(restored.tick(1), [])
        restored_spawn = restored.tick(5)[0]
        second_spawn_later = second.tick(5)[0]
        self.assertEqual(restored_spawn.position, second_spawn_later.position)
        restored.attach_mob("spawner:a", restored_spawn)
        self.assertEqual(restored.active_count(), 1)
        self.assertEqual(restored.descriptors()[0]["cap"], 2)


if __name__ == "__main__":
    unittest.main()
