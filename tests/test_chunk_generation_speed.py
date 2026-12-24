"""Bedrock-style adaptive chunk-generation throughput.

``Scene.genWorld`` must keep the generated world ahead of the player: a small
budget while walking (frame rate untouched), a speed-scaled lookahead when the
player moves fast, and an aggressive catch-up while they are stalled at the
generation frontier. These tests pin that scaling without generating real
terrain, by recording the budget ``genChunk`` is called with.

Scene pulls in ``pyglet.gl``, so the import is lazy and this file is kept out
of the zero-window strict suite; it runs in the normal (invisible-context)
suite.
"""

import unittest
from types import SimpleNamespace

import settings


class _RecordingWorldGen:
    def __init__(self):
        self.calls = []

    def genChunk(self, player, max_chunks_per_call, max_blocks_per_call,
                 time_budget):
        self.calls.append((max_chunks_per_call, max_blocks_per_call,
                           round(time_budget, 5)))
        return (1, 1)


class AdaptiveGenerationTests(unittest.TestCase):
    def _gen(self, held, speed, draw=99, gen_time=2):
        from game.Scene import Scene
        world = _RecordingWorldGen()
        player = SimpleNamespace(waiting_for_terrain=held,
                                 velocity_x=speed, velocity_z=0.0)
        fake = SimpleNamespace(drawCounter=draw, genTime=gen_time,
                               player=player, worldGen=world)
        Scene.genWorld(fake)
        return world.calls[-1] if world.calls else None

    def test_walking_keeps_the_small_frame_budget(self):
        # Normal sprint-speed walking must not raise the budget above the
        # baseline throttle, so the frame rate is unaffected.
        self.assertEqual(self._gen(held=False, speed=4.0),
                         (1, 256, round(settings.CHUNK_STREAM_BUDGET, 5)))

    def test_moving_fast_scales_the_lookahead(self):
        budget = self._gen(held=False, speed=20.0)
        self.assertEqual(budget[:2], (2, 512))
        self.assertGreater(budget[2], settings.CHUNK_STREAM_BUDGET)

    def test_stalled_at_the_frontier_catches_up_aggressively(self):
        # Held (waiting_for_terrain) => publish much more per frame so the
        # player is released from the edge instead of hovering there.
        budget = self._gen(held=True, speed=0.0, draw=0)
        self.assertEqual(budget[:2], (4, 1024))
        self.assertGreater(budget[2], settings.CHUNK_STREAM_BUDGET)

    def test_initial_load_still_drains_fast(self):
        # genTime <= 1 is the world-load path; it keeps its zero-budget drain.
        self.assertEqual(self._gen(held=False, speed=0.0, gen_time=1),
                         (8, 1024, 0))

    def test_idle_frame_below_the_cadence_does_no_work(self):
        # drawCounter below genTime and not held/fast => no genChunk call.
        self.assertIsNone(self._gen(held=False, speed=0.0, draw=0, gen_time=2))


if __name__ == "__main__":
    unittest.main()