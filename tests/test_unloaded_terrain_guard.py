"""Regression tests for the unloaded-terrain void-fall guard.

A fast player used to fall out of the world when chunk generation lagged: the
player guard freezes a fall only while ``worldGen.terrain_ready(x, z)`` is
False, so a chunk that was marked ready *before* its collision cubes were
ingested let the player fall through "solid" ground into the void.  Both
generation paths must therefore ingest first and mark second.

These tests are pure Python (no GL), so they run in the zero-window suite.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from settings import WORLD_MIN_Y
from game.blocks.CubeHandler import CubeHandler
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.world import gen_worker
from game.world.DayNightCycle import DayNightCycle
from game.world.worldGenerator import worldGenerator


def make_generator():
    gl = SimpleNamespace(cubes=Mock())
    gl.cubes.add_generated_chunk.return_value = 0
    gl.cubes.flush_generated_lighting.return_value = 0
    generator = worldGenerator(gl, seed=1337)
    generator._configure_fastgen()
    gen_worker.generate_chunk((0, 0))  # warm NumPy / noise tables
    return generator


class IngestBeforeReadyTests(unittest.TestCase):
    def _spy_ingest(self, generator):
        seen = []
        original = generator._ingest_payload

        def spy(payload, defer_lighting=False):
            # Record whether the chunk was already marked terrain_ready when its
            # cubes were ingested. It must NOT be (ingest happens first).
            seen.append(payload[0] in generator.generated_chunks)
            return original(payload, defer_lighting=defer_lighting)

        generator._ingest_payload = spy
        return seen, original

    def test_fast_sequential_ingests_before_marking_ready(self):
        generator = make_generator()
        generator._queue_around((0.0, 0.0, 0.0))
        seen, original = self._spy_ingest(generator)
        try:
            generator._gen_fast_sequential(1)
        finally:
            generator._ingest_payload = original
        self.assertTrue(seen, "no chunk was generated")
        self.assertNotIn(True, seen,
                         "chunk was marked terrain_ready before its cubes were ingested")
        self.assertTrue(generator.generated_chunks,
                        "the generated chunk should be marked ready afterwards")

    def test_collect_future_ingests_before_marking_ready(self):
        generator = make_generator()
        origin = (0, 0)
        payload = gen_worker.generate_chunk(origin)
        future = Mock()
        future.result.return_value = payload
        generator._futures[future] = origin
        seen, original = self._spy_ingest(generator)
        try:
            generator._collect_future(future)
        finally:
            generator._ingest_payload = original
        self.assertEqual(seen, [False],
                         "parallel path marked the chunk ready before ingesting cubes")
        self.assertIn(origin, generator.generated_chunks)

    def test_failed_ingest_does_not_mark_chunk_ready(self):
        """If ingestion raises, the chunk must stay un-ready so the guard holds
        the player instead of letting them fall through a 'solid' hole."""
        generator = make_generator()
        generator._queue_around((0.0, 0.0, 0.0))
        before = set(generator.generated_chunks)

        def boom(payload, defer_lighting=False):
            raise RuntimeError("simulated biome-pack ingestion failure")

        generator._ingest_payload = boom
        with self.assertRaises(RuntimeError):
            generator._gen_fast_sequential(1)
        # Nothing new may be advertised as ready after a failed ingest.
        self.assertEqual(set(generator.generated_chunks), before)


class FastPlayerFrontierTests(unittest.TestCase):
    """An extremely fast player must be held at the generation frontier.

    The guard inspects the destination column before integrating each move, so
    no amount of speed lets the player skip past ungenerated terrain or fall
    into the void. These drive the real ``Player.move`` over a generated floor
    whose collision cubes match ``generated_chunks`` (the invariant the
    ordering fix guarantees).
    """

    FLOOR_Y = 63

    def _scene(self):
        s = SimpleNamespace(
            block=dict.fromkeys(('stone',), (None,) * 6),
            inventory_textures={},
            allowEvents={'movePlayer': True, 'collisions': True},
            fov=90, updateEvents=[], gui=Mock(), blockSound=Mock(),
            particles=Mock(), startPlayerPos=[0, 67, 0], entity=[],
            dayNight=DayNightCycle(), deathScreen=lambda: None,
            droppedBlock=Mock(), mod_loader=None, view_zoom=1.0,
        )
        with patch('game.blocks.CubeHandler.BiomeColorProvider'):
            s.cubes = CubeHandler(None, s.block, None, (), s)
        s.worldGen = worldGenerator(s, 4242)
        s.player = Player(gl=s)
        s.player.hp = 20
        s.player.inventory = Inventory(s)
        # Generated chunks (4x4 origins) cover x,z in [-8,12); a stone floor
        # fills exactly that region so terrain_ready agrees with collision.
        s.worldGen.generated_chunks = {
            (cx, cz) for cx in range(-8, 9, 4) for cz in range(-8, 9, 4)
        }
        for x in range(-8, 12):
            for z in range(-8, 12):
                s.cubes.add((x, self.FLOOR_Y, z), 'stone')
        s.worldGen.guard_unloaded = True
        return s

    def _run_fast(self, step, frames):
        s = self._scene()
        p = s.player
        floor_top = self.FLOOR_Y + 0.5
        p.position = [0.0, floor_top + p.FEET_OFFSET, 0.0]
        p.dy = 0.0
        p.lastPlayerPosOnGround = list(p.position)
        min_y = p.position[1]
        for _ in range(frames):
            # Substep-sized dashes toward +x; ``step`` blocks per move is far
            # beyond any legitimate sprint speed.
            p.move(1 / 60, step, 0.0, 0.0)
            min_y = min(min_y, p.position[1])
        return s, p, min_y

    def test_extremely_fast_player_is_held_at_the_frontier(self):
        # 2 blocks/move @ 60Hz = 120 blocks/second.
        _s, p, min_y = self._run_fast(step=2.0, frames=400)
        self.assertLess(p.position[0], 12.0,
                        "player crossed the generation frontier")
        self.assertGreaterEqual(min_y, self.FLOOR_Y,
                                "player fell through the generated floor")
        self.assertGreater(min_y, WORLD_MIN_Y)

    def test_absurd_single_dash_cannot_skip_the_frontier(self):
        s = self._scene()
        p = s.player
        p.position = [0.0, self.FLOOR_Y + 0.5 + p.FEET_OFFSET, 0.0]
        p.dy = 0.0
        # A single teleport-sized dash: the destination is ungenerated, so the
        # guard rejects the whole move instead of letting the player skip ahead.
        p.move(1 / 30, 500.0, 0.0, 0.0)
        self.assertLess(p.position[0], 12.0)
        self.assertGreater(p.position[1], WORLD_MIN_Y)

    def test_player_released_after_frontier_generates(self):
        s = self._scene()
        p = s.player
        p.position = [10.0, self.FLOOR_Y + 0.5 + p.FEET_OFFSET, 0.0]
        p.dy = 0.0
        # Blocked at the frontier while chunk (12,0) is ungenerated.
        p.move(1 / 60, 2.0, 0.0, 0.0)
        blocked_x = p.position[0]
        self.assertLess(blocked_x, 12.0)
        # Once the frontier chunk is generated (with its cubes already live),
        # the same dash succeeds — the guard holds, it does not wedge.
        s.worldGen.generated_chunks.add((12, 0))
        for x in range(12, 16):
            for z in range(-8, 12):
                s.cubes.add((x, self.FLOOR_Y, z), 'stone')
        p.move(1 / 60, 2.0, 0.0, 0.0)
        self.assertGreater(p.position[0], blocked_x)


if __name__ == "__main__":
    unittest.main()