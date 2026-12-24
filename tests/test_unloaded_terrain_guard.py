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
from unittest.mock import Mock

from game.world import gen_worker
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


if __name__ == "__main__":
    unittest.main()